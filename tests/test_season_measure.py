import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST, iso
from blog_auto.config import Settings, load_settings
from blog_auto.db.connection import connect, transaction
from blog_auto.db.runs import start_run
from blog_auto.db.season import SeasonMeasure, StoredEvent, record_fetch, season_measures, upsert_events
from blog_auto.runlog import RunLog, new_run_key
from blog_auto.season.board import SeasonLine, event_signature, load_board
from blog_auto.season.events import SeasonEvent, SeasonKind
from blog_auto.season.measure import measure_in_run
from blog_auto.season.refresh import SeasonReport
from blog_auto.season.terms import TermInput, TermsItem, TermsPick, accept_terms

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=KST)
ENV = {
    "NAVER_CLIENT_ID": "hub-client-id-0001",
    "NAVER_CLIENT_SECRET": "hub-client-secret-0001",
    "NAVER_AD_CUSTOMER_ID": "1234567",
    "NAVER_AD_API_KEY": "ad-api-key-0001",
    "NAVER_AD_SECRET_KEY": "ad-secret-key-0001",
}
FESTIVAL_START = date(2026, 12, 20)


@dataclass
class FakeApi:
    volumes: Mapping[str, int] = field(default_factory=dict)
    series: Mapping[str, Mapping[date, float]] = field(default_factory=dict)
    searchad_status: int = 200
    datalab_status: int = 200
    missing: frozenset[str] = frozenset()
    requests: list[httpx.Request] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/keywordstool":
            if self.searchad_status != 200:
                return httpx.Response(self.searchad_status, json={"title": "Too Many Requests"})
            hints = request.url.params["hintKeywords"].split(",")
            rows = [_row(hint, self.volumes.get(hint)) for hint in hints if hint not in self.missing]
            rows.append(_row("연관키워드", 999999))
            return httpx.Response(200, json={"keywordList": rows})
        if request.url.path == "/search-trend/v1/search":
            if self.datalab_status != 200:
                return httpx.Response(self.datalab_status, json={"errorMessage": "server error"})
            body = json.loads(request.content)
            results = [
                {
                    "title": group["groupName"],
                    "data": [
                        {"period": day.isoformat(), "ratio": ratio}
                        for day, ratio in sorted(self.series.get(group["groupName"], {}).items())
                    ],
                }
                for group in body["keywordGroups"]
            ]
            return httpx.Response(200, json={"results": results})
        raise AssertionError(f"예상하지 못한 요청: {request.url}")

    def paths(self) -> list[str]:
        return [request.url.path for request in self.requests]


def _row(keyword: str, volume: int | None) -> dict[str, object]:
    if volume is None:
        return {"relKeyword": keyword, "monthlyPcQcCnt": "< 10", "monthlyMobileQcCnt": "< 10", "compIdx": "낮음"}
    return {"relKeyword": keyword, "monthlyPcQcCnt": 0, "monthlyMobileQcCnt": volume, "compIdx": "낮음"}


@dataclass
class FakeTermAgent:
    picks: list[TermsPick | AgentStepError] = field(default_factory=list)
    calls: list[list[str]] = field(default_factory=list)

    def suggest_terms(self, inputs: Sequence[TermInput], *, today: date) -> TermsPick:
        self.calls.append([item.name for item in inputs])
        pick = self.picks.pop(0) if self.picks else TermsPick(items=[])
        if isinstance(pick, AgentStepError):
            raise pick
        return pick


def _pick(name_id: str, *terms: str, common_name: bool = False) -> TermsPick:
    return TermsPick(items=[TermsItem(id=name_id, terms=list(terms), common_name=common_name)])


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    return _settings(write_config, tmp_path, ENV)


def _settings(write_config: WriteConfig, tmp_path: Path, env: Mapping[str, str]) -> Settings:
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


@contextmanager
def _db(settings: Settings) -> Iterator[sqlite3.Connection]:
    connection = connect(settings.paths.db_file)
    try:
        yield connection
    finally:
        connection.close()


def _store(settings: Settings, *events: tuple[str, SeasonKind, date]) -> list[SeasonEvent]:
    stored = [SeasonEvent(kind, name, start, start, "", "test") for name, kind, start in events]
    with _db(settings) as connection, transaction(connection):
        upsert_events(
            connection,
            [StoredEvent("FESTIVAL", f"key-{event.name}", event) for event in stored],
            now=iso(NOW),
        )
    return stored


