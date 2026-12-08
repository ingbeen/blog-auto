import json
import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any, Literal

STATUS_NEW = "NEW"
STATUS_EXCLUDED = "EXCLUDED"
STATUS_USED = "USED"
STATUS_SKIPPED = "SKIPPED"
STATUSES_KEPT_BY_COLLECT = frozenset({STATUS_USED, STATUS_SKIPPED})

TrendOrder = Literal["trend", "volume"]
_MONTHLY_VOLUME_DESC = "COALESCE(s.MONTHLY_PC, 0) + COALESCE(s.MONTHLY_MOBILE, 0) DESC"
_TREND_ORDER_BY: Mapping[TrendOrder, str] = {
    "trend": "COALESCE(s.RISING, 0) DESC, COALESCE(s.SEARCH_INCREASE, 0) DESC, s.ORIGIN <> 'NEWS', "
    f"{_MONTHLY_VOLUME_DESC}, k.KEYWORD",
    "volume": f"{_MONTHLY_VOLUME_DESC}, k.KEYWORD",
}


def save_keyword(
    connection: sqlite3.Connection,
    *,
    keyword: str,
    topic: str,
    exclusion_reason: str | None,
    now: str,
    reassign_topic: bool = False,
) -> int:
    connection.execute(
        "INSERT INTO keywords (KEYWORD, TOPIC, STATUS, FIRST_SEEN_AT, UPDATED_AT) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (KEYWORD) DO NOTHING",
        (keyword, topic, STATUS_NEW, now, now),
    )
    row = connection.execute("SELECT ID, STATUS FROM keywords WHERE KEYWORD = ?", (keyword,)).fetchone()
    keyword_id, status = int(row["ID"]), str(row["STATUS"])
    if status not in STATUSES_KEPT_BY_COLLECT:
        new_status = STATUS_EXCLUDED if exclusion_reason is not None else STATUS_NEW
        connection.execute(
            "UPDATE keywords SET STATUS = ?, STATUS_REASON = ?, UPDATED_AT = ? WHERE ID = ?",
            (new_status, exclusion_reason, now, keyword_id),
        )
        if reassign_topic:
            connection.execute("UPDATE keywords SET TOPIC = ? WHERE ID = ?", (topic, keyword_id))
    return keyword_id


def find_keyword_id(connection: sqlite3.Connection, keyword: str) -> int | None:
    row = connection.execute("SELECT ID FROM keywords WHERE KEYWORD = ?", (keyword,)).fetchone()
    return None if row is None else int(row["ID"])


def ensure_keyword(connection: sqlite3.Connection, *, keyword: str, topic: str, now: str) -> int:
    connection.execute(
        "INSERT INTO keywords (KEYWORD, TOPIC, STATUS, FIRST_SEEN_AT, UPDATED_AT) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (KEYWORD) DO NOTHING",
        (keyword, topic, STATUS_NEW, now, now),
    )
    keyword_id = find_keyword_id(connection, keyword)
    if keyword_id is None:
        raise RuntimeError(f"내부 불변조건 위반: keywords 에 넣은 키워드를 찾지 못함 ({keyword})")
    return keyword_id


def set_keyword_status(
    connection: sqlite3.Connection, keyword_id: int, *, status: str, reason: str | None, now: str
) -> None:
    connection.execute(
        "UPDATE keywords SET STATUS = ?, STATUS_REASON = ?, UPDATED_AT = ? WHERE ID = ?",
        (status, reason, now, keyword_id),
    )


@dataclass(frozen=True)
class Snapshot:
    keyword_id: int
    collected_on: str
    origin: str
    monthly_pc: int | None
    monthly_mobile: int | None
    comp_idx: str | None
    trend_multiple: float | None
    search_increase: float | None
    rising: bool
    raw: Mapping[str, Any]


def upsert_snapshot(connection: sqlite3.Connection, snapshot: Snapshot) -> None:
    connection.execute(
        "INSERT INTO keyword_snapshots (KEYWORD_ID, COLLECTED_ON, ORIGIN, MONTHLY_PC, MONTHLY_MOBILE, COMP_IDX,"
        " TREND_MULTIPLE, SEARCH_INCREASE, RISING, RAW_JSON) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (KEYWORD_ID, COLLECTED_ON) DO UPDATE SET ORIGIN = excluded.ORIGIN,"
        " MONTHLY_PC = excluded.MONTHLY_PC, MONTHLY_MOBILE = excluded.MONTHLY_MOBILE, COMP_IDX = excluded.COMP_IDX,"
        " DOC_COUNT = NULL, TREND_MULTIPLE = excluded.TREND_MULTIPLE, SCORE = NULL,"
        " SEARCH_INCREASE = excluded.SEARCH_INCREASE, RISING = excluded.RISING, RAW_JSON = excluded.RAW_JSON",
        (
            snapshot.keyword_id,
            snapshot.collected_on,
            snapshot.origin,
            snapshot.monthly_pc,
            snapshot.monthly_mobile,
            snapshot.comp_idx,
            snapshot.trend_multiple,
            snapshot.search_increase,
            int(snapshot.rising),
            json.dumps(snapshot.raw, ensure_ascii=False, default=str),
        ),
    )


