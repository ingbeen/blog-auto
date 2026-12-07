import gzip
import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST, iso
from blog_auto.config import REPO_ROOT, Settings, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.runs import AgentCallRecord, record_agent_call, start_run
from blog_auto.db.season import SeasonSource, StoredEvent, fetched_periods, upsert_events
from blog_auto.runlog import RunLog, new_run_key
from blog_auto.season.annual import AnnualItem, AnnualPick, LastYearEvent, MoneyItem, MoneyPick
from blog_auto.season.events import SeasonEvent
from blog_auto.season.refresh import SeasonDue, SeasonReport, due_sources, plan_due, refresh_in_run
from blog_auto.season.schedules import NewsInput, ScheduleItem, SchedulePick

WriteConfig = Callable[[dict[str, str]], Path]
FIXTURES = Path(__file__).parent / "fixtures" / "season"
FIXTURE = load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", REPO_ROOT / "config" / "missing.env")
SEASON = FIXTURE.season
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=KST)
ENV = {
    "NAVER_CLIENT_ID": "hub-client-id-0001",
    "NAVER_CLIENT_SECRET": "hub-client-secret-0001",
    "DATA_GO_KR_SERVICE_KEY": "data+go/kr=key-0001",
}
EMPTY_DATA_GO = json.dumps(
    {
        "response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
            "body": {"items": "", "numOfRows": 100, "pageNo": 1, "totalCount": 0},
        }
    }
)
GATEWAY_NOT_REGISTERED = json.dumps(
    {
        "OpenAPI_ServiceResponse": {
            "cmmMsgHeader": {
                "errMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
                "returnAuthMsg": "등록되지 않은 서비스키",
                "returnReasonCode": "30",
            }
        }
    }
)
SPECIAL_FIXTURES = {
    ("getRestDeInfo", "12"): "spcde-rest-202612.json",
    ("getRestDeInfo", "01"): "spcde-rest-202701.json",
    ("getHoliDeInfo", "01"): "spcde-holide-202701.json",
    ("getAnniversaryInfo", "12"): "spcde-anniversary-202612.json",
    ("get24DivisionsInfo", "12"): "spcde-24divisions-202612.json",
}


RECORDED_MONTHS = frozenset({("2026", "12"), ("2027", "01")})


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _one_division(operation: str, year: str, month: str) -> str:
    if operation != "get24DivisionsInfo":
        return EMPTY_DATA_GO
    item = {"dateKind": "03", "dateName": "절기", "isHoliday": "N", "kst": "1200 ", "locdate": int(f"{year}{month}15")}
    body = {"items": {"item": item}, "numOfRows": 100, "pageNo": 1, "totalCount": 1}
    return json.dumps({"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."}, "body": body}})


@dataclass
class FakeApi:
    news_titles: list[str] = field(default_factory=list)
    data_go_status: int = 200
    data_go_connect_error: bool = False
    special_empty: bool = False
    requests: list[httpx.Request] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "apis.data.go.kr":
            if self.data_go_connect_error:
                raise httpx.ConnectError(f"연결하지 못함: {request.url}", request=request)
            if self.data_go_status != 200:
                return httpx.Response(self.data_go_status, text=GATEWAY_NOT_REGISTERED)
            if request.url.path.endswith("/searchFestival2"):
                return httpx.Response(200, text=_fixture("tour-searchfestival2-20261201.json"))
            operation = request.url.path.rsplit("/", 1)[1]
            year, month = request.url.params["solYear"], request.url.params["solMonth"]
            if self.special_empty:
                return httpx.Response(200, text=EMPTY_DATA_GO)
            if (year, month) not in RECORDED_MONTHS:
                return httpx.Response(200, text=_one_division(operation, year, month))
            name = SPECIAL_FIXTURES.get((operation, month))
            return httpx.Response(200, text=EMPTY_DATA_GO if name is None else _fixture(name))
        if request.url.path == "/search/v1/news":
            items = [{"title": title, "description": "", "pubDate": "p"} for title in self.news_titles]
            return httpx.Response(200, json={"items": items})
        raise AssertionError(f"예상하지 못한 요청: {request.url}")

    def data_go_requests(self) -> int:
        return sum(request.url.host == "apis.data.go.kr" for request in self.requests)


@dataclass(frozen=True)
class Spent:
    error: AgentStepError
    cost_usd: float | None
    elapsed_seconds: float = 1.0


