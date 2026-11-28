import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

VERDICT_KEEP = "KEEP"
VERDICT_REJECT = "REJECT"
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
    criteria_hash: str


def record_reviews(connection: sqlite3.Connection, run_id: int | None, records: Iterable[KeywordReviewRecord]) -> int:
    rows = [
        (r.keyword, r.topic, r.verdict, r.reason, r.note, run_id, r.session_id, r.reviewed_at, r.criteria_hash)
        for r in records
    ]
    connection.executemany(
        "INSERT INTO keyword_reviews"
        " (KEYWORD, TOPIC, VERDICT, REASON, NOTE, RUN_ID, SESSION_ID, REVIEWED_AT, CRITERIA_HASH)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    return len(rows)


def latest_reviews(
    connection: sqlite3.Connection, keywords: Sequence[str], since: str, criteria_hash: str
) -> dict[str, KeywordReviewRecord]:
    found: dict[str, KeywordReviewRecord] = {}
    for start in range(0, len(keywords), _IN_CHUNK):
        chunk = list(keywords[start : start + _IN_CHUNK])
        marks = ", ".join("?" for _ in chunk)
        rows = connection.execute(
            "SELECT KEYWORD, TOPIC, VERDICT, REASON, NOTE, SESSION_ID, REVIEWED_AT, CRITERIA_HASH FROM keyword_reviews"
            f" WHERE REVIEWED_AT >= ? AND CRITERIA_HASH = ? AND KEYWORD IN ({marks}) ORDER BY REVIEWED_AT, ID",
            (since, criteria_hash, *chunk),
        ).fetchall()
        for row in rows:
            found[row["KEYWORD"]] = KeywordReviewRecord(
                keyword=row["KEYWORD"],
                topic=row["TOPIC"],
                verdict=row["VERDICT"],
                reason=row["REASON"],
                note=row["NOTE"],
                session_id=row["SESSION_ID"],
                reviewed_at=row["REVIEWED_AT"],
                criteria_hash=row["CRITERIA_HASH"],
            )
    return found
