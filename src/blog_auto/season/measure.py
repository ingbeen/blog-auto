import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import httpx
from pydantic import SecretStr

from blog_auto.agent.calls import AgentStepError
from blog_auto.clock import iso, now_kst
from blog_auto.collector.apihub import ApiHubAuth
from blog_auto.collector.calllog import DbCallLog
from blog_auto.collector.command import call_limits
from blog_auto.collector.datalab import MAX_GROUPS_PER_REQUEST, DatalabClient
from blog_auto.collector.http import ApiCaller, CollectorError
from blog_auto.collector.searchad import MAX_HINTS_PER_REQUEST, SearchAdClient
from blog_auto.config import SeasonConfig, Settings
from blog_auto.db.connection import transaction
from blog_auto.db.season import events_starting, fetched_periods, save_measure, save_terms
from blog_auto.runlog import RunLog
from blog_auto.season.ai import TermAgent, TermAgentFactory
from blog_auto.season.board import LineState, SeasonLine, load_board
from blog_auto.season.months import last_year_months, month_label
from blog_auto.season.refresh import STOP_KINDS, SeasonReport, claude_season_agent_factory
from blog_auto.season.terms import SuggestedTerms, TermInput, accept_terms
from blog_auto.season.volume import (
    CURRENT_ONLY_KINDS,
    MEASURABLE_MIN,
    best_term,
    last_year_estimate,
    last_year_start,
    last_year_term,
    rise_lead_days,
    score_of,
    search_terms,
    series_start,
    year_back,
)
from blog_auto.text import compact

NOT_MEASURED: frozenset[LineState] = frozenset({"written", "passed", "underway"})
SEARCHAD_KEY_NAMES = "NAVER_AD_CUSTOMER_ID · NAVER_AD_API_KEY · NAVER_AD_SECRET_KEY"
Series = Mapping[str, Mapping[date, float]]


@dataclass(frozen=True)
class _Anchor:
    last_year_start: date
    rise_known: bool


@dataclass(frozen=True)
class _Plan:
    line: SeasonLine
    terms: tuple[str, ...]
    last_year_terms: tuple[str, ...]
    fresh: SuggestedTerms | None
    anchor: _Anchor


def measure_due(lines: Sequence[SeasonLine], *, today: date, every_days: int) -> list[SeasonLine]:
    return [
        line for line in lines if line.state not in NOT_MEASURED and _stale(line, today=today, every_days=every_days)
    ]


def measure_in_run(
    settings: Settings,
    connection: sqlite3.Connection,
    run_id: int | None,
    run_log: RunLog,
    report: SeasonReport,
    *,
    transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    sleep: Callable[[float], None] = time.sleep,
    agent_factory: TermAgentFactory | None = None,
) -> None:
    moment = now()
    today = moment.date()
    recent_since = iso(moment - timedelta(days=settings.writer.select_recent_days))
    board = load_board(connection, settings.season, today=today, recent_since=recent_since)
    due = measure_due(board.lines, today=today, every_days=settings.season.measure_every_days)
    run_log.event("season", "measure_due", count=len(due))
    if not due:
        return
    keys = _searchad_keys(settings)
    if keys is None:
        report.warnings.append(f".env 에 {SEARCHAD_KEY_NAMES} 가 없어 시즌 검색량을 재지 않았습니다 → docs/SETUP.md §8")
        return
    factory = agent_factory or claude_season_agent_factory(settings)
    fresh = _fresh_terms(due, lambda: factory(connection, run_id, run_log), report, today=today)
    anchors, unanchored = _anchors(connection, due)
    if unanchored:
        report.problems.append(
            f"작년 특일을 받지 못해 공휴일 일정 {unanchored}건은 작년 같은 날짜로 어림하고"
            " 검색이 오르기 시작한 날은 재지 않았습니다(작년 특일을 받은 뒤 다시 잴 때 잽니다)"
        )
    plans = [
        _plan(line, fresh.get(line.signature), settings.season.measure_strip_words, anchors[line.signature])
        for line in due
    ]
    with httpx.Client(timeout=settings.collector.request_timeout_seconds, transport=transport) as client:
        caller = ApiCaller(
            client,
            DbCallLog(connection, run_id, run_log),
            call_limits(settings.collector.limits),
            now=now,
            known_secrets=settings.secret_values(),
            sleep=sleep,
        )
        searchad = SearchAdClient(
            caller,
            customer_id=keys[0],
            api_key=keys[1],
            secret_key=keys[2],
            interval_seconds=settings.collector.limits.searchad_interval_seconds,
            retry_wait_seconds=settings.collector.limits.searchad_retry_wait_seconds,
            sleep=sleep,
        )
        volumes = _volumes(searchad, plans, report)
        if volumes is None:
            return
        series, last_day = _series(settings, caller, plans, volumes, report, yesterday=today - timedelta(days=1))
    complete = [plan for plan in plans if _complete(plan, volumes, series)]
    if len(complete) < len(plans):
        report.problems.append(
            f"재다 만 시즌 일정 {len(plans) - len(complete)}건은 저장하지 않고 다음 갱신에 다시 잽니다"
        )
    stamp = iso(now())
    with transaction(connection):
        unmeasurable = [
            plan
            for plan in complete
            if not _store(connection, plan, volumes, series, last_day, season=settings.season, now=stamp)
        ]
    report.problems += [
        f"잴 검색어가 없어 저장하지 않은 시즌 일정(다음 갱신에 검색어를 다시 묻습니다): {plan.line.row.event.name}"
        for plan in unmeasurable
    ]
    report.fetched.append(f"시즌 검색량 {len(complete) - len(unmeasurable)}건")