@dataclass
class FakeAgent:
    schedules: list[SchedulePick | AgentStepError] = field(default_factory=list)
    annual: list[AnnualPick | AgentStepError | Spent] = field(default_factory=list)
    money: list[MoneyPick | AgentStepError | Spent] = field(default_factory=list)
    schedule_inputs: list[list[str]] = field(default_factory=list)
    annual_calls: list[dict[str, Any]] = field(default_factory=list)
    money_calls: list[dict[str, Any]] = field(default_factory=list)
    connection: sqlite3.Connection | None = None
    run_id: int | None = None

    def bound(self, connection: sqlite3.Connection, run_id: int | None) -> "FakeAgent":
        self.connection, self.run_id = connection, run_id
        return self

    def pick_schedules(self, inputs: Sequence[NewsInput], *, today: date, last_day: date) -> SchedulePick:
        self.schedule_inputs.append([item.title for item in inputs])
        item = self.schedules.pop(0) if self.schedules else SchedulePick(items=[])
        if isinstance(item, AgentStepError):
            raise item
        return item

    def find_annual(
        self,
        *,
        today: date,
        month_from: date,
        month_to: date,
        known: Sequence[SeasonEvent],
        last_year: Sequence[LastYearEvent],
        official_domains: Sequence[str],
    ) -> AnnualPick:
        self.annual_calls.append(
            {"month_from": month_from, "month_to": month_to, "known": known, "last_year": list(last_year)}
        )
        item = self.annual.pop(0) if self.annual else AnnualPick(items=[])
        self._fail_if_error(item)
        if not isinstance(item, AnnualPick):
            raise AssertionError(f"연례 행사 답이 아님: {item!r}")
        return item

    def find_money(
        self,
        *,
        today: date,
        month_from: date,
        month_to: date,
        known: Sequence[SeasonEvent],
        last_year: Sequence[LastYearEvent],
        official_domains: Sequence[str],
    ) -> MoneyPick:
        self.money_calls.append({"month_from": month_from, "month_to": month_to, "last_year": list(last_year)})
        item = self.money.pop(0) if self.money else MoneyPick(items=[])
        self._fail_if_error(item)
        if not isinstance(item, MoneyPick):
            raise AssertionError(f"재테크 · 정책 일정 답이 아님: {item!r}")
        return item

    def _fail_if_error(self, item: object) -> None:
        if isinstance(item, Spent):
            if self.connection is None:
                raise AssertionError("비용을 남길 DB 연결이 없습니다 — _refresh 로 부르세요")
            record = _spent_record(item.error.step, item.cost_usd, item.elapsed_seconds, f"spent-{self.run_id}")
            record_agent_call(self.connection, self.run_id, record)
            raise item.error
        if isinstance(item, AgentStepError):
            raise item


def _spent_record(step: str, cost_usd: float | None, elapsed_seconds: float, session_id: str) -> AgentCallRecord:
    return AgentCallRecord(
        step=step,
        post_id=None,
        session_id=session_id,
        model="m",
        effort="high",
        cost_usd=cost_usd,
        input_tokens=None,
        output_tokens=None,
        cache_creation_tokens=None,
        cache_read_tokens=None,
        elapsed_seconds=elapsed_seconds,
        five_hour_utilization=None,
        seven_day_utilization=None,
        failure_kind="other",
        raw_path=None,
        created_at=iso(NOW),
    )


def _settings(write_config: WriteConfig, tmp_path: Path, env: Mapping[str, str] = ENV) -> Settings:
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
        }
    )
    env_file = tmp_path / ".env"
    env_file.write_text("".join(f"{key}={value}\n" for key, value in env.items()), encoding="utf-8")
    return load_settings(config_file, env_file)


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    return _settings(write_config, tmp_path)


@contextmanager
def _db(settings: Settings) -> Iterator[sqlite3.Connection]:
    connection = connect(settings.paths.db_file)
    try:
        yield connection
    finally:
        connection.close()


