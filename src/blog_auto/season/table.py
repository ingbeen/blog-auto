from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from blog_auto.season.events import SeasonEvent


@dataclass(frozen=True)
class SeasonRow:
    event: SeasonEvent
    publish_from: date
    publish_to: date
    late: bool


def horizon_last_day(today: date, horizon_days: int) -> date:
    if horizon_days < 1:
        raise ValueError(f"볼 일수는 1 이상이어야 합니다 (받은 {horizon_days})")
    return today + timedelta(days=horizon_days - 1)


def publish_row(event: SeasonEvent, *, today: date, window_from: date, window_to: date) -> SeasonRow:
    if window_to < window_from:
        raise ValueError(f"발행 권장 기간의 끝({window_to})이 처음({window_from})보다 앞입니다 — {event.name}")
    if window_to < today:
        return SeasonRow(event, today, max(today, event.start - timedelta(days=1)), True)
    return SeasonRow(event, max(today, window_from), window_to, False)


def build_table(
    events: Iterable[SeasonEvent], *, today: date, horizon_days: int, lead_min: int, lead_max: int
) -> list[SeasonRow]:
    if lead_min > lead_max:
        raise ValueError(f"발행 리드 일수의 최소({lead_min})가 최대({lead_max})보다 큽니다")
    last_day = horizon_last_day(today, horizon_days)
    rows = [
        publish_row(
            event,
            today=today,
            window_from=event.start - timedelta(days=lead_max),
            window_to=event.start - timedelta(days=lead_min),
        )
        for event in events
        if today <= event.start <= last_day
    ]
    return sorted(rows, key=lambda row: (row.publish_from, row.event.start, row.event.name))
