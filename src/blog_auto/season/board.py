import sqlite3
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from blog_auto.config import SeasonConfig
from blog_auto.db.posts import recent_posts
from blog_auto.db.season import (
    SeasonMeasure,
    SeasonSource,
    StoredEvent,
    events_starting,
    fetched_periods,
    season_measures,
    written_signatures,
)
from blog_auto.season.events import SeasonEvent
from blog_auto.season.months import add_months, from_month_label, month_first, month_last
from blog_auto.season.special_days import SATURDAY, fold_long_holidays
from blog_auto.season.table import SeasonRow, horizon_last_day, publish_row
from blog_auto.season.volume import is_weak
from blog_auto.text import compact

LineState = Literal["written", "underway", "passed", "weak", "urgent", "window", "waiting"]
STATE_LABELS: Mapping[LineState, str] = {
    "written": "작성됨",
    "underway": "연휴 중",
    "passed": "늦어도 지남",
    "weak": "약함",
    "urgent": "급함",
    "window": "발행 권장 기간",
    "waiting": "기다림",
}
ORIGIN_LABELS: Mapping[SeasonSource, str] = {
    "SPECIAL_DAY": "특일",
    "FESTIVAL": "관광정보",
    "NEWS": "뉴스",
    "ANNUAL": "연례 행사",
    "MONEY": "재테크 · 정책 일정",
    "MANUAL": "손 표",
}
ORIGIN_PRIORITY: tuple[SeasonSource, ...] = ("MANUAL", "MONEY", "ANNUAL", "SPECIAL_DAY", "FESTIVAL", "NEWS")
LATE_LAST_SAVE_DAYS = 2
NAME_KEY_MIN = 2
LOAD_PAST_MONTHS = 1
LOAD_EXTRA_DAYS = 31


@dataclass(frozen=True)
class SeasonLine:
    row: SeasonRow
    origin: SeasonSource
    keyword: str | None
    deadline: date
    state: LineState
    signature: str
    measure: SeasonMeasure | None


@dataclass(frozen=True)
class SeasonBoard:
    today: date
    lines: tuple[SeasonLine, ...]
    problems: tuple[str, ...]


def event_signature(event: SeasonEvent) -> str:
    return f"{event.kind}|{compact(event.name)}|{event.start.isoformat()}"


def load_board(connection: sqlite3.Connection, config: SeasonConfig, *, today: date, recent_since: str) -> SeasonBoard:
    stored = events_starting(
        connection,
        start_from=add_months(today, -LOAD_PAST_MONTHS),
        start_to=horizon_last_day(today, config.horizon_days) + timedelta(days=LOAD_EXTRA_DAYS),
    )
    special_months = [from_month_label(label) for label in fetched_periods(connection, "SPECIAL_DAY")]
    return build_board(
        stored,
        today=today,
        config=config,
        special_months=special_months,
        written=written_signatures(connection),
        recent_keywords=[post.keyword for post in recent_posts(connection, since=recent_since)],
        measures=season_measures(connection),
    )


def build_board(
    stored: Sequence[StoredEvent],
    *,
    today: date,
    config: SeasonConfig,
    special_months: Collection[date],
    written: Collection[str],
    recent_keywords: Sequence[str],
    measures: Mapping[str, SeasonMeasure],
) -> SeasonBoard:
    special = [item for item in stored if item.source == "SPECIAL_DAY"]
    events = [item for item in stored if item.source != "SPECIAL_DAY"]
    special_events = [item.event for item in special]
    days_off = {(item.event.start, item.event.name) for item in special if item.day_off}
    problems: list[str] = []
    known = _known_range(special_months, today)
    if known is not None:
        special_events, problems = fold_long_holidays(
            special_events,
            days_off,
            today=today,
            known_from=known[0],
            known_to=known[1],
            min_days=config.long_holiday_days_min,
        )
    events += [
        StoredEvent("SPECIAL_DAY", event_signature(event), event, day_off=(event.start, event.name) in days_off)
        for event in special_events
    ]
    recent_keys = [compact(keyword) for keyword in recent_keywords]
    underway = _days_off_under_way({day for day, _ in days_off}, today=today)
    lines = [
        _line(
            item,
            today=today,
            config=config,
            written=written,
            recent_keys=recent_keys,
            underway=underway,
            measures=measures,
        )
        for item in _deduplicated(events, today=today, last_day=horizon_last_day(today, config.horizon_days))
    ]
    lines.sort(key=lambda line: (line.deadline, line.row.event.start, line.row.event.name))
    return SeasonBoard(today=today, lines=tuple(lines), problems=tuple(problems))


