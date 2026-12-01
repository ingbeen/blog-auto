import sqlite3
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal, get_args

from blog_auto.db.keywords import STATUS_SKIPPED, STATUS_USED
from blog_auto.season.events import SeasonEvent, SeasonKind

SeasonSource = Literal["SPECIAL_DAY", "FESTIVAL", "NEWS", "ANNUAL", "MANUAL"]
SOURCES: tuple[SeasonSource, ...] = get_args(SeasonSource)
KEYS_PER_QUERY = 500


@dataclass(frozen=True)
class StoredEvent:
    source: SeasonSource
    key: str
    event: SeasonEvent
    day_off: bool | None = None
    keyword: str | None = None
    publish_from: date | None = None
    publish_to: date | None = None


def upsert_events(connection: sqlite3.Connection, events: Sequence[StoredEvent], *, now: str) -> None:
    for stored in events:
        event = stored.event
        connection.execute(
            "INSERT INTO season_events (SOURCE, EVENT_KEY, KIND, NAME, START_ON, END_ON, DETAIL, CITE, DAY_OFF,"
            " KEYWORD, PUBLISH_FROM, PUBLISH_TO, FIRST_SEEN_AT, UPDATED_AT)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (SOURCE, EVENT_KEY) DO UPDATE SET KIND = excluded.KIND, NAME = excluded.NAME,"
            " START_ON = excluded.START_ON, END_ON = excluded.END_ON, DETAIL = excluded.DETAIL, CITE = excluded.CITE,"
            " DAY_OFF = excluded.DAY_OFF, KEYWORD = excluded.KEYWORD, PUBLISH_FROM = excluded.PUBLISH_FROM,"
            " PUBLISH_TO = excluded.PUBLISH_TO, UPDATED_AT = excluded.UPDATED_AT",
            (
                stored.source,
                stored.key,
                event.kind,
                event.name,
                event.start.isoformat(),
                event.end.isoformat(),
                event.detail,
                event.source,
                None if stored.day_off is None else int(stored.day_off),
                stored.keyword,
                _iso(stored.publish_from),
                _iso(stored.publish_to),
                now,
                now,
            ),
        )


def replace_events(
    connection: sqlite3.Connection,
    source: SeasonSource,
    *,
    start_from: date,
    start_to: date,
    events: Sequence[StoredEvent],
    now: str,
) -> None:
    if start_to < start_from:
        raise ValueError(f"바꿀 기간의 끝({start_to})이 처음({start_from})보다 앞입니다")
    outside = [e.event.name for e in events if e.source != source or not start_from <= e.event.start <= start_to]
    if outside:
        raise ValueError(f"{source} {start_from} ~ {start_to} 밖의 일정은 바꿀 수 없습니다: {', '.join(outside)}")
    connection.execute(
        "DELETE FROM season_events WHERE SOURCE = ? AND START_ON BETWEEN ? AND ?",
        (source, start_from.isoformat(), start_to.isoformat()),
    )
    upsert_events(connection, events, now=now)


def events_starting(connection: sqlite3.Connection, *, start_from: date, start_to: date) -> list[StoredEvent]:
    rows = connection.execute(
        "SELECT * FROM season_events WHERE START_ON BETWEEN ? AND ? ORDER BY START_ON, SOURCE, EVENT_KEY",
        (start_from.isoformat(), start_to.isoformat()),
    ).fetchall()
    return [_stored(row) for row in rows]


def record_fetch(
    connection: sqlite3.Connection,
    source: SeasonSource,
    period: str,
    *,
    fetched_at: str,
    run_id: int | None,
    event_count: int,
) -> None:
    connection.execute(
        "INSERT INTO season_fetches (SOURCE, PERIOD, FETCHED_AT, RUN_ID, EVENT_COUNT) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (SOURCE, PERIOD) DO UPDATE SET FETCHED_AT = excluded.FETCHED_AT, RUN_ID = excluded.RUN_ID,"
        " EVENT_COUNT = excluded.EVENT_COUNT",
        (source, period, fetched_at, run_id, event_count),
    )


