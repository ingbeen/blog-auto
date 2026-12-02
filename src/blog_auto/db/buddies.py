import sqlite3


def start_request(
    connection: sqlite3.Connection, *, run_id: int, comment_id: int, blog_id: str, message: str, started_at: str
) -> int:
    cursor = connection.execute(
        "INSERT INTO buddy_requests (RUN_ID, COMMENT_ID, BLOG_ID, MESSAGE, STARTED_AT) VALUES (?, ?, ?, ?, ?)",
        (run_id, comment_id, blog_id, message, started_at),
    )
    if cursor.lastrowid is None:
        raise RuntimeError(f"내부 불변조건 위반: buddy_requests INSERT 뒤 lastrowid 가 없음 (blog_id={blog_id})")
    return cursor.lastrowid


def mark_clicked(connection: sqlite3.Connection, request_id: int, *, clicked_at: str) -> None:
    connection.execute("UPDATE buddy_requests SET CLICKED_AT = ? WHERE ID = ?", (clicked_at, request_id))


def finish_request(
    connection: sqlite3.Connection, request_id: int, *, finished_at: str, result: str, reason: str | None
) -> None:
    connection.execute(
        "UPDATE buddy_requests SET FINISHED_AT = ?, RESULT = ?, REASON = ? WHERE ID = ?",
        (finished_at, result, reason, request_id),
    )


def count_clicks_since(connection: sqlite3.Connection, since: str) -> int:
    row = connection.execute("SELECT COUNT(*) FROM buddy_requests WHERE CLICKED_AT >= ?", (since,)).fetchone()
    return int(row[0])