def _stale(line: SeasonLine, *, today: date, every_days: int) -> bool:
    measure = line.measure
    if measure is None or measure.terms is None or measure.measured_at is None:
        return True
    return datetime.fromisoformat(measure.measured_at).date() <= today - timedelta(days=every_days)


def _searchad_keys(settings: Settings) -> tuple[SecretStr, SecretStr, SecretStr] | None:
    customer_id, api_key, secret_key = (
        settings.naver_ad_customer_id,
        settings.naver_ad_api_key,
        settings.naver_ad_secret_key,
    )
    if customer_id is None or api_key is None or secret_key is None:
        return None
    return customer_id, api_key, secret_key


def _fresh_terms(
    due: Sequence[SeasonLine],
    make_agent: Callable[[], TermAgent],
    report: SeasonReport,
    *,
    today: date,
) -> dict[str, SuggestedTerms]:
    asking = [line for line in due if line.measure is None or line.measure.terms is None]
    if not asking:
        return {}
    inputs = [
        TermInput(f"e{number}", line.row.event.name, line.row.event.kind, line.row.event.start, line.row.event.detail)
        for number, line in enumerate(asking, start=1)
    ]
    try:
        pick = make_agent().suggest_terms(inputs, today=today)
    except AgentStepError as exc:
        report.warnings.append(
            f"시즌 검색어 AI 실패 — 이름으로만 재고 약함으로 가르지 않았습니다(다음 갱신에 다시 묻습니다): {exc}"
        )
        return {}
    accepted, problems = accept_terms(pick, inputs)
    report.problems += problems
    signatures = {item.id: line.signature for item, line in zip(inputs, asking, strict=True)}
    return {signatures[item_id]: answer for item_id, answer in accepted.items()}


def _anchors(connection: sqlite3.Connection, lines: Sequence[SeasonLine]) -> tuple[dict[str, _Anchor], int]:
    holidays = [line.row.event for line in lines if line.row.event.kind == "holiday"]
    special: list[tuple[date, str]] = []
    if holidays:
        stored = events_starting(
            connection,
            start_from=min(last_year_months(min(event.start for event in holidays))),
            start_to=max(event.end for event in holidays),
        )
        special = [(item.event.start, item.event.name) for item in stored if item.source == "SPECIAL_DAY"]
    fetched = fetched_periods(connection, "SPECIAL_DAY")
    anchors: dict[str, _Anchor] = {}
    missing = 0
    for line in lines:
        event = line.row.event
        if event.kind == "holiday" and not all(month_label(m) in fetched for m in last_year_months(event.start)):
            missing += 1
            anchors[line.signature] = _Anchor(year_back(event.start), rise_known=False)
            continue
        found = last_year_start(event, special)
        if found is None:
            anchors[line.signature] = _Anchor(year_back(event.start), rise_known=False)
        else:
            anchors[line.signature] = _Anchor(found, rise_known=True)
    return anchors, missing


def _plan(line: SeasonLine, fresh: SuggestedTerms | None, strip_words: Sequence[str], anchor: _Anchor) -> _Plan:
    event = line.row.event
    stored = line.measure
    answer = fresh
    if stored is not None and stored.terms is not None:
        answer = SuggestedTerms(stored.terms, bool(stored.common_name))
    terms = search_terms(
        event.name,
        keyword=line.keyword,
        suggested=() if answer is None else answer.terms,
        common_name=answer is not None and answer.common_name,
        strip_words=strip_words,
    )
    shifted = () if event.kind in CURRENT_ONLY_KINDS else tuple(dict.fromkeys(last_year_term(t) for t in terms))
    return _Plan(line, tuple(terms), shifted, fresh, anchor)