def deadline_of(row: SeasonRow, *, today: date) -> date:
    last_save = row.publish_to - timedelta(days=1)
    if last_save >= today:
        return last_save
    return row.event.start - timedelta(days=LATE_LAST_SAVE_DAYS)


def _line(
    item: StoredEvent,
    *,
    today: date,
    config: SeasonConfig,
    written: Collection[str],
    recent_keys: Sequence[str],
    underway: Collection[date],
    measures: Mapping[str, SeasonMeasure],
) -> SeasonLine:
    event = item.event
    signature = event_signature(event)
    measure = measures.get(signature)
    window_from, window_to = _window(item, measure, config)
    row = publish_row(event, today=today, window_from=window_from, window_to=window_to)
    deadline = deadline_of(row, today=today)
    if signature in written or _mentioned(event.name, item.keyword, recent_keys):
        state: LineState = "written"
    elif item.day_off and event.start in underway:
        state = "underway"
    elif deadline < today:
        state = "passed"
    elif measure is not None and measure.terms is not None and is_weak(measure.score, volume_min=config.volume_min):
        state = "weak"
    elif (deadline - today).days <= config.urgent_days:
        state = "urgent"
    elif row.publish_from <= today:
        state = "window"
    else:
        state = "waiting"
    return SeasonLine(row, item.source, item.keyword, deadline, state, signature, measure)


def _window(item: StoredEvent, measure: SeasonMeasure | None, config: SeasonConfig) -> tuple[date, date]:
    start = item.event.start
    if item.publish_from is not None and item.publish_to is not None:
        return item.publish_from, item.publish_to
    if measure is not None and measure.terms is not None and measure.rise_lead_days is not None:
        end = start - timedelta(days=max(measure.rise_lead_days, 0) + config.publish_before_rise_days)
        return end - timedelta(days=config.publish_lead_days_max - config.publish_lead_days_min), end
    return start - timedelta(days=config.publish_lead_days_max), start - timedelta(days=config.publish_lead_days_min)


def _days_off_under_way(days_off: Collection[date], *, today: date) -> set[date]:
    def is_off(day: date) -> bool:
        return day.weekday() >= SATURDAY or day in days_off

    under_way: set[date] = set()
    if not is_off(today - timedelta(days=1)):
        return under_way
    day = today
    while is_off(day):
        under_way.add(day)
        day += timedelta(days=1)
    return under_way


def _mentioned(name: str, keyword: str | None, recent_keys: Sequence[str]) -> bool:
    targets = [key for key in (compact(name), compact(keyword or "")) if len(key) >= NAME_KEY_MIN]
    return any(target in recent for target in targets for recent in recent_keys)


def _deduplicated(events: Sequence[StoredEvent], *, today: date, last_day: date) -> list[StoredEvent]:
    best: dict[tuple[str, date], StoredEvent] = {}
    for item in events:
        if not today <= item.event.start <= last_day:
            continue
        slot = (compact(item.event.name), item.event.start)
        kept = best.get(slot)
        if kept is None or ORIGIN_PRIORITY.index(item.source) < ORIGIN_PRIORITY.index(kept.source):
            best[slot] = item
    return list(best.values())


def _known_range(months: Collection[date], today: date) -> tuple[date, date] | None:
    firsts = {month_first(month) for month in months}
    current = month_first(today)
    if current not in firsts:
        return None
    first = current
    while add_months(first, -1) in firsts:
        first = add_months(first, -1)
    last = current
    while add_months(last, 1) in firsts:
        last = add_months(last, 1)
    return first, month_last(last)