def record_retry(
    connection: sqlite3.Connection, source: SeasonSource, period: str, *, failed_at: str, run_id: int | None
) -> None:
    connection.execute(
        "INSERT INTO season_retries (SOURCE, PERIOD, FAILED_AT, RUN_ID) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (SOURCE, PERIOD) DO UPDATE SET FAILED_AT = excluded.FAILED_AT, RUN_ID = excluded.RUN_ID",
        (source, period, failed_at, run_id),
    )


def has_retry(connection: sqlite3.Connection, source: SeasonSource, period: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM season_retries WHERE SOURCE = ? AND PERIOD = ?", (source, period)
    ).fetchone()
    return row is not None


def fetched_periods(connection: sqlite3.Connection, source: SeasonSource) -> dict[str, str]:
    rows = connection.execute("SELECT PERIOD, FETCHED_AT FROM season_fetches WHERE SOURCE = ?", (source,)).fetchall()
    return {str(row["PERIOD"]): str(row["FETCHED_AT"]) for row in rows}


def seen_titles(connection: sqlite3.Connection, keys: Collection[str]) -> set[str]:
    ordered = sorted(set(keys))
    seen: set[str] = set()
    for start in range(0, len(ordered), KEYS_PER_QUERY):
        chunk = ordered[start : start + KEYS_PER_QUERY]
        marks = ", ".join("?" for _ in chunk)
        rows = connection.execute(
            f"SELECT TITLE_KEY FROM season_news_seen WHERE TITLE_KEY IN ({marks})", chunk
        ).fetchall()
        seen |= {str(row["TITLE_KEY"]) for row in rows}
    return seen


def mark_titles_seen(connection: sqlite3.Connection, keys: Collection[str], *, now: str) -> None:
    connection.executemany(
        "INSERT INTO season_news_seen (TITLE_KEY, SEEN_AT) VALUES (?, ?) ON CONFLICT (TITLE_KEY) DO NOTHING",
        [(key, now) for key in sorted(set(keys))],
    )


def link_keyword(connection: sqlite3.Connection, keyword_id: int, signature: str) -> None:
    cursor = connection.execute("UPDATE keywords SET SEASON_EVENT = ? WHERE ID = ?", (signature, keyword_id))
    if cursor.rowcount != 1:
        raise RuntimeError(f"내부 불변조건 위반: 시즌 일정을 이을 키워드가 없음 (keyword_id={keyword_id})")


def written_signatures(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute(
        "SELECT SEASON_EVENT FROM keywords WHERE SEASON_EVENT IS NOT NULL AND STATUS IN (?, ?)",
        (STATUS_USED, STATUS_SKIPPED),
    ).fetchall()
    return {str(row["SEASON_EVENT"]) for row in rows}


def _stored(row: sqlite3.Row) -> StoredEvent:
    source = _source(str(row["SOURCE"]))
    event = SeasonEvent(
        kind=_kind(str(row["KIND"])),
        name=str(row["NAME"]),
        start=date.fromisoformat(str(row["START_ON"])),
        end=date.fromisoformat(str(row["END_ON"])),
        detail=str(row["DETAIL"]),
        source=str(row["CITE"]),
    )
    return StoredEvent(
        source=source,
        key=str(row["EVENT_KEY"]),
        event=event,
        day_off=None if row["DAY_OFF"] is None else bool(row["DAY_OFF"]),
        keyword=None if row["KEYWORD"] is None else str(row["KEYWORD"]),
        publish_from=_day(row["PUBLISH_FROM"]),
        publish_to=_day(row["PUBLISH_TO"]),
    )


def _source(value: str) -> SeasonSource:
    for source in SOURCES:
        if source == value:
            return source
    raise RuntimeError(f"내부 불변조건 위반: season_events 의 모르는 출처 ({value!r})")


def _kind(value: str) -> SeasonKind:
    for kind in get_args(SeasonKind):
        if kind == value:
            return kind
    raise RuntimeError(f"내부 불변조건 위반: season_events 의 모르는 종류 ({value!r})")


def _day(value: object) -> date | None:
    return None if value is None else date.fromisoformat(str(value))


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()