def same_day_datalab(
    connection: sqlite3.Connection, collected_on: str, keywords: Collection[str]
) -> dict[str, list[tuple[str, float]]]:
    wanted = set(keywords)
    found: dict[str, list[tuple[str, float]]] = {}
    rows = connection.execute(
        "SELECT k.KEYWORD, s.RAW_JSON FROM keyword_snapshots s JOIN keywords k ON k.ID = s.KEYWORD_ID"
        " WHERE s.COLLECTED_ON = ?",
        (collected_on,),
    )
    for row in rows:
        if row["KEYWORD"] not in wanted:
            continue
        daily = json.loads(row["RAW_JSON"]).get("datalab_daily")
        if daily:
            found[row["KEYWORD"]] = [(str(day), float(value)) for day, value in daily]
    return found


def prune_day(connection: sqlite3.Connection, collected_on: str, keep_keyword_ids: Collection[int]) -> int:
    if not keep_keyword_ids:
        raise ValueError("남길 키워드가 없습니다 — 이번 실행이 아무것도 쓰지 않았으면 지우지 않습니다")
    ids = sorted(set(keep_keyword_ids))
    marks = ", ".join("?" for _ in ids)
    cursor = connection.execute(
        f"DELETE FROM keyword_snapshots WHERE COLLECTED_ON = ? AND KEYWORD_ID NOT IN ({marks})", (collected_on, *ids)
    )
    return cursor.rowcount


@dataclass(frozen=True)
class TrendRow:
    keyword_id: int
    keyword: str
    topic: str
    status: str
    status_reason: str | None
    collected_on: str
    origin: str
    monthly_pc: int | None
    monthly_mobile: int | None
    comp_idx: str | None
    trend_multiple: float | None
    search_increase: float | None
    rising: bool | None


def query_trends(
    connection: sqlite3.Connection,
    *,
    since: str,
    topic: str | None,
    status: str | None,
    limit: int | None,
    keyword: str | None = None,
    order: TrendOrder = "trend",
) -> list[TrendRow]:
    limit_clause = "" if limit is None else "LIMIT :limit"
    rows = connection.execute(
        f"""
        WITH latest AS (
            SELECT KEYWORD_ID, MAX(COLLECTED_ON) AS COLLECTED_ON
            FROM keyword_snapshots WHERE COLLECTED_ON >= :since GROUP BY KEYWORD_ID
        )
        SELECT k.ID, k.KEYWORD, k.TOPIC, k.STATUS, k.STATUS_REASON, s.COLLECTED_ON, s.ORIGIN, s.MONTHLY_PC,
               s.MONTHLY_MOBILE, s.COMP_IDX, s.TREND_MULTIPLE, s.SEARCH_INCREASE, s.RISING
        FROM latest
        JOIN keyword_snapshots s ON s.KEYWORD_ID = latest.KEYWORD_ID AND s.COLLECTED_ON = latest.COLLECTED_ON
        JOIN keywords k ON k.ID = s.KEYWORD_ID
        WHERE (:topic IS NULL OR k.TOPIC = :topic) AND (:status IS NULL OR k.STATUS = :status)
          AND (:keyword IS NULL OR k.KEYWORD = :keyword)
        ORDER BY {_TREND_ORDER_BY[order]}
        {limit_clause}
        """,
        {"since": since, "topic": topic, "status": status, "limit": limit, "keyword": keyword},
    ).fetchall()
    return [
        TrendRow(
            keyword_id=row["ID"],
            keyword=row["KEYWORD"],
            topic=row["TOPIC"],
            status=row["STATUS"],
            status_reason=row["STATUS_REASON"],
            collected_on=row["COLLECTED_ON"],
            origin=row["ORIGIN"],
            monthly_pc=row["MONTHLY_PC"],
            monthly_mobile=row["MONTHLY_MOBILE"],
            comp_idx=row["COMP_IDX"],
            trend_multiple=row["TREND_MULTIPLE"],
            search_increase=row["SEARCH_INCREASE"],
            rising=None if row["RISING"] is None else bool(row["RISING"]),
        )
        for row in rows
    ]
