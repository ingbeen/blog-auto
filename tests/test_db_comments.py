import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from blog_auto.db import comments as comment_db
from blog_auto.db.connection import connect
from blog_auto.db.runs import start_run

STARTED = "2026-11-26T00:50:00+09:00"
MIDNIGHT = "2026-11-26T00:00:00+09:00"


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _comment(
    connection: sqlite3.Connection,
    *,
    blog_id: str = "a_blog",
    log_no: str | None = "1",
    clicked_at: str | None = None,
    comment: str | None = "댓글",
    source: str = "THEME",
    result: str | None = None,
) -> int:
    run_id = start_run(
        connection,
        run_key=f"run-{blog_id}-{log_no}-{clicked_at}",
        command="COMMENT",
        trigger_type="MANUAL",
        started_at=STARTED,
    )
    comment_id = comment_db.start_comment(
        connection,
        run_id=run_id,
        target_line=f"https://blog.naver.com/{blog_id}/{log_no}",
        blog_id=blog_id,
        log_no=log_no,
        started_at=STARTED,
        source=source,
    )
    if clicked_at is not None:
        comment_db.mark_clicked(connection, comment_id, clicked_at=clicked_at, comment=comment or "")
    if result is not None:
        comment_db.finish_comment(connection, comment_id, finished_at=STARTED, result=result, reason=None, liked=None)
    return comment_id


def test_clicks_are_counted_from_the_given_moment_inclusive(connection: sqlite3.Connection) -> None:
    _comment(connection, blog_id="yesterday", clicked_at="2026-11-25T23:59:59+09:00")
    _comment(connection, blog_id="at_midnight", clicked_at=MIDNIGHT)
    _comment(connection, blog_id="later", clicked_at="2026-11-26T01:10:00+09:00")
    _comment(connection, blog_id="not_clicked")

    assert comment_db.count_clicks_since(connection, MIDNIGHT) == 2


def test_only_a_clicked_comment_marks_the_post_as_already_commented(connection: sqlite3.Connection) -> None:
    _comment(connection, blog_id="skipped", log_no="7")
    _comment(connection, blog_id="clicked", log_no="8", clicked_at=MIDNIGHT)

    assert not comment_db.clicked_before(connection, "skipped", "7")
    assert comment_db.clicked_before(connection, "clicked", "8")
    assert not comment_db.clicked_before(connection, "clicked", "9")


@pytest.mark.parametrize(
    ("source", "clicked_at", "result", "met"),
    [
        ("REPLY", MIDNIGHT, "COMMENTED", True),
        ("THEME", MIDNIGHT, "STOPPED", True),
        ("THEME", None, "SKIPPED", True),
        ("THEME", None, "FAILED", True),
        ("THEME", None, "DECLINED", False),
        ("THEME", None, "STOPPED", False),
        ("THEME", None, None, False),
        ("REPLY", None, "SKIPPED", False),
        ("REPLY", None, "FAILED", False),
    ],
)
def test_a_blog_counts_as_met_once_clicked_or_once_the_theme_search_skipped_or_failed_it(
    connection: sqlite3.Connection, source: str, clicked_at: str | None, result: str | None, met: bool
) -> None:
    _comment(connection, blog_id="target", clicked_at=clicked_at, source=source, result=result)

    assert comment_db.met_before(connection, "target") is met


def test_recent_comments_are_the_clicked_ones_newest_first_up_to_the_limit(connection: sqlite3.Connection) -> None:
    _comment(connection, blog_id="first", clicked_at="2026-11-26T00:51:00+09:00", comment="첫째")
    _comment(connection, blog_id="skipped")
    _comment(connection, blog_id="second", clicked_at="2026-11-26T00:55:00+09:00", comment="둘째")
    _comment(connection, blog_id="third", clicked_at="2026-11-26T00:59:00+09:00", comment="셋째")

    assert comment_db.recent_comments(connection, 2) == ["셋째", "둘째"]
    assert comment_db.recent_comments(connection, 0) == []


def test_finishing_records_the_result_and_like_and_keeps_the_clicked_time(connection: sqlite3.Connection) -> None:
    comment_id = _comment(connection, clicked_at=MIDNIGHT, comment="댓글")
    comment_db.set_post(connection, comment_id, log_no="1", title="제목")

    comment_db.finish_comment(connection, comment_id, finished_at=STARTED, result="COMMENTED", reason=None, liked=True)
    row = connection.execute(
        "SELECT TITLE, COMMENT, CLICKED_AT, RESULT, LIKED FROM comments WHERE ID = ?", (comment_id,)
    ).fetchone()

    assert tuple(row) == ("제목", "댓글", MIDNIGHT, "COMMENTED", 1)