def _measure(settings: Settings, api: FakeApi, agent: FakeTermAgent, *, now: datetime = NOW) -> SeasonReport:
    report = SeasonReport()
    with _db(settings) as connection:
        run_log = RunLog(
            settings.paths.runs_dir, new_run_key(now), known_secrets=settings.secret_values(), now=lambda: now
        )
        run_id = start_run(
            connection, run_key=run_log.run_key, command="SEASON", trigger_type="MANUAL", started_at=iso(now)
        )
        measure_in_run(
            settings,
            connection,
            run_id,
            run_log,
            report,
            transport=httpx.MockTransport(api),
            now=lambda: now,
            sleep=lambda _: None,
            agent_factory=lambda _connection, _run_id, _log: agent,
        )
    return report


def _measures(settings: Settings) -> dict[str, SeasonMeasure]:
    with _db(settings) as connection:
        return season_measures(connection)


def _flat(start: date, end: date, ratio: float) -> dict[date, float]:
    return {start + timedelta(days=offset): ratio for offset in range((end - start).days + 1)}


def test_a_due_event_is_stored_with_its_largest_term_and_last_years_estimate(settings: Settings) -> None:
    [event] = _store(settings, ("얼음나라화천 산천어축제", "festival", FESTIVAL_START))
    series = {**_flat(date(2025, 11, 28), date(2025, 12, 27), 5.0), **_flat(date(2026, 11, 1), date(2026, 11, 30), 1.0)}
    api = FakeApi(volumes={"얼음나라화천산천어축제": 5530, "화천산천어축제": 34410}, series={"화천산천어축제": series})

    report = _measure(settings, api, FakeTermAgent(picks=[_pick("e1", "화천 산천어축제")]))

    measure = _measures(settings)[event_signature(event)]
    assert (measure.term, measure.volume, measure.last_year_volume, measure.score) == (
        "화천산천어축제",
        34410,
        172050,
        172050,
    )
    assert (measure.terms, report.fetched, report.warnings) == (("화천 산천어축제",), ["시즌 검색량 1건"], [])


RECENT = _flat(date(2026, 11, 1), date(2026, 11, 30), 1.0)


def _around(anchor: date, first_offset: int) -> dict[date, float]:
    return _flat(anchor + timedelta(days=first_offset), anchor + timedelta(days=7), 10.0)


def _datalab_bodies(api: FakeApi) -> list[dict[str, object]]:
    return [json.loads(request.content) for request in api.requests if request.url.path == "/search-trend/v1/search"]


def test_last_years_rise_is_stored_from_one_request_reaching_back_past_the_lookback(settings: Settings) -> None:
    [event] = _store(settings, ("제야의 종", "festival", FESTIVAL_START))
    anchor = date(2025, 12, 20)
    api = FakeApi(volumes={"제야의종": 2730}, series={"제야의종": {**_around(anchor, -4), **RECENT}})

    _measure(settings, api, FakeTermAgent(picks=[_pick("e1")]))

    measure = _measures(settings)[event_signature(event)]
    lookback = settings.season.rise_lookback_days
    assert (measure.rise_lead_days, [body["startDate"] for body in _datalab_bodies(api)]) == (
        3,
        [(anchor - timedelta(days=lookback + 6)).isoformat()],
    )


def _store_holiday(settings: Settings, *days: tuple[str, date]) -> list[SeasonEvent]:
    stored = [SeasonEvent("holiday", name, day, day, "", "test") for name, day in days]
    with _db(settings) as connection, transaction(connection):
        upsert_events(
            connection,
            [StoredEvent("SPECIAL_DAY", f"{event.start:%Y%m%d}-{event.name}", event, day_off=True) for event in stored],
            now=iso(NOW),
        )
    return stored


def _record_special_months(settings: Settings, *labels: str) -> None:
    with _db(settings) as connection, transaction(connection):
        for label in labels:
            record_fetch(connection, "SPECIAL_DAY", label, fetched_at=iso(NOW), run_id=None, event_count=1)


HOLIDAY = date(2026, 12, 23)
LAST_YEAR_HOLIDAY = date(2026, 1, 2)


def test_a_holidays_rise_is_measured_from_the_same_holiday_last_year(settings: Settings) -> None:
    [event, _] = _store_holiday(settings, ("설날", HOLIDAY), ("설날", LAST_YEAR_HOLIDAY))
    _record_special_months(settings, "2025-11", "2025-12", "2026-01")
    api = FakeApi(volumes={"설날": 50000}, series={"설날": {**_around(LAST_YEAR_HOLIDAY, -3), **RECENT}})

    report = _measure(settings, api, FakeTermAgent(picks=[_pick("e1")]))

    assert (_measures(settings)[event_signature(event)].rise_lead_days, report.problems) == (2, [])


