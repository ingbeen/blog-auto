import sqlite3
from datetime import datetime, timedelta

RESULT_SAVED = "SAVED"
RESULT_FAILED = "FAILED"
RESULT_DECLINED = "DECLINED"


def start_save(
    connection: sqlite3.Connection, *, run_id: int, post_id: int | None, post_dir: str, title: str, started_at: str
) -> int:
    cursor = connection.execute(
        "INSERT INTO saves (RUN_ID, POST_ID, POST_DIR, TITLE, STARTED_AT) VALUES (?, ?, ?, ?, ?)",
        (run_id, post_id, post_dir, title, started_at),
    )
    if cursor.lastrowid is None:
        raise RuntimeError(f"내부 불변조건 위반: saves INSERT 뒤 lastrowid 가 없음 (post_dir={post_dir})")
    return cursor.lastrowid


def mark_clicked(connection: sqlite3.Connection, save_id: int, *, clicked_at: str, draft_count_before: int) -> None:
    connection.execute(
        "UPDATE saves SET CLICKED_AT = ?, DRAFT_COUNT_BEFORE = ? WHERE ID = ?",
        (clicked_at, draft_count_before, save_id),
    )


def finish_save(
    connection: sqlite3.Connection,
    save_id: int,
    *,
    finished_at: str,
    result: str,
    failure_kind: str | None,
    detail: str | None,
    draft_count_after: int | None,
    shots_dir: str | None,
) -> None:
    connection.execute(
        "UPDATE saves SET FINISHED_AT = ?, RESULT = ?, FAILURE_KIND = ?, DETAIL = ?, DRAFT_COUNT_AFTER = ?,"
        " SHOTS_DIR = ? WHERE ID = ?",
        (finished_at, result, failure_kind, detail, draft_count_after, shots_dir, save_id),
    )


CLOSE_GRACE = timedelta(minutes=2)
UNFINISHED_SPAN = timedelta(minutes=30)


def attempt_covers(connection: sqlite3.Connection, moment: datetime, *, exclude: int | None) -> bool:
    since = moment - UNFINISHED_SPAN - timedelta(days=1)
    rows = connection.execute(
        "SELECT ID, STARTED_AT, FINISHED_AT FROM saves WHERE STARTED_AT >= ? ORDER BY ID", (since.isoformat(),)
    ).fetchall()
    target = moment.replace(second=0, microsecond=0)
    for row in rows:
        if row["ID"] == exclude:
            continue
        started = datetime.fromisoformat(row["STARTED_AT"]).replace(second=0, microsecond=0)
        finished = row["FINISHED_AT"]
        end = datetime.fromisoformat(finished) + CLOSE_GRACE if finished else started + UNFINISHED_SPAN
        if started <= target <= end:
            return True
    return False


def count_clicks_since(connection: sqlite3.Connection, since: str) -> int:
    row = connection.execute("SELECT COUNT(*) FROM saves WHERE CLICKED_AT >= ?", (since,)).fetchone()
    return int(row[0])
