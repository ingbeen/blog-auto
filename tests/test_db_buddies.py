import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from blog_auto.db import buddies as buddy_db
from blog_auto.db import comments as comment_db
from blog_auto.db.connection import connect
from blog_auto.db.runs import start_run

STARTED = "2026-12-02T09:00:00+09:00"
MIDNIGHT = "2026-12-02T00:00:00+09:00"


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _request(connection: sqlite3.Connection, blog_id: str, clicked_at: str | None) -> int:
    run_id = start_run(
        connection, run_key=f"run-{blog_id}", command="COMMENT", trigger_type="MANUAL", started_at=STARTED
    )
    comment_id = comment_db.start_comment(
        connection,
        run_id=run_id,
        target_line=f"https://blog.naver.com/{blog_id}/1",
        blog_id=blog_id,
        log_no="1",
        started_at=STARTED,
        source="THEME",
    )
    request_id = buddy_db.start_request(
        connection, run_id=run_id, comment_id=comment_id, blog_id=blog_id, message="잘 봤어요", started_at=STARTED
    )
    if clicked_at is not None:
        buddy_db.mark_clicked(connection, request_id, clicked_at=clicked_at)
    return request_id


def test_requests_are_counted_from_the_given_moment_inclusive_and_only_once_clicked(
    connection: sqlite3.Connection,
) -> None:
    _request(connection, "yesterday", "2026-12-01T23:59:59+09:00")
    _request(connection, "at_midnight", MIDNIGHT)
    _request(connection, "later", "2026-12-02T08:10:00+09:00")
    _request(connection, "not_clicked", None)

    assert buddy_db.count_clicks_since(connection, MIDNIGHT) == 2


def test_finishing_records_the_result_and_reason_and_keeps_the_clicked_time(connection: sqlite3.Connection) -> None:
    request_id = _request(connection, "a_blog", MIDNIGHT)

    buddy_db.finish_request(connection, request_id, finished_at=STARTED, result="PENDING", reason="이미 신청 중")
    row = connection.execute(
        "SELECT MESSAGE, CLICKED_AT, RESULT, REASON FROM buddy_requests WHERE ID = ?", (request_id,)
    ).fetchone()

    assert tuple(row) == ("잘 봤어요", MIDNIGHT, "PENDING", "이미 신청 중")