def test_a_holiday_without_last_years_special_days_is_estimated_from_the_same_date_without_a_rise(
    settings: Settings,
) -> None:
    [event, _] = _store_holiday(settings, ("설날", HOLIDAY), ("설날", LAST_YEAR_HOLIDAY))
    _record_special_months(settings, "2025-11", "2025-12")
    api = FakeApi(volumes={"설날": 50000}, series={"설날": {**_around(LAST_YEAR_HOLIDAY, -3), **RECENT}})

    report = _measure(settings, api, FakeTermAgent(picks=[_pick("e1")]))

    measure = _measures(settings)[event_signature(event)]
    assert (measure.rise_lead_days, measure.last_year_volume is not None) == (None, True)
    assert report.problems == [
        "작년 특일을 받지 못해 공휴일 일정 1건은 작년 같은 날짜로 어림하고"
        " 검색이 오르기 시작한 날은 재지 않았습니다(작년 특일을 받은 뒤 다시 잴 때 잽니다)"
    ]


def test_a_long_holiday_whose_holidays_moved_differently_is_stored_without_a_rise(settings: Settings) -> None:
    _store_holiday(
        settings,
        ("어린이날", HOLIDAY),
        ("부처님오신날", HOLIDAY),
        ("어린이날", date(2025, 12, 23)),
        ("부처님오신날", LAST_YEAR_HOLIDAY),
    )
    joint = SeasonEvent("holiday", "어린이날 · 부처님오신날 연휴", HOLIDAY, HOLIDAY + timedelta(days=1), "", "test")
    with _db(settings) as connection, transaction(connection):
        upsert_events(
            connection,
            [StoredEvent("MANUAL", "joint", joint, publish_from=date(2026, 12, 5), publish_to=date(2026, 12, 12))],
            now=iso(NOW),
        )
    _record_special_months(settings, "2025-11", "2025-12", "2026-01")
    terms = ("어린이날부처님오신날연휴", "어린이날", "부처님오신날")
    series = {term: dict(RECENT) for term in terms} | {terms[0]: {**_around(date(2025, 12, 23), -3), **RECENT}}
    api = FakeApi(volumes=dict.fromkeys(terms, 50000), series=series)

    report = _measure(settings, api, FakeTermAgent())

    measure = _measures(settings)[event_signature(joint)]
    assert (measure.rise_lead_days, measure.last_year_volume is not None) == (None, True)
    assert not any(problem.startswith("작년 특일을 받지 못해") for problem in report.problems)


def test_a_release_with_a_common_name_is_scored_by_its_other_terms_now_and_becomes_weak(settings: Settings) -> None:
    [event] = _store(settings, ("현혹", "release", FESTIVAL_START))
    api = FakeApi(volumes={"현혹": 64600, "현혹영화": 3000})

    _measure(settings, api, FakeTermAgent(picks=[_pick("e1", "현혹 영화", common_name=True)]))

    with _db(settings) as connection:
        board = load_board(connection, settings.season, today=NOW.date(), recent_since=iso(NOW))
    [line] = board.lines
    assert (line.signature, line.state, line.measure and line.measure.score) == (event_signature(event), "weak", 3000)
    assert "/search-trend/v1/search" not in api.paths()


def test_terms_are_asked_once_and_a_fresh_measure_is_not_repeated(settings: Settings) -> None:
    _store(settings, ("화천 산천어축제", "festival", FESTIVAL_START))
    api = FakeApi(volumes={"화천산천어축제": 34410})
    agent = FakeTermAgent(picks=[_pick("e1", "산천어축제")])

    _measure(settings, api, agent)
    api.requests.clear()
    _measure(settings, api, agent, now=NOW + timedelta(days=6))
    unchanged = list(api.requests)
    _measure(settings, api, agent, now=NOW + timedelta(days=7))

    assert (len(agent.calls), unchanged, "/keywordstool" in api.paths()) == (1, [], True)


def _line(settings: Settings, now: datetime = NOW) -> SeasonLine:
    with _db(settings) as connection:
        [line] = load_board(connection, settings.season, today=now.date(), recent_since=iso(now)).lines
    return line


