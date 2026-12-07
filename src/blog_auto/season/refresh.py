import os
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Protocol

import httpx

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import iso, now_kst
from blog_auto.collector.apihub import ApiHubAuth
from blog_auto.collector.calllog import DbCallLog
from blog_auto.collector.command import call_limits
from blog_auto.collector.http import ApiCaller, CollectorError
from blog_auto.collector.naver_search import NaverSearchClient
from blog_auto.config import SeasonConfig, Settings
from blog_auto.db.connection import transaction
from blog_auto.db.runs import run_agent_calls
from blog_auto.db.season import (
    SOURCES,
    SeasonSource,
    StoredEvent,
    events_starting,
    fetched_periods,
    has_retry,
    mark_titles_seen,
    record_fetch,
    record_retry,
    replace_events,
    seen_titles,
    upsert_events,
)
from blog_auto.gates.sources import LINK_CHECK_AGENT, UrlChecker, UrlStatus
from blog_auto.runlog import RunLog
from blog_auto.season.ai import ClaudeSeasonAgent, SeasonAgent, SeasonAgentFactory
from blog_auto.season.annual import (
    MONEY_SOURCE,
    STEP_SEASON_ANNUAL,
    STEP_SEASON_MONEY,
    AnnualPick,
    LastYearEvent,
    MoneyPick,
    accept_annual,
    key_of,
)
from blog_auto.season.annual import SOURCE as ANNUAL_SOURCE
from blog_auto.season.datago import SPECIAL_DAY_OPERATIONS, DataGoClient
from blog_auto.season.events import SeasonEvent, SeasonSourceError
from blog_auto.season.festivals import parse_festivals
from blog_auto.season.months import add_months, last_year_months, month_first, month_label, month_last
from blog_auto.season.schedules import accept_schedules, month_queries, news_inputs, title_key
from blog_auto.season.special_days import merge_special_days, parse_days_off, parse_special_days
from blog_auto.season.table import horizon_last_day
from blog_auto.text import compact

WHOLE = ""
AHEAD_MONTHS = (1, 2)
STOP_KINDS = frozenset({FailureKind.AUTH, FailureKind.LIMIT})
SPECIAL_LABEL = "특일"
LAST_YEAR_SPECIAL_LABEL = "작년 특일"


@dataclass(frozen=True)
class YearlySearch:
    source: SeasonSource
    label: str
    label_topic: str
    step: str


ANNUAL_SEARCH = YearlySearch("ANNUAL", ANNUAL_SOURCE, f"{ANNUAL_SOURCE}는", STEP_SEASON_ANNUAL)
MONEY_SEARCH = YearlySearch("MONEY", MONEY_SOURCE, f"{MONEY_SOURCE}은", STEP_SEASON_MONEY)


class FindYearly(Protocol):
    def __call__(
        self,
        *,
        today: date,
        month_from: date,
        month_to: date,
        known: Sequence[SeasonEvent],
        last_year: Sequence[LastYearEvent],
        official_domains: Sequence[str],
    ) -> AnnualPick | MoneyPick: ...


@dataclass(frozen=True)
class SeasonDue:
    special_months: tuple[date, ...]
    last_year_months: tuple[date, ...]
    festivals: bool
    news: bool
    annual_months: tuple[date, ...]
    money_months: tuple[date, ...]

    @property
    def nothing(self) -> bool:
        return not (
            self.special_months
            or self.last_year_months
            or self.festivals
            or self.news
            or self.annual_months
            or self.money_months
        )

    def labels(self) -> list[str]:
        labels: list[str] = []
        if self.special_months:
            labels.append(f"{SPECIAL_LABEL} {_months(self.special_months)}")
        if self.last_year_months:
            labels.append(f"{LAST_YEAR_SPECIAL_LABEL} {_months(self.last_year_months)}")
        if self.festivals:
            labels.append("관광정보 행사")
        if self.news:
            labels.append("뉴스 일정")
        if self.annual_months:
            labels.append(f"{ANNUAL_SEARCH.label} {_months(self.annual_months)}")
        if self.money_months:
            labels.append(f"{MONEY_SEARCH.label} {_months(self.money_months)}")
        return labels


@dataclass
class SeasonReport:
    fetched: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"fetched": self.fetched, "warnings": self.warnings, "problems": self.problems}


def due_sources(connection: sqlite3.Connection, config: SeasonConfig, *, today: date) -> SeasonDue:
    return plan_due({source: fetched_periods(connection, source) for source in SOURCES}, config, today=today)


