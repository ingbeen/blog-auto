import sqlite3


def start_comment(
    connection: sqlite3.Connection,
    *,
    run_id: int,
    target_line: str,
    blog_id: str,
    log_no: str | None,
    started_at: str,
    source: str,
) -> int:
    cursor = connection.execute(
        "INSERT INTO comments (RUN_ID, TARGET_LINE, BLOG_ID, LOG_NO, STARTED_AT, SOURCE) VALUES (?, ?, ?, ?, ?, ?)",
        (run_id, target_line, blog_id, log_no, started_at, source),
    )
    if cursor.lastrowid is None:
        raise RuntimeError(f"내부 불변조건 위반: comments INSERT 뒤 lastrowid 가 없음 (blog_id={blog_id})")
    return cursor.lastrowid


def set_post(connection: sqlite3.Connection, comment_id: int, *, log_no: str, title: str | None) -> None:
    connection.execute("UPDATE comments SET LOG_NO = ?, TITLE = ? WHERE ID = ?", (log_no, title, comment_id))


def mark_clicked(connection: sqlite3.Connection, comment_id: int, *, clicked_at: str, comment: str) -> None:
    connection.execute(
        "UPDATE comments SET CLICKED_AT = ?, COMMENT = ? WHERE ID = ?", (clicked_at, comment, comment_id)
    )


def finish_comment(
    connection: sqlite3.Connection,
    comment_id: int,
    *,
    finished_at: str,
    result: str,
    reason: str | None,
    liked: bool | None,
    comment: str | None = None,
) -> None:
    connection.execute(
        "UPDATE comments SET FINISHED_AT = ?, RESULT = ?, REASON = ?, LIKED = ?, COMMENT = COALESCE(?, COMMENT)"
        " WHERE ID = ?",
        (finished_at, result, reason, None if liked is None else int(liked), comment, comment_id),
    )


def count_clicks_since(connection: sqlite3.Connection, since: str) -> int:
    row = connection.execute("SELECT COUNT(*) FROM comments WHERE CLICKED_AT >= ?", (since,)).fetchone()
    return int(row[0])


def clicked_before(connection: sqlite3.Connection, blog_id: str, log_no: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM comments WHERE BLOG_ID = ? AND LOG_NO = ? AND CLICKED_AT IS NOT NULL LIMIT 1",
        (blog_id, log_no),
    ).fetchone()
    return row is not None


def met_before(connection: sqlite3.Connection, blog_id: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM comments WHERE BLOG_ID = ?"
        " AND (CLICKED_AT IS NOT NULL OR (SOURCE = 'THEME' AND RESULT IN ('SKIPPED', 'FAILED'))) LIMIT 1",
        (blog_id,),
    ).fetchone()
    return row is not None


def recent_comments(connection: sqlite3.Connection, limit: int) -> list[str]:
    if limit <= 0:
        return []
    rows = connection.execute(
        "SELECT COMMENT FROM comments WHERE CLICKED_AT IS NOT NULL AND COMMENT IS NOT NULL"
        " ORDER BY CLICKED_AT DESC, ID DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [str(row[0]) for row in rows]
