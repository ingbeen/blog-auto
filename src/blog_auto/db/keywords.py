"""후보 키워드와 날짜별 스냅샷 (DESIGN §6.1, D77)."""

import json
import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

STATUS_NEW = "NEW"
STATUS_EXCLUDED = "EXCLUDED"
STATUS_USED = "USED"
STATUS_SKIPPED = "SKIPPED"
# 선정 · 사람이 정한 상태 — 수집이 덮어쓰지 않는다
STATUSES_KEPT_BY_COLLECT = frozenset({STATUS_USED, STATUS_SKIPPED})


def save_keyword(
    connection: sqlite3.Connection,
    *,
    keyword: str,
    topic: str,
    exclusion_reason: str | None,
    now: str,
    reassign_topic: bool = False,
) -> int:
    """키워드를 넣거나 찾고, 제외 여부를 지금 규칙으로 다시 매긴다.

    주제는 처음 본 값을 유지한다 — `reassign_topic` 이면(AI 검토가 정한 주제) 그 값으로 바꾼다.
    """
    connection.execute(
        "INSERT INTO keywords (KEYWORD, TOPIC, STATUS, FIRST_SEEN_AT, UPDATED_AT) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (KEYWORD) DO NOTHING",
        (keyword, topic, STATUS_NEW, now, now),
    )
    row = connection.execute("SELECT ID, STATUS FROM keywords WHERE KEYWORD = ?", (keyword,)).fetchone()
    keyword_id, status = int(row["ID"]), str(row["STATUS"])
    if status not in STATUSES_KEPT_BY_COLLECT:
        # 제외 키워드를 고친 뒤 다시 수집하면 EXCLUDED → NEW 로 돌아오게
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
    """사람이 지정한 키워드(`blog write --keyword`)를 없으면 넣는다 — 있으면 상태 · 주제를 건드리지 않는다."""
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
    monthly_pc: int | None  # None = 검색광고가 '< 10' 으로 줌 (D77)
    monthly_mobile: int | None
    comp_idx: str | None
    doc_count: int | None
    trend_multiple: float | None
    score: float | None
    raw: Mapping[str, Any]


def upsert_snapshot(connection: sqlite3.Connection, snapshot: Snapshot) -> None:
    # 같은 날 다시 수집하면 그 날 행을 덮어씀 (D77)
    connection.execute(
        "INSERT INTO keyword_snapshots (KEYWORD_ID, COLLECTED_ON, ORIGIN, MONTHLY_PC, MONTHLY_MOBILE, COMP_IDX,"
        " DOC_COUNT, TREND_MULTIPLE, SCORE, RAW_JSON) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (KEYWORD_ID, COLLECTED_ON) DO UPDATE SET ORIGIN = excluded.ORIGIN,"
        " MONTHLY_PC = excluded.MONTHLY_PC, MONTHLY_MOBILE = excluded.MONTHLY_MOBILE, COMP_IDX = excluded.COMP_IDX,"
        " DOC_COUNT = excluded.DOC_COUNT, TREND_MULTIPLE = excluded.TREND_MULTIPLE, SCORE = excluded.SCORE,"
        " RAW_JSON = excluded.RAW_JSON",
        (
            snapshot.keyword_id,
            snapshot.collected_on,
            snapshot.origin,
            snapshot.monthly_pc,
            snapshot.monthly_mobile,
            snapshot.comp_idx,
            snapshot.doc_count,
            snapshot.trend_multiple,
            snapshot.score,
            json.dumps(snapshot.raw, ensure_ascii=False, default=str),
        ),
    )


def prune_day(connection: sqlite3.Connection, collected_on: str, keep_keyword_ids: Collection[int]) -> int:
    """그 날 스냅샷 중 `keep_keyword_ids` 밖의 행을 지우고 지운 수를 돌려준다.

    같은 날 다시 수집하면 그 날 결과를 통째로 바꾼다 (D77) — 규칙을 바꾼 뒤 다시 수집했을 때
    이번에 다시 모이지 않은 옛 행이 새 규칙을 거치지 않은 채 남지 않게. 지운 행의 원문은 실행 폴더에 있다.
    """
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
    doc_count: int | None
    trend_multiple: float | None
    score: float | None


def query_trends(
    connection: sqlite3.Connection,
    *,
    since: str,
    topic: str | None,
    status: str | None,
    limit: int,
    keyword: str | None = None,
) -> list[TrendRow]:
    """`since`(YYYY-MM-DD) 이후 키워드마다 가장 최근 스냅샷을 점수 높은 순으로. 점수가 없는 행은 뒤로."""
    rows = connection.execute(
        """
        WITH latest AS (
            SELECT KEYWORD_ID, MAX(COLLECTED_ON) AS COLLECTED_ON
            FROM keyword_snapshots WHERE COLLECTED_ON >= :since GROUP BY KEYWORD_ID
        )
        SELECT k.ID, k.KEYWORD, k.TOPIC, k.STATUS, k.STATUS_REASON, s.COLLECTED_ON, s.ORIGIN, s.MONTHLY_PC,
               s.MONTHLY_MOBILE, s.COMP_IDX, s.DOC_COUNT, s.TREND_MULTIPLE, s.SCORE
        FROM latest
        JOIN keyword_snapshots s ON s.KEYWORD_ID = latest.KEYWORD_ID AND s.COLLECTED_ON = latest.COLLECTED_ON
        JOIN keywords k ON k.ID = s.KEYWORD_ID
        WHERE (:topic IS NULL OR k.TOPIC = :topic) AND (:status IS NULL OR k.STATUS = :status)
          AND (:keyword IS NULL OR k.KEYWORD = :keyword)
        ORDER BY s.SCORE IS NULL, s.SCORE DESC, k.KEYWORD
        LIMIT :limit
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
            doc_count=row["DOC_COUNT"],
            trend_multiple=row["TREND_MULTIPLE"],
            score=row["SCORE"],
        )
        for row in rows
    ]