def plan_due(fetches: Mapping[SeasonSource, Mapping[str, str]], config: SeasonConfig, *, today: date) -> SeasonDue:
    special = fetches.get("SPECIAL_DAY", {})
    months: list[date] = []
    last_year: set[date] = set()
    month = month_first(today)
    while month <= horizon_last_day(today, config.horizon_days):
        fetched = special.get(month_label(month))
        if fetched is None or _day(fetched) <= today - timedelta(days=config.special_every_days):
            months.append(month)
        last_year.update(last_year_months(month))
        month = add_months(month, 1)
    return SeasonDue(
        special_months=tuple(months),
        last_year_months=tuple(sorted(past for past in last_year if month_label(past) not in special)),
        festivals=_stale(fetches.get("FESTIVAL", {}), today=today, every_days=config.festival_every_days),
        news=_stale(fetches.get("NEWS", {}), today=today, every_days=config.news_every_days),
        annual_months=_yearly_months(fetches.get("ANNUAL", {}), today=today),
        money_months=_yearly_months(fetches.get("MONEY", {}), today=today),
    )


def claude_season_agent_factory(
    settings: Settings,
) -> Callable[[sqlite3.Connection, int | None, RunLog], ClaudeSeasonAgent]:
    def build(connection: sqlite3.Connection, run_id: int | None, run_log: RunLog) -> ClaudeSeasonAgent:
        return ClaudeSeasonAgent(
            agent=settings.agent,
            connection=connection,
            run_id=run_id,
            run_log=run_log,
            environ=os.environ,
            known_secrets=settings.secret_values(),
            now=now_kst,
        )

    return build


def refresh_in_run(
    settings: Settings,
    connection: sqlite3.Connection,
    run_id: int | None,
    run_log: RunLog,
    *,
    transport: httpx.BaseTransport | None = None,
    link_transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    sleep: Callable[[float], None] = time.sleep,
    agent_factory: SeasonAgentFactory | None = None,
) -> SeasonReport:
    today = now().date()
    report = SeasonReport()
    due = due_sources(connection, settings.season, today=today)
    run_log.event("season", "due", due=due.labels())
    if due.nothing:
        return report
    refresh = _Refresh(settings, connection, run_id, now=now, today=today, report=report)
    with httpx.Client(timeout=settings.collector.request_timeout_seconds, transport=transport) as client:
        caller = ApiCaller(
            client,
            DbCallLog(connection, run_id, run_log),
            call_limits(settings.collector.limits),
            now=now,
            known_secrets=settings.secret_values(),
            sleep=sleep,
        )
        if due.special_months or due.last_year_months or due.festivals:
            refresh.data_go(caller, due)
        if due.news or due.annual_months or due.money_months:
            agent = (agent_factory or claude_season_agent_factory(settings))(connection, run_id, run_log)
            if due.news:
                refresh.news(caller, agent)
            if due.money_months:
                refresh.yearly(MONEY_SEARCH, agent.find_money, due.money_months, link_transport=link_transport)
            if due.annual_months:
                refresh.yearly(ANNUAL_SEARCH, agent.find_annual, due.annual_months, link_transport=link_transport)
    run_log.event("season", "refreshed", **report.as_dict())
    return report


