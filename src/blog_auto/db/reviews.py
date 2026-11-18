"""AI 검토 판정 이력(`keyword_reviews`) — 유효 기간 안의 마지막 판정은 다시 묻지 않고 쓴다 (D95)."""

import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

VERDICT_KEEP = "KEEP"
VERDICT_REJECT = "REJECT"
# SQLite 한 문장의 바인딩 변수 수를 넉넉히 밑돌게
_IN_CHUNK = 500


@dataclass(frozen=True)
class KeywordReviewRecord:
    keyword: str
    topic: str
    verdict: str
    reason: str | None
    note: str | None
    session_id: str | None
    reviewed_at: str


def record_reviews(connection: sqlite3.Connection, run_id: int | None, records: Iterable[KeywordReviewRecord]) -> int:
    rows = [(r.keyword, r.topic, r.verdict, r.reason, r.note, run_id, r.session_id, r.reviewed_at) for r in records]
    connection.executemany(
        "INSERT INTO keyword_reviews (KEYWORD, TOPIC, VERDICT, REASON, NOTE, RUN_ID, SESSION_ID, REVIEWED_AT)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    return len(rows)


def latest_reviews(
    connection: sqlite3.Connection, keywords: Sequence[str], since: str
) -> dict[str, KeywordReviewRecord]:
    """`since` 이후 판정 중 키워드마다 가장 최근 것."""
    found: dict[str, KeywordReviewRecord] = {}
    for start in range(0, len(keywords), _IN_CHUNK):
        chunk = list(keywords[start : start + _IN_CHUNK])
        marks = ", ".join("?" for _ in chunk)
        rows = connection.execute(
            "SELECT KEYWORD, TOPIC, VERDICT, REASON, NOTE, SESSION_ID, REVIEWED_AT FROM keyword_reviews"
            f" WHERE REVIEWED_AT >= ? AND KEYWORD IN ({marks}) ORDER BY REVIEWED_AT, ID",
            (since, *chunk),
        ).fetchall()
        # 오래된 것부터 덮어써 마지막 판정이 남음
        for row in rows:
            found[row["KEYWORD"]] = KeywordReviewRecord(
                keyword=row["KEYWORD"],
                topic=row["TOPIC"],
                verdict=row["VERDICT"],
                reason=row["REASON"],
                note=row["NOTE"],
                session_id=row["SESSION_ID"],
                reviewed_at=row["REVIEWED_AT"],
            )
    return found
