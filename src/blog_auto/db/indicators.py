"""차트용 지표 시계열 (ECOS) — 같은 기간은 덮어쓴다 (D04)."""

import sqlite3
from collections.abc import Iterable


def upsert_points(
    connection: sqlite3.Connection, series_id: str, points: Iterable[tuple[str, float, str | None]], updated_at: str
) -> int:
    """(기간, 값, 단위) 를 넣고 넣은 개수를 돌려준다. 기간은 ECOS 의 TIME 그대로 (202610 · 20261118)."""
    rows = [(series_id, period, value, unit, updated_at) for period, value, unit in points]
    connection.executemany(
        "INSERT INTO indicators (SERIES_ID, PERIOD, VALUE, UNIT, UPDATED_AT) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (SERIES_ID, PERIOD) DO UPDATE SET VALUE = excluded.VALUE, UNIT = excluded.UNIT,"
        " UPDATED_AT = excluded.UPDATED_AT",
        rows,
    )
    return len(rows)