def test_after_an_ai_failure_the_name_measure_is_not_weak_and_the_terms_are_asked_again_next_run(
    settings: Settings,
) -> None:
    _store(settings, ("화천 산천어축제", "festival", FESTIVAL_START))
    agent = FakeTermAgent(picks=[AgentStepError("SEASON_TERMS", FailureKind.OTHER, "응답 모양")])
    api = FakeApi(volumes={"화천산천어축제": 500})

    report = _measure(settings, api, agent)
    first = _line(settings)
    _measure(settings, api, agent, now=NOW + timedelta(hours=1))

    assert first.measure is not None
    assert (first.measure.term, first.measure.terms, first.state, len(agent.calls)) == (
        "화천산천어축제",
        None,
        "window",
        2,
    )
    assert [warning.split(" —")[0] for warning in report.warnings] == ["시즌 검색어 AI 실패"]


def test_a_failed_last_year_series_stores_neither_the_measure_nor_its_new_terms(settings: Settings) -> None:
    _store(settings, ("제야의 종", "festival", FESTIVAL_START))
    api = FakeApi(volumes={"제야의종": 2730}, datalab_status=500)

    report = _measure(settings, api, FakeTermAgent(picks=[_pick("e1")]))

    assert _measures(settings) == {}
    assert report.problems == ["재다 만 시즌 일정 1건은 저장하지 않고 다음 갱신에 다시 잽니다"]
    assert [warning.split(" —")[0] for warning in report.warnings] == ["시즌 일정의 작년 검색수를 재지 못했습니다"]


def test_a_term_without_a_searchad_row_stores_neither_the_measure_nor_its_new_terms(settings: Settings) -> None:
    _store(settings, ("화천 산천어축제", "festival", FESTIVAL_START))
    api = FakeApi(volumes={"화천산천어축제": 34410}, missing=frozenset({"산천어축제"}))

    report = _measure(settings, api, FakeTermAgent(picks=[_pick("e1", "산천어축제")]))

    assert _measures(settings) == {}
    assert report.problems == [
        "검색광고가 행을 주지 않은 검색어: 산천어축제",
        "재다 만 시즌 일정 1건은 저장하지 않고 다음 갱신에 다시 잽니다",
    ]


def test_new_terms_whose_measure_failed_do_not_make_the_old_name_measure_trusted(settings: Settings) -> None:
    _store(settings, ("1월1일 연휴", "festival", FESTIVAL_START))
    failing = FakeTermAgent(picks=[AgentStepError("SEASON_TERMS", FailureKind.OTHER, "응답 모양")])
    _measure(settings, FakeApi(volumes={"1월1일연휴": 10}), failing)
    answering = FakeTermAgent(picks=[_pick("e1", "신정 연휴"), _pick("e1", "신정 연휴")])

    _measure(settings, FakeApi(searchad_status=429), answering, now=NOW + timedelta(hours=1))
    line = _line(settings, NOW + timedelta(hours=1))
    _measure(settings, FakeApi(volumes={"1월1일연휴": 10, "신정연휴": 67360}), answering, now=NOW + timedelta(hours=2))

    measured = _line(settings, NOW + timedelta(hours=2)).measure
    assert line.measure is not None and measured is not None
    assert (line.measure.terms, line.measure.score, line.state) == (None, 10, "window")
    assert (len(answering.calls), measured.terms, measured.score) == (2, ("신정 연휴",), 67360)


def test_a_common_name_with_only_a_one_letter_term_is_not_stored_and_asked_again(settings: Settings) -> None:
    _store(settings, ("C", "release", FESTIVAL_START))
    agent = FakeTermAgent(picks=[_pick("e1", "C", common_name=True), _pick("e1", "C 영화", common_name=True)])
    api = FakeApi(volumes={"C영화": 20000})

    first = _measure(settings, api, agent)
    stored_after_first = _measures(settings)
    _measure(settings, api, agent, now=NOW + timedelta(hours=1))

    assert (stored_after_first, len(agent.calls), _line(settings).measure is not None) == ({}, 2, True)
    assert first.problems == [
        "검색어 꼴이 아니라 뺌: C 「C」",
        "이름이 일반 낱말인데 검색어가 없어 다음에 다시 묻습니다: C",
        "잴 검색어가 없어 저장하지 않은 시즌 일정(다음 갱신에 검색어를 다시 묻습니다): C",
    ]


