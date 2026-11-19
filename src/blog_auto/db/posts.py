"""글 한 편(`posts`) — 상태 기록과 최근 내 글 조회 (DESIGN §6.1)."""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

STATUS_STARTED = "STARTED"
STATUS_RESEARCHED = "RESEARCHED"
STATUS_DRAFTED = "DRAFTED"
STATUS_GATE_FAILED = "GATE_FAILED"
STATUS_SKIPPED = "SKIPPED"
STATUS_SAVED = "SAVED"
STATUS_SAVE_FAILED = "SAVE_FAILED"
# 사람이 읽을 글이 된 상태 — 선정 · 유사도 · 구성 변주가 「최근 내 글」로 본다. 저장만 실패한 글도 패키지는 있다
# (PUBLISHED 는 11 이 씀)
WRITTEN_STATUSES = (STATUS_DRAFTED, STATUS_SAVED, STATUS_SAVE_FAILED, "PUBLISHED")


def insert_post(
    connection: sqlite3.Connection,
    *,
    run_id: int,
    keyword_id: int,
    fmt: str,
    search_intent: str,
    post_dir: str,
    created_at: str,
) -> int:
    cursor = connection.execute(
        "INSERT INTO posts (RUN_ID, KEYWORD_ID, FORMAT, SEARCH_INTENT, STATUS, POST_DIR, CREATED_AT)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, keyword_id, fmt.upper(), search_intent, STATUS_STARTED, post_dir, created_at),
    )
    if cursor.lastrowid is None:
        raise RuntimeError(f"내부 불변조건 위반: posts INSERT 뒤 lastrowid 가 없음 (post_dir={post_dir})")
    return cursor.lastrowid


def update_post(
    connection: sqlite3.Connection, post_id: int, *, status: str, reason: str | None = None, title: str | None = None
) -> None:
    # 제목은 정해진 뒤에만 넘김 — None 이면 그대로 둠
    connection.execute(
        "UPDATE posts SET STATUS = ?, STATUS_REASON = ?, TITLE = COALESCE(?, TITLE) WHERE ID = ?",
        (status, reason, title, post_id),
    )


def mark_post_saved(connection: sqlite3.Connection, post_id: int, *, saved_at: str) -> None:
    connection.execute(
        "UPDATE posts SET STATUS = ?, STATUS_REASON = NULL, SAVED_AT = ? WHERE ID = ?",
        (STATUS_SAVED, saved_at, post_id),
    )


def mark_post_save_failed(connection: sqlite3.Connection, post_id: int, *, reason: str) -> None:
    # 이미 임시저장된 글을 다시 저장하다 실패해도 SAVED 는 그대로 — 목록에 있는 글을 실패로 덮지 않게 (실패는 saves 에)
    connection.execute(
        "UPDATE posts SET STATUS = ?, STATUS_REASON = ? WHERE ID = ? AND STATUS != ?",
        (STATUS_SAVE_FAILED, reason, post_id, STATUS_SAVED),
    )


@dataclass(frozen=True)
class PostRow:
    post_id: int
    status: str


def find_post_by_dir(connection: sqlite3.Connection, post_dir: str) -> PostRow | None:
    """글 폴더(`runs/` 기준)로 찾는다."""
    row = connection.execute("SELECT ID, STATUS FROM posts WHERE POST_DIR = ?", (post_dir,)).fetchone()
    return None if row is None else PostRow(post_id=row["ID"], status=row["STATUS"])


@dataclass(frozen=True)
class RecentPost:
    post_id: int
    keyword: str
    format: str  # policy · economy · finance
    search_intent: str
    title: str | None
    post_dir: str  # runs/ 기준
    created_at: str


def recent_posts(
    connection: sqlite3.Connection, *, since: str, statuses: Sequence[str] = WRITTEN_STATUSES
) -> list[RecentPost]:
    """`since`(ISO 시각) 이후 만든 글 — 새 글부터."""
    marks = ", ".join("?" for _ in statuses)
    rows = connection.execute(
        "SELECT p.ID, k.KEYWORD, p.FORMAT, p.SEARCH_INTENT, p.TITLE, p.POST_DIR, p.CREATED_AT"
        " FROM posts p JOIN keywords k ON k.ID = p.KEYWORD_ID"
        f" WHERE p.CREATED_AT >= ? AND p.STATUS IN ({marks}) ORDER BY p.CREATED_AT DESC, p.ID DESC",
        (since, *statuses),
    ).fetchall()
    return [
        RecentPost(
            post_id=row["ID"],
            keyword=row["KEYWORD"],
            format=str(row["FORMAT"]).lower(),
            search_intent=row["SEARCH_INTENT"],
            title=row["TITLE"],
            post_dir=row["POST_DIR"],
            created_at=row["CREATED_AT"],
        )
        for row in rows
    ]