def _refresh(
    settings: Settings,
    api: FakeApi,
    agent: FakeAgent,
    *,
    now: datetime = NOW,
    link_status: int = 200,
    links: Callable[[httpx.Request], httpx.Response] | None = None,
) -> SeasonReport:
    with _db(settings) as connection:
        run_log = RunLog(
            settings.paths.runs_dir, new_run_key(now), known_secrets=settings.secret_values(), now=lambda: now
        )
        run_id = start_run(
            connection, run_key=run_log.run_key, command="SEASON", trigger_type="MANUAL", started_at=iso(now)
        )
        return refresh_in_run(
            settings,
            connection,
            run_id,
            run_log,
            transport=httpx.MockTransport(api),
            link_transport=httpx.MockTransport(links or (lambda _: httpx.Response(link_status))),
            now=lambda: now,
            sleep=lambda _: None,
            agent_factory=lambda connection, run_id, _log: agent.bound(connection, run_id),
        )


def _schedule(name: str, day: str, date_text: str) -> SchedulePick:
    item = ScheduleItem(news_id="n1", name=name, day=day, date_text=date_text, where="", kind="movie")
    return SchedulePick(items=[item])


def _fetched(settings: Settings, source: SeasonSource) -> set[str]:
    with _db(settings) as connection:
        return set(fetched_periods(connection, source))


def _labels(report: SeasonReport) -> list[str]:
    return [label.rsplit(" ", 1)[0] for label in report.fetched]


def test_a_first_refresh_fetches_every_source_and_a_second_one_the_same_day_calls_nothing(settings: Settings) -> None:
    api = FakeApi(news_titles=["정가네 12월 16일 개봉 확정"])
    agent = FakeAgent(schedules=[_schedule("정가네", "2026-12-16", "12월 16일")])

    first = _refresh(settings, api, agent)
    api.requests.clear()
    second = _refresh(settings, api, agent)

    assert _labels(first) == [
        "특일 2026-12",
        "특일 2027-01",
        "작년 특일 2025-11",
        "작년 특일 2025-12",
        "작년 특일 2026-01",
        "작년 특일 2026-02",
        "관광정보 행사",
        "뉴스 일정 — 새 기사 1건에서",
        "재테크 · 정책 일정 2027-01 · 2027-02",
        "연례 행사 2027-01 · 2027-02",
    ]
    assert (first.warnings, second.fetched, api.requests, len(agent.schedule_inputs)) == ([], [], [], 1)


def test_special_days_are_stored_with_whether_each_day_is_off(settings: Settings) -> None:
    _refresh(settings, FakeApi(), FakeAgent())

    with _db(settings) as connection:
        rows = connection.execute(
            "SELECT NAME, DAY_OFF FROM season_events WHERE SOURCE = 'SPECIAL_DAY' AND NAME IN ('기독탄신일', '동지')"
        ).fetchall()
    assert sorted(tuple(row) for row in rows) == [("기독탄신일", 1), ("동지", 0)]


def test_an_auth_failure_stops_the_data_go_sources_and_leaves_them_due(settings: Settings) -> None:
    api = FakeApi(data_go_status=403)

    report = _refresh(settings, api, FakeAgent())

    with _db(settings) as connection:
        due = due_sources(connection, settings.season, today=NOW.date())
    assert report.warnings[0].startswith("특일 2026-12: [DATA_GO_KR] HTTP 403")
    assert api.data_go_requests() == 1
    assert (_fetched(settings, "SPECIAL_DAY"), _fetched(settings, "FESTIVAL")) == (set(), set())
    assert (due.special_months, due.festivals) == ((date(2026, 12, 1), date(2027, 1, 1)), True)


def test_the_service_key_in_the_request_address_is_masked_in_warnings_and_records(settings: Settings) -> None:
    api = FakeApi(data_go_connect_error=True)

    report = _refresh(settings, api, FakeAgent())

    recorded = [gzip.decompress(path.read_bytes()).decode() for path in settings.paths.runs_dir.rglob("*-data_go_kr.*")]
    texts = [*report.warnings, *recorded]
    assert recorded
    assert "data%2Bgo%2Fkr%3Dkey-0001" in str(api.requests[0].url)
    assert [text for text in texts if "key-0001" in text] == []
    assert "***" in report.warnings[0]


def test_articles_already_seen_are_not_sent_to_the_ai_again(settings: Settings) -> None:
    agent = FakeAgent()
    _refresh(settings, FakeApi(news_titles=["정가네 12월 16일 개봉"]), agent)

    _refresh(
        settings,
        FakeApi(news_titles=["정가네 12월 16일 개봉", "기프트 12월 20일 첫 방송"]),
        agent,
        now=NOW + timedelta(days=SEASON.news_every_days),
    )

    assert agent.schedule_inputs == [["정가네 12월 16일 개봉"], ["기프트 12월 20일 첫 방송"]]


