"""차트용 지표 시계열 (ECOS) — 같은 기간은 덮어쓴다 (D04)."""

import sqlite3
from collections.abc import Iterable


def series_points(connection: sqlite3.Connection, series_id: str) -> list[tuple[str, float, str | None]]:
    """(기간, 값, 단위) — 기간 순. 기간은 ECOS 의 TIME 그대로라 같은 시리즈 안에서는 글자 순이 시간 순이다."""
    rows = connection.execute(
        "SELECT PERIOD, VALUE, UNIT FROM indicators WHERE SERIES_ID = ? ORDER BY PERIOD", (series_id,)
    ).fetchall()
    return [(str(row["PERIOD"]), float(row["VALUE"]), row["UNIT"]) for row in rows]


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