def test_a_searchad_limit_stops_measuring_and_stores_nothing(settings: Settings) -> None:
    _store(settings, ("화천 산천어축제", "festival", FESTIVAL_START))

    report = _measure(settings, FakeApi(searchad_status=429), FakeTermAgent())

    assert _measures(settings) == {}
    assert [warning.split(" —")[0] for warning in report.warnings] == ["시즌 검색량을 재지 못했습니다"]


def test_passed_events_are_not_measured(settings: Settings) -> None:
    _store(settings, ("끝난 축제", "festival", date(2026, 12, 2)))
    api = FakeApi()

    report = _measure(settings, api, FakeTermAgent())

    assert (api.requests, report.fetched) == ([], [])


def test_without_the_searchad_keys_nothing_is_measured_and_the_warning_names_them(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path, {"NAVER_CLIENT_ID": "id-1", "NAVER_CLIENT_SECRET": "secret-1"})
    _store(settings, ("화천 산천어축제", "festival", FESTIVAL_START))
    api = FakeApi()

    report = _measure(settings, api, FakeTermAgent())

    assert api.requests == []
    assert report.warnings == [
        ".env 에 NAVER_AD_CUSTOMER_ID · NAVER_AD_API_KEY · NAVER_AD_SECRET_KEY 가 없어 시즌 검색량을 재지 않았습니다"
        " → docs/SETUP.md §8"
    ]


INPUTS = [
    TermInput("e1", "기독탄신일 연휴", "holiday", date(2026, 12, 25), ""),
    TermInput("e2", "청어", "release", date(2026, 12, 9), "영화 개봉"),
]


def test_accepted_terms_keep_punctuated_terms_as_words_and_drop_empty_extra_and_unknown_ones() -> None:
    pick = TermsPick(
        items=[
            TermsItem(
                id="e1",
                terms=["크리스마스  연휴", "크리스마스!", "!!!", "성탄절", "메리 크리스마스", "연말"],
                common_name=False,
            ),
            TermsItem(id="e9", terms=["없는 일정"], common_name=False),
        ]
    )

    accepted, problems = accept_terms(pick, INPUTS)

    assert accepted == {"e1": (("크리스마스 연휴", "크리스마스", "성탄절"), False)}
    assert problems == [
        "검색어 꼴이 아니라 뺌: 기독탄신일 연휴 「!!!」",
        "검색어가 3개를 넘어 뺌: 기독탄신일 연휴 「메리 크리스마스」",
        "검색어가 3개를 넘어 뺌: 기독탄신일 연휴 「연말」",
        "모르는 id 버림: e9",
        "검색어가 오지 않은 일정: 청어",
    ]


def test_a_common_name_answer_without_a_usable_term_is_not_kept_so_it_is_asked_again() -> None:
    pick = TermsPick(items=[TermsItem(id="e2", terms=["!!"], common_name=True)])

    accepted, problems = accept_terms(pick, INPUTS[1:])

    assert (accepted, problems) == (
        {},
        ["검색어 꼴이 아니라 뺌: 청어 「!!」", "이름이 일반 낱말인데 검색어가 없어 다음에 다시 묻습니다: 청어"],
    )


def test_an_answer_whose_terms_were_all_dropped_is_asked_again_but_a_deliberately_empty_one_is_kept() -> None:
    pick = TermsPick(
        items=[
            TermsItem(id="e1", terms=["!!", "C", "가" * 31], common_name=False),
            TermsItem(id="e2", terms=[], common_name=False),
        ]
    )

    accepted, problems = accept_terms(pick, INPUTS)

    assert accepted == {"e2": ((), False)}
    assert problems == [
        "검색어 꼴이 아니라 뺌: 기독탄신일 연휴 「!!」",
        "검색어 꼴이 아니라 뺌: 기독탄신일 연휴 「C」",
        f"검색어 꼴이 아니라 뺌: 기독탄신일 연휴 「{'가' * 31}」",
        "낸 검색어가 모두 빠져 다음에 다시 묻습니다: 기독탄신일 연휴",
    ]


def test_a_second_answer_for_the_same_event_is_dropped() -> None:
    pick = TermsPick(
        items=[
            TermsItem(id="e2", terms=["청어 영화"], common_name=True),
            TermsItem(id="e2", terms=["청어"], common_name=False),
        ]
    )

    accepted, problems = accept_terms(pick, INPUTS[1:])

    assert (accepted, problems) == ({"e2": (("청어 영화",), True)}, ["같은 일정의 답이 두 번이라 뒤는 버림: 청어"])