def test_without_a_new_dated_article_the_ai_is_not_called_and_the_news_fetch_is_recorded(settings: Settings) -> None:
    agent = FakeAgent()

    _refresh(settings, FakeApi(news_titles=["개봉 소식 모음"]), agent)

    assert (agent.schedule_inputs, _fetched(settings, "NEWS")) == ([], {""})


def test_a_failed_news_ai_call_leaves_the_articles_unseen_and_the_news_due(settings: Settings) -> None:
    agent = FakeAgent(schedules=[AgentStepError("SEASON_SCHEDULE", FailureKind.OTHER, "응답 모양")])

    report = _refresh(settings, FakeApi(news_titles=["정가네 12월 16일 개봉"]), agent)

    with _db(settings) as connection:
        seen = connection.execute("SELECT COUNT(*) FROM season_news_seen").fetchone()[0]
    assert any(warning.startswith("뉴스 일정 AI:") for warning in report.warnings)
    assert (seen, _fetched(settings, "NEWS")) == (0, set())


def test_without_the_data_go_key_the_other_sources_still_refresh(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, env={k: v for k, v in ENV.items() if k != "DATA_GO_KR_SERVICE_KEY"})
    api = FakeApi(news_titles=["정가네 12월 16일 개봉"])

    report = _refresh(settings, api, FakeAgent())

    assert "DATA_GO_KR_SERVICE_KEY" in report.warnings[0]
    assert api.data_go_requests() == 0
    assert _labels(report) == [
        "뉴스 일정 — 새 기사 1건에서",
        "재테크 · 정책 일정 2027-01 · 2027-02",
        "연례 행사 2027-01 · 2027-02",
    ]


def test_last_years_annual_events_go_to_the_ai_under_their_base_key(settings: Settings) -> None:
    sunrise = SeasonEvent("seasonal", "새해 해돋이", date(2026, 1, 1), date(2026, 1, 1), "", "연례 행사 x")
    with _db(settings) as connection:
        upsert_events(connection, [StoredEvent("ANNUAL", "new-year-sunrise-2026", sunrise)], now=iso(NOW))
    agent = FakeAgent()

    _refresh(settings, FakeApi(), agent)

    call = agent.annual_calls[0]
    assert (call["month_from"], call["month_to"]) == (date(2027, 1, 1), date(2027, 2, 28))
    assert call["last_year"] == [LastYearEvent("new-year-sunrise", sunrise)]


def _annual_item(**fields: str) -> AnnualItem:
    values = {
        "key": "new-year-sunrise",
        "name": "새해 해돋이",
        "kind": "seasonal",
        "start": "2027-01-01",
        "end": "2027-01-01",
        "where": "",
        "source": "https://www.kasa.go.kr/sunrise",
    }
    return AnnualItem.model_validate({**values, **fields})


@pytest.mark.parametrize(("link_status", "keys"), [(200, ["new-year-sunrise-2027"]), (404, [])])
def test_annual_events_are_stored_under_key_and_year_only_when_their_source_opens(
    settings: Settings, link_status: int, keys: list[str]
) -> None:
    agent = FakeAgent(annual=[AnnualPick(items=[_annual_item()])])

    _refresh(settings, FakeApi(), agent, link_status=link_status)

    with _db(settings) as connection:
        rows = connection.execute("SELECT EVENT_KEY FROM season_events WHERE SOURCE = 'ANNUAL'").fetchall()
    assert [row[0] for row in rows] == keys


def _due(fetches: Mapping[SeasonSource, Mapping[str, str]], today: date) -> SeasonDue:
    return plan_due(fetches, SEASON, today=today)


def _at(day: date) -> str:
    return datetime(day.year, day.month, day.day, 1, 0, tzinfo=KST).isoformat()


def test_a_first_fill_fetches_the_horizon_months_and_researches_the_next_two_months() -> None:
    due = _due({}, date(2026, 12, 1))

    assert due == SeasonDue(
        special_months=(date(2026, 12, 1), date(2027, 1, 1)),
        last_year_months=(date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1)),
        festivals=True,
        news=True,
        annual_months=(date(2027, 1, 1), date(2027, 2, 1)),
        money_months=(date(2027, 1, 1), date(2027, 2, 1)),
    )