def _volumes(client: SearchAdClient, plans: Sequence[_Plan], report: SeasonReport) -> dict[str, int] | None:
    hints = list(dict.fromkeys(term for plan in plans for term in (*plan.terms, *plan.last_year_terms)))
    volumes: dict[str, int] = {}
    try:
        for start in range(0, len(hints), MAX_HINTS_PER_REQUEST):
            volumes.update(_batch_volumes(client, hints[start : start + MAX_HINTS_PER_REQUEST], report))
    except CollectorError as exc:
        report.warnings.append(f"시즌 검색량을 재지 못했습니다 — {exc} → 재지 않은 일정은 선정이 판단합니다")
        return None
    return volumes


def _batch_volumes(client: SearchAdClient, batch: Sequence[str], report: SeasonReport) -> dict[str, int]:
    try:
        rows = client.keyword_stats(batch)
    except CollectorError as exc:
        if exc.kind in STOP_KINDS:
            raise
        if len(batch) == 1:
            report.problems.append(f"검색광고가 거절한 검색어 뺌: {batch[0]} — {exc}")
            return {}
        found: dict[str, int] = {}
        for hint in batch:
            found.update(_batch_volumes(client, [hint], report))
        return found
    own = {compact(row.keyword): row.volume for row in rows}
    missing = [hint for hint in batch if hint not in own]
    if missing:
        report.problems.append(f"검색광고가 행을 주지 않은 검색어: {', '.join(missing)}")
    return {hint: own[hint] for hint in batch if hint in own}


def _series(
    settings: Settings,
    caller: ApiCaller,
    plans: Sequence[_Plan],
    volumes: Mapping[str, int],
    report: SeasonReport,
    *,
    yesterday: date,
) -> tuple[dict[str, dict[date, float]], date]:
    wanted: dict[str, int] = {}
    for plan in plans:
        chosen = best_term(plan.last_year_terms, volumes)
        if chosen is not None and chosen[1] >= MEASURABLE_MIN:
            wanted[chosen[0]] = chosen[1]
    if not wanted:
        return {}, yesterday
    client_id, client_secret = settings.naver_client_id, settings.naver_client_secret
    if client_id is None or client_secret is None:
        report.warnings.append(
            ".env 에 NAVER_CLIENT_ID · NAVER_CLIENT_SECRET 이 없어 시즌 일정의 작년 검색수를 재지 않았습니다"
            " → docs/SETUP.md §7"
        )
        return {}, yesterday
    datalab = DatalabClient(caller, ApiHubAuth(client_id, client_secret))
    start = series_start(
        (plan.anchor.last_year_start for plan in plans if plan.last_year_terms),
        lookback_days=settings.season.rise_lookback_days,
    )
    ordered = sorted(wanted, key=lambda term: -wanted[term])
    series: dict[str, dict[date, float]] = {}
    for first in range(0, len(ordered), MAX_GROUPS_PER_REQUEST):
        batch = ordered[first : first + MAX_GROUPS_PER_REQUEST]
        try:
            series.update(datalab.daily_ratios(batch, start, yesterday))
        except CollectorError as exc:
            report.warnings.append(f"시즌 일정의 작년 검색수를 재지 못했습니다 — {exc}")
            if exc.kind in STOP_KINDS:
                break
    last_day = max((day for values in series.values() for day in values), default=yesterday)
    return series, last_day


def _complete(plan: _Plan, volumes: Mapping[str, int], series: Series) -> bool:
    if any(term not in volumes for term in (*plan.terms, *plan.last_year_terms)):
        return False
    last = best_term(plan.last_year_terms, volumes)
    return last is None or last[1] < MEASURABLE_MIN or last[0] in series


def _store(
    connection: sqlite3.Connection,
    plan: _Plan,
    volumes: Mapping[str, int],
    series: Series,
    last_day: date,
    *,
    season: SeasonConfig,
    now: str,
) -> bool:
    current = best_term(plan.terms, volumes)
    if current is None:
        return False
    event = plan.line.row.event
    last = best_term(plan.last_year_terms, volumes)
    estimate = None
    rise = None
    if last is not None and last[0] in series:
        anchor = plan.anchor.last_year_start
        estimate = last_year_estimate(last[1], series[last[0]], last_year_start=anchor, last_day=last_day)
        if plan.anchor.rise_known:
            rise = rise_lead_days(
                series[last[0]],
                last_year_start=anchor,
                lookback_days=season.rise_lookback_days,
                peak_ratio=season.rise_peak_ratio,
            )
    if plan.fresh is not None:
        save_terms(connection, plan.line.signature, plan.fresh.terms, common_name=plan.fresh.common_name, now=now)
    save_measure(
        connection,
        plan.line.signature,
        term=current[0],
        volume=current[1],
        last_year_term=None if estimate is None or last is None else last[0],
        last_year_volume=estimate,
        score=score_of(event.kind, current[1], estimate),
        rise_lead_days=rise,
        raw={"terms": {term: volumes[term] for term in (*plan.terms, *plan.last_year_terms) if term in volumes}},
        now=now,
    )
    return True