class _Refresh:
    def __init__(
        self,
        settings: Settings,
        connection: sqlite3.Connection,
        run_id: int | None,
        *,
        now: Callable[[], datetime],
        today: date,
        report: SeasonReport,
    ) -> None:
        self._settings = settings
        self._config = settings.season
        self._connection = connection
        self._run_id = run_id
        self._now = now
        self._today = today
        self._last_day = horizon_last_day(today, settings.season.horizon_days)
        self._report = report

    def data_go(self, caller: ApiCaller, due: SeasonDue) -> None:
        key = self._settings.data_go_kr_service_key
        if key is None:
            self._report.warnings.append(
                ".env 에 DATA_GO_KR_SERVICE_KEY 가 없어 특일 · 관광정보를 받지 않았습니다 → docs/SETUP.md §11"
            )
            return
        client = DataGoClient(caller, key)
        months = [(month, SPECIAL_LABEL) for month in due.special_months]
        months += [(month, LAST_YEAR_SPECIAL_LABEL) for month in due.last_year_months]
        for month, label in months:
            if not self._special_month(client, month, label):
                return
        if due.festivals:
            self._festivals(client)

    def _special_month(self, client: DataGoClient, month: date, label: str) -> bool:
        try:
            texts = [text for operation in SPECIAL_DAY_OPERATIONS for text in client.special_days(operation, month)]
            events = merge_special_days([parse_special_days(text) for text in texts])
            days_off = {pair for text in texts for pair in parse_days_off(text)}
        except CollectorError as exc:
            self._report.warnings.append(f"{label} {month_label(month)}: {exc}")
            return exc.kind not in STOP_KINDS
        except SeasonSourceError as exc:
            self._report.warnings.append(f"{label} {month_label(month)}: {exc}")
            return True
        last = month_last(month)
        outside = [event for event in events if not month <= event.start <= last]
        self._report.problems += [f"{label} {month_label(month)} 밖의 날 뺌: {e.name} {e.start}" for e in outside]
        stored = [
            StoredEvent("SPECIAL_DAY", _day_key(event), event, day_off=(event.start, event.name) in days_off)
            for event in events
            if month <= event.start <= last
        ]
        if not stored:
            self._report.warnings.append(
                f"{label} {month_label(month)}: 응답은 정상인데 0건이라 저장된 특일을 그대로 두었습니다"
                " — 다음 실행에서 다시 받습니다"
            )
            return True
        moment = iso(self._now())
        with transaction(self._connection):
            replace_events(self._connection, "SPECIAL_DAY", start_from=month, start_to=last, events=stored, now=moment)
            record_fetch(
                self._connection,
                "SPECIAL_DAY",
                month_label(month),
                fetched_at=moment,
                run_id=self._run_id,
                event_count=len(stored),
            )
        self._report.fetched.append(f"{label} {month_label(month)} {len(stored)}건")
        return True

    def _festivals(self, client: DataGoClient) -> None:
        try:
            parsed = [parse_festivals(text) for text in client.festivals(self._today, self._last_day)]
        except (CollectorError, SeasonSourceError) as exc:
            self._report.warnings.append(f"관광정보 행사: {exc}")
            return
        self._report.problems += [problem for _, problems in parsed for problem in problems]
        stored = {
            _day_key(event): StoredEvent("FESTIVAL", _day_key(event), event)
            for events, _ in parsed
            for event in events
            if self._today <= event.start <= self._last_day
        }
        moment = iso(self._now())
        with transaction(self._connection):
            replace_events(
                self._connection,
                "FESTIVAL",
                start_from=self._today,
                start_to=self._last_day,
                events=list(stored.values()),
                now=moment,
            )
            record_fetch(
                self._connection, "FESTIVAL", WHOLE, fetched_at=moment, run_id=self._run_id, event_count=len(stored)
            )
        self._report.fetched.append(f"관광정보 행사 {len(stored)}건")

    def news(self, caller: ApiCaller, agent: SeasonAgent) -> None:
        client_id, client_secret = self._settings.naver_client_id, self._settings.naver_client_secret
        if client_id is None or client_secret is None:
            self._report.warnings.append(
                ".env 에 NAVER_CLIENT_ID · NAVER_CLIENT_SECRET 이 없어 뉴스 일정을 받지 않았습니다 → docs/SETUP.md §7"
            )
            return
        search = NaverSearchClient(caller, ApiHubAuth(client_id, client_secret))
        queries = [
            *self._config.news_queries,
            *month_queries(self._config.news_month_words, today=self._today, last_day=self._last_day),
        ]
        raw: list[Mapping[str, Any]] = []
        keys: list[str] = []
        failed = False
        for query in queries:
            try:
                items = search.news(query, self._config.news_display)
            except CollectorError as exc:
                self._report.warnings.append(f"뉴스 일정 「{query}」: {exc}")
                failed = True
                if exc.kind in STOP_KINDS:
                    break
                continue
            raw += [item.raw for item in items]
            keys += [title_key(item.title) for item in items]
        if failed and not raw:
            return
        inputs = news_inputs(raw, today=self._today, last_day=self._last_day, seen=seen_titles(self._connection, keys))
        events: list[SeasonEvent] = []
        if inputs:
            try:
                pick = agent.pick_schedules(inputs, today=self._today, last_day=self._last_day)
            except AgentStepError as exc:
                self._report.warnings.append(f"뉴스 일정 AI: {exc}")
                return
            events, problems = accept_schedules(pick, inputs, today=self._today, last_day=self._last_day)
            self._report.problems += problems
        stored = [StoredEvent("NEWS", compact(event.name), event) for event in events]
        moment = iso(self._now())
        with transaction(self._connection):
            upsert_events(self._connection, stored, now=moment)
            mark_titles_seen(self._connection, [title_key(item.title) for item in inputs], now=moment)
            if not failed:
                record_fetch(
                    self._connection, "NEWS", WHOLE, fetched_at=moment, run_id=self._run_id, event_count=len(stored)
                )
        self._report.fetched.append(f"뉴스 일정 — 새 기사 {len(inputs)}건에서 {len(stored)}건")

    def yearly(
        self,
        search: YearlySearch,
        find: FindYearly,
        months: tuple[date, ...],
        *,
        link_transport: httpx.BaseTransport | None,
    ) -> None:
        month_from, month_to = months[0], month_last(months[-1])
        known = [item.event for item in events_starting(self._connection, start_from=month_from, start_to=month_to)]
        last_year = [
            LastYearEvent(key_of(item.key), item.event)
            for item in events_starting(
                self._connection, start_from=add_months(month_from, -12), start_to=month_last(add_months(month_to, -12))
            )
            if item.source == search.source
        ]
        domains = self._settings.writer.official_domains
        try:
            pick = find(
                today=self._today,
                month_from=month_from,
                month_to=month_to,
                known=known,
                last_year=last_year,
                official_domains=domains,
            )
        except AgentStepError as exc:
            if not self._spent_on(search.step):
                self._report.warnings.append(
                    f"{search.label} AI 실패({exc.kind}) — 비용이 들지 않아 다음 실행에서 다시 찾습니다"
                    f"(다시 찾기 횟수에 세지 않음): {exc}"
                )
                return
            self._yearly_failed(search, months, f"{search.label} AI 실패({exc.kind}) —", detail=str(exc), stored=[])
            return
        with httpx.Client(
            follow_redirects=True,
            timeout=self._settings.gates.url_timeout_seconds,
            headers={"User-Agent": LINK_CHECK_AGENT},
            transport=link_transport,
        ) as link_client:
            checker = UrlChecker(link_client)
            checked: dict[str, UrlStatus] = {}

            def alive(url: str) -> bool:
                check = checker.check(url)
                checked[url] = check.status
                return not check.is_dead

            found, problems = accept_annual(
                pick,
                cite_label=search.label,
                month_from=month_from,
                month_to=month_to,
                official_domains=domains,
                url_alive=alive,
            )
        self._report.problems += problems
        offline = bool(checked) and all(status is UrlStatus.UNREACHABLE for status in checked.values())
        stored = [StoredEvent(search.source, key, event) for key, event in found]
        if offline:
            cause = f"{search.label}: 출처 {len(checked)}곳에 모두 접속하지 못해(네트워크)"
            self._yearly_failed(search, months, cause, detail=None, stored=stored)
            return
        moment = iso(self._now())
        with transaction(self._connection):
            upsert_events(self._connection, stored, now=moment)
            record_fetch(
                self._connection,
                search.source,
                month_label(self._today),
                fetched_at=moment,
                run_id=self._run_id,
                event_count=len(stored),
            )
        self._report.fetched.append(f"{search.label} {_months(months)} {len(stored)}건")

    def _spent_on(self, step: str) -> bool:
        if self._run_id is None:
            raise RuntimeError(f"내부 불변조건 위반: 실행 번호 없이 {step} 실패에 든 비용을 세려 함 (run_id=None)")
        timeout = self._settings.agent.timeout_seconds
        return any(
            call.step == step and ((call.cost_usd or 0.0) > 0 or (call.elapsed_seconds or 0.0) >= timeout)
            for call in run_agent_calls(self._connection, self._run_id)
        )

    def _yearly_failed(
        self,
        search: YearlySearch,
        months: tuple[date, ...],
        cause: str,
        *,
        detail: str | None,
        stored: list[StoredEvent],
    ) -> None:
        period = month_label(self._today)
        moment = iso(self._now())
        with transaction(self._connection):
            upsert_events(self._connection, stored, now=moment)
            second = has_retry(self._connection, search.source, period)
            if second:
                record_fetch(
                    self._connection,
                    search.source,
                    period,
                    fetched_at=moment,
                    run_id=self._run_id,
                    event_count=len(stored),
                )
            else:
                record_retry(self._connection, search.source, period, failed_at=moment, run_id=self._run_id)
        outcome = (
            f"이 달 두 번째 실패라 {_months(months)} {search.label_topic} 다시 찾지 않습니다"
            if second
            else "다음 실행에서 한 번 더 찾습니다"
        )
        self._report.warnings.append(f"{cause} {outcome}" + ("" if detail is None else f": {detail}"))


def _months(months: tuple[date, ...]) -> str:
    return " · ".join(month_label(month) for month in months)


def _yearly_months(periods: Mapping[str, str], *, today: date) -> tuple[date, ...]:
    return () if month_label(today) in periods else tuple(add_months(today, n) for n in AHEAD_MONTHS)


def _stale(periods: Mapping[str, str], *, today: date, every_days: int) -> bool:
    fetched = periods.get(WHOLE)
    return fetched is None or _day(fetched) <= today - timedelta(days=every_days)


def _day(moment: str) -> date:
    return datetime.fromisoformat(moment).date()


def _day_key(event: SeasonEvent) -> str:
    return f"{event.start:%Y%m%d}-{compact(event.name)}"