def test_last_years_months_around_the_horizon_are_fetched_once_and_never_again() -> None:
    long_ago = _at(date(2026, 1, 1))
    fetched = {label: long_ago for label in ("2025-11", "2025-12", "2026-01", "2026-02", "2026-12", "2027-01")}

    due = _due({"SPECIAL_DAY": fetched}, date(2026, 12, 22))

    assert (due.last_year_months, due.special_months) == (
        (date(2026, 3, 1),),
        (date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1)),
    )


@pytest.mark.parametrize(("days_ago", "months"), [(6, ()), (7, (date(2026, 12, 1), date(2027, 1, 1)))])
def test_months_in_the_horizon_are_fetched_again_after_the_special_day_interval(
    days_ago: int, months: tuple[date, ...]
) -> None:
    fetched = _at(date(2026, 12, 10) - timedelta(days=days_ago))

    due = _due({"SPECIAL_DAY": {"2026-12": fetched, "2027-01": fetched}}, date(2026, 12, 10))

    assert due.special_months == months


def test_a_month_entering_the_horizon_is_fetched_with_the_months_already_due_only() -> None:
    fetched = _at(date(2026, 12, 20))

    due = _due({"SPECIAL_DAY": {"2026-12": fetched, "2027-01": fetched}}, date(2026, 12, 22))

    assert due.special_months == (date(2027, 2, 1),)


@pytest.mark.parametrize(("days_ago", "due"), [(6, False), (7, True)])
def test_festivals_and_news_are_due_again_after_their_interval(days_ago: int, due: bool) -> None:
    fetched = _at(date(2026, 12, 8) - timedelta(days=days_ago))

    result = _due({"FESTIVAL": {"": fetched}, "NEWS": {"": fetched}}, date(2026, 12, 8))

    assert (result.festivals, result.news) == (due, due)


@pytest.mark.parametrize(
    ("today", "months"),
    [(date(2026, 12, 20), ()), (date(2027, 1, 2), (date(2027, 2, 1), date(2027, 3, 1)))],
)
def test_annual_research_runs_once_a_month_for_the_next_two_months(today: date, months: tuple[date, ...]) -> None:
    assert _due({"ANNUAL": {"2026-12": _at(date(2026, 12, 1))}}, today).annual_months == months


