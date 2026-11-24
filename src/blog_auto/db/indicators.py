import sqlite3
from collections.abc import Iterable


def series_points(connection: sqlite3.Connection, series_id: str) -> list[tuple[str, float, str | None]]:
    rows = connection.execute(
        "SELECT PERIOD, VALUE, UNIT FROM indicators WHERE SERIES_ID = ? ORDER BY PERIOD", (series_id,)
    ).fetchall()
    return [(str(row["PERIOD"]), float(row["VALUE"]), row["UNIT"]) for row in rows]


def upsert_points(
    connection: sqlite3.Connection, series_id: str, points: Iterable[tuple[str, float, str | None]], updated_at: str
) -> int:
    rows = [(series_id, period, value, unit, updated_at) for period, value, unit in points]
    connection.executemany(
        "INSERT INTO indicators (SERIES_ID, PERIOD, VALUE, UNIT, UPDATED_AT) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (SERIES_ID, PERIOD) DO UPDATE SET VALUE = excluded.VALUE, UNIT = excluded.UNIT,"
        " UPDATED_AT = excluded.UPDATED_AT",
        rows,
    )
    return len(rows)