def test_an_unreachable_annual_source_leaves_the_month_to_be_researched_again(settings: Settings) -> None:
    agent = FakeAgent(annual=[AnnualPick(items=[_annual_item()])])

    with _db(settings) as connection:
        run_log = RunLog(settings.paths.runs_dir, new_run_key(NOW), known_secrets=(), now=lambda: NOW)

        def offline(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("이름을 찾지 못함", request=request)

        report = refresh_in_run(
            settings,
            connection,
            None,
            run_log,
            transport=httpx.MockTransport(FakeApi()),
            link_transport=httpx.MockTransport(offline),
            now=lambda: NOW,
            sleep=lambda _: None,
            agent_factory=lambda *_: agent,
        )
        due = due_sources(connection, settings.season, today=NOW.date())

    assert any(warning.startswith("연례 행사: 출처 1곳에 모두 접속하지 못해") for warning in report.warnings)
    assert (_fetched(settings, "ANNUAL"), due.annual_months) == (set(), (date(2027, 1, 1), date(2027, 2, 1)))


def test_one_unreachable_source_among_reachable_ones_is_dropped_and_the_month_is_recorded(settings: Settings) -> None:
    reachable = _annual_item()
    invented = _annual_item(key="lost-festival", name="없는 축제", source="https://invented.seoul.go.kr/x")
    agent = FakeAgent(annual=[AnnualPick(items=[reachable, invented])])

    def links(request: httpx.Request) -> httpx.Response:
        if request.url.host == "invented.seoul.go.kr":
            raise httpx.ConnectError("이름을 찾지 못함", request=request)
        return httpx.Response(200)

    with _db(settings) as connection:
        run_log = RunLog(settings.paths.runs_dir, new_run_key(NOW), known_secrets=(), now=lambda: NOW)
        report = refresh_in_run(
            settings,
            connection,
            None,
            run_log,
            transport=httpx.MockTransport(FakeApi()),
            link_transport=httpx.MockTransport(links),
            now=lambda: NOW,
            sleep=lambda _: None,
            agent_factory=lambda *_: agent,
        )
        keys = [row[0] for row in connection.execute("SELECT EVENT_KEY FROM season_events WHERE SOURCE = 'ANNUAL'")]

    assert keys == ["new-year-sunrise-2027"]
    assert _fetched(settings, "ANNUAL") == {"2026-12"}
    assert not any(warning.startswith("연례 행사:") for warning in report.warnings)


COSTLY = Spent(AgentStepError("SEASON_ANNUAL", FailureKind.OTHER, "응답 모양"), cost_usd=1.84)
NEXT_TWO_MONTHS = (date(2027, 1, 1), date(2027, 2, 1))
DROPPED = "출처가 열리지 않는 행사 버림"


def _offline(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("이름을 찾지 못함", request=request)


def _annual_due(settings: Settings, today: date) -> tuple[date, ...]:
    with _db(settings) as connection:
        return due_sources(connection, settings.season, today=today).annual_months


def _annual_warnings(report: SeasonReport) -> list[str]:
    return [warning for warning in report.warnings if warning.startswith("연례 행사")]


def _attempt(settings: Settings, kind: str, at: datetime) -> SeasonReport:
    if kind == "ai":
        return _refresh(settings, FakeApi(), FakeAgent(annual=[COSTLY]), now=at)
    agent = FakeAgent(annual=[AnnualPick(items=[_annual_item()])])
    return _refresh(settings, FakeApi(), agent, now=at, links=_offline)


def test_a_first_costly_annual_failure_leaves_the_month_for_one_more_search(settings: Settings) -> None:
    report = _attempt(settings, "ai", NOW)

    assert _annual_warnings(report) == [
        "연례 행사 AI 실패(other) — 다음 실행에서 한 번 더 찾습니다: [SEASON_ANNUAL] 응답 모양"
    ]
    assert _annual_due(settings, NOW.date()) == NEXT_TWO_MONTHS


@pytest.mark.parametrize(
    ("first", "second"), [("ai", "offline"), ("offline", "ai")], ids=["ai_then_net", "net_then_ai"]
)
def test_a_second_costly_failure_in_the_month_records_it_and_stops_searching(
    settings: Settings, first: str, second: str
) -> None:
    _attempt(settings, first, NOW)

    report = _attempt(settings, second, NOW + timedelta(hours=1))

    assert len(_annual_warnings(report)) == 1
    assert "이 달 두 번째 실패라 2027-01 · 2027-02 연례 행사는 다시 찾지 않습니다" in _annual_warnings(report)[0]
    assert (_fetched(settings, "ANNUAL"), _annual_due(settings, NOW.date())) == ({"2026-12"}, ())


def test_annual_failures_without_a_recorded_cost_are_not_counted(settings: Settings) -> None:
    errors: list[AgentStepError | Spent] = [
        AgentStepError("SEASON_ANNUAL", FailureKind.LIMIT, "여유 있는 계정이 없습니다"),
        AgentStepError("SEASON_ANNUAL", FailureKind.AUTH, "invalid auth token"),
        AgentStepError("USAGE_CHECK", FailureKind.OTHER, "연결하지 못했습니다"),
        COSTLY,
    ]

    reports = [
        _refresh(settings, FakeApi(), FakeAgent(annual=[error]), now=NOW + timedelta(hours=hour))
        for hour, error in enumerate(errors)
    ]

    warnings = [_annual_warnings(report)[0] for report in reports]
    assert ["횟수에 세지 않음" in warning for warning in warnings] == [True, True, True, False]
    assert "다음 실행에서 한 번 더 찾습니다" in warnings[3]
    assert _annual_due(settings, NOW.date()) == NEXT_TWO_MONTHS


def test_a_failure_last_month_does_not_count_toward_this_months_search(settings: Settings) -> None:
    _attempt(settings, "ai", NOW)
    january = datetime(2027, 1, 2, 10, 0, tzinfo=KST)

    report = _attempt(settings, "ai", january)

    assert "다음 실행에서 한 번 더 찾습니다" in _annual_warnings(report)[0]
    assert _annual_due(settings, january.date()) == (date(2027, 2, 1), date(2027, 3, 1))


def test_unreachable_and_missing_sources_together_are_not_taken_as_a_network_failure(settings: Settings) -> None:
    unreachable = _annual_item(key="lost-festival", name="없는 축제", source="https://invented.seoul.go.kr/x")
    missing = _annual_item(key="gone-festival", name="지난 축제", source="https://www.seoul.go.kr/gone")

    def links(request: httpx.Request) -> httpx.Response:
        if request.url.host == "invented.seoul.go.kr":
            raise httpx.ConnectError("이름을 찾지 못함", request=request)
        return httpx.Response(404)

    report = _refresh(settings, FakeApi(), FakeAgent(annual=[AnnualPick(items=[unreachable, missing])]), links=links)

    assert _fetched(settings, "ANNUAL") == {"2026-12"}
    assert _annual_warnings(report) == []
    assert len([problem for problem in report.problems if problem.startswith(DROPPED)]) == 2


def test_two_items_sharing_an_unreachable_source_count_as_one_place(settings: Settings) -> None:
    items = [_annual_item(), _annual_item(key="sunrise-festival", name="해맞이 축제")]

    report = _refresh(settings, FakeApi(), FakeAgent(annual=[AnnualPick(items=items)]), links=_offline)

    assert _annual_warnings(report) == [
        "연례 행사: 출처 1곳에 모두 접속하지 못해(네트워크) 다음 실행에서 한 번 더 찾습니다"
    ]
    assert len([problem for problem in report.problems if problem.startswith(DROPPED)]) == 2
    assert not any(label.startswith("연례 행사") for label in report.fetched)


def test_a_normal_special_day_response_without_any_day_keeps_the_stored_month(settings: Settings) -> None:
    _refresh(settings, FakeApi(), FakeAgent())
    with _db(settings) as connection:
        before = connection.execute("SELECT NAME FROM season_events WHERE SOURCE = 'SPECIAL_DAY'").fetchall()
    later = NOW + timedelta(days=SEASON.special_every_days)

    report = _refresh(settings, FakeApi(special_empty=True), FakeAgent(), now=later)

    with _db(settings) as connection:
        after = connection.execute("SELECT NAME FROM season_events WHERE SOURCE = 'SPECIAL_DAY'").fetchall()
        due = due_sources(connection, settings.season, today=later.date())
    assert [warning.split(":")[0] for warning in report.warnings if "0건" in warning] == [
        "특일 2026-12",
        "특일 2027-01",
    ]
    assert [tuple(row) for row in after] == [tuple(row) for row in before] != []
    assert due.special_months == (date(2026, 12, 1), date(2027, 1, 1))


@pytest.mark.parametrize(
    ("cost_usd", "elapsed_seconds", "counted"),
    [(0.0, 1.0, False), (None, 1.0, False), (None, float(FIXTURE.agent.timeout_seconds), True)],
    ids=["zero_cost_row", "no_cost_quick_failure", "no_cost_timed_out"],
)
def test_an_annual_failure_counts_only_when_it_recorded_a_cost_or_timed_out(
    settings: Settings, cost_usd: float | None, elapsed_seconds: float, counted: bool
) -> None:
    failure = Spent(AgentStepError("SEASON_ANNUAL", FailureKind.OTHER, "끊김"), cost_usd, elapsed_seconds)

    report = _refresh(settings, FakeApi(), FakeAgent(annual=[failure]))

    warning = _annual_warnings(report)[0]
    assert ("다음 실행에서 한 번 더 찾습니다" in warning, "횟수에 세지 않음" in warning) == (counted, not counted)


def test_counting_an_annual_failure_without_a_run_record_is_an_invariant_violation(settings: Settings) -> None:
    agent = FakeAgent(annual=[AgentStepError("SEASON_ANNUAL", FailureKind.OTHER, "끊김")])

    with _db(settings) as connection, pytest.raises(RuntimeError, match="내부 불변조건 위반"):
        refresh_in_run(
            settings,
            connection,
            None,
            RunLog(settings.paths.runs_dir, new_run_key(NOW), known_secrets=(), now=lambda: NOW),
            transport=httpx.MockTransport(FakeApi()),
            now=lambda: NOW,
            sleep=lambda _: None,
            agent_factory=lambda *_: agent,
        )


MONEY_COSTLY = Spent(AgentStepError("SEASON_MONEY", FailureKind.OTHER, "응답 모양"), cost_usd=1.84)


def _money_item(**fields: str) -> MoneyItem:
    values = {
        "key": "year-end-tax-simplified",
        "name": "연말정산 간소화 서비스 개통",
        "kind": "policy",
        "start": "2027-01-15",
        "end": "",
        "where": "홈택스",
        "source": "https://www.nts.go.kr/x",
    }
    return MoneyItem.model_validate({**values, **fields})


def _money_warnings(report: SeasonReport) -> list[str]:
    return [warning for warning in report.warnings if warning.startswith("재테크 · 정책 일정")]


def test_money_research_is_due_by_its_own_record_even_after_this_months_annual_research() -> None:
    due = _due({"ANNUAL": {"2026-12": _at(date(2026, 12, 1))}}, date(2026, 12, 7))

    assert (due.annual_months, due.money_months) == ((), (date(2027, 1, 1), date(2027, 2, 1)))


def test_money_schedules_are_stored_under_their_own_source_and_month_record(settings: Settings) -> None:
    agent = FakeAgent(annual=[AnnualPick(items=[_annual_item()])], money=[MoneyPick(items=[_money_item()])])

    _refresh(settings, FakeApi(), agent)

    with _db(settings) as connection:
        rows = connection.execute(
            "SELECT SOURCE, EVENT_KEY, KIND, CITE FROM season_events WHERE SOURCE IN ('ANNUAL', 'MONEY')"
            " ORDER BY SOURCE"
        ).fetchall()
    assert [tuple(row) for row in rows] == [
        ("ANNUAL", "new-year-sunrise-2027", "seasonal", "연례 행사 https://www.kasa.go.kr/sunrise"),
        ("MONEY", "year-end-tax-simplified-2027", "policy", "재테크 · 정책 일정 https://www.nts.go.kr/x"),
    ]
    assert (_fetched(settings, "ANNUAL"), _fetched(settings, "MONEY")) == ({"2026-12"}, {"2026-12"})


def test_the_annual_search_gets_this_runs_money_schedules_as_already_known(settings: Settings) -> None:
    agent = FakeAgent(money=[MoneyPick(items=[_money_item()])])

    _refresh(settings, FakeApi(), agent)

    assert "연말정산 간소화 서비스 개통" in [event.name for event in agent.annual_calls[0]["known"]]


def test_last_years_events_go_only_to_the_search_that_found_them(settings: Settings) -> None:
    sunrise = SeasonEvent("seasonal", "새해 해돋이", date(2026, 1, 1), date(2026, 1, 1), "", "연례 행사 x")
    tax = SeasonEvent("policy", "연말정산 간소화", date(2026, 1, 15), date(2026, 1, 15), "", "재테크 · 정책 일정 x")
    with _db(settings) as connection:
        upsert_events(
            connection,
            [
                StoredEvent("ANNUAL", "new-year-sunrise-2026", sunrise),
                StoredEvent("MONEY", "year-end-tax-simplified-2026", tax),
            ],
            now=iso(NOW),
        )
    agent = FakeAgent()

    _refresh(settings, FakeApi(), agent)

    assert agent.annual_calls[0]["last_year"] == [LastYearEvent("new-year-sunrise", sunrise)]
    assert agent.money_calls[0]["last_year"] == [LastYearEvent("year-end-tax-simplified", tax)]


def test_an_annual_failure_does_not_count_toward_the_money_search(settings: Settings) -> None:
    free = AgentStepError("SEASON_MONEY", FailureKind.LIMIT, "여유 있는 계정이 없습니다")
    _refresh(settings, FakeApi(), FakeAgent(annual=[COSTLY], money=[free]))

    report = _refresh(settings, FakeApi(), FakeAgent(money=[MONEY_COSTLY]), now=NOW + timedelta(hours=1))

    assert _money_warnings(report) == [
        "재테크 · 정책 일정 AI 실패(other) — 다음 실행에서 한 번 더 찾습니다: [SEASON_MONEY] 응답 모양"
    ]
    assert (_fetched(settings, "ANNUAL"), _fetched(settings, "MONEY")) == ({"2026-12"}, set())


def test_a_second_costly_money_failure_in_the_month_stops_the_money_search(settings: Settings) -> None:
    _refresh(settings, FakeApi(), FakeAgent(money=[MONEY_COSTLY]))

    report = _refresh(settings, FakeApi(), FakeAgent(money=[MONEY_COSTLY]), now=NOW + timedelta(hours=1))

    assert (
        "이 달 두 번째 실패라 2027-01 · 2027-02 재테크 · 정책 일정은 다시 찾지 않습니다" in _money_warnings(report)[0]
    )
    assert _fetched(settings, "MONEY") == {"2026-12"}
