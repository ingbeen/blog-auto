import sqlite3
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest

from blog_auto.clock import KST
from blog_auto.db.connection import connect, schema_version
from blog_auto.db.keywords import ensure_keyword
from blog_auto.db.posts import (
    STATUS_DRAFTED,
    STATUS_SAVE_FAILED,
    STATUS_SAVED,
    find_post_by_dir,
    insert_post,
    mark_post_save_failed,
    mark_post_saved,
    recent_posts,
    update_post,
)
from blog_auto.db.runs import start_run
from blog_auto.db.saves import attempt_covers, count_clicks_since, finish_save, mark_clicked, start_save
from blog_auto.db.schema import MIGRATIONS, SCHEMA_VERSION, apply_migration

NOW = "2026-11-19T10:00:00+09:00"


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _run(connection: sqlite3.Connection, key: str = "20261119-1000-aaaa") -> int:
    return start_run(connection, run_key=key, command="SAVE", trigger_type="MANUAL", started_at=NOW)


def _post(connection: sqlite3.Connection, status: str = STATUS_DRAFTED, post_dir: str = "r1/post-01-k1") -> int:
    keyword_id = ensure_keyword(connection, keyword=f"키워드-{post_dir}", topic="POLICY", now=NOW)
    post_id = insert_post(
        connection,
        run_id=_run(connection, key=f"run-{post_dir}"),
        keyword_id=keyword_id,
        fmt="policy",
        search_intent="의도",
        post_dir=post_dir,
        created_at=NOW,
    )
    update_post(connection, post_id, status=status)
    return post_id


def test_v3_db_gains_saves_keeping_posts(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    old = sqlite3.connect(path, autocommit=True)
    old.execute("PRAGMA foreign_keys = OFF")
    for statements in MIGRATIONS[:3]:
        apply_migration(old, statements)
    old.execute("PRAGMA user_version = 3")
    old.execute(
        "INSERT INTO posts (RUN_ID, KEYWORD_ID, FORMAT, SEARCH_INTENT, STATUS, POST_DIR, CREATED_AT)"
        " VALUES (1, 1, 'POLICY', '의도', 'DRAFTED', 'r/post-01-k1', '2026-11-18')"
    )
    old.close()

    opened = connect(path)
    version = schema_version(opened)
    tables = {row[0] for row in opened.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    status = opened.execute("SELECT STATUS FROM posts WHERE POST_DIR = 'r/post-01-k1'").fetchone()[0]
    opened.close()

    assert version == SCHEMA_VERSION
    assert "saves" in tables
    assert status == "DRAFTED"


def test_clicks_are_counted_from_the_given_moment(connection: sqlite3.Connection) -> None:
    run_id = _run(connection)
    clicks = ["2026-11-18T23:59:59+09:00", "2026-11-19T00:00:00+09:00"]
    for clicked_at in clicks:
        save_id = start_save(connection, run_id=run_id, post_id=None, post_dir="p", title="t", started_at=NOW)
        mark_clicked(connection, save_id, clicked_at=clicked_at, draft_count_before=1)
    start_save(connection, run_id=run_id, post_id=None, post_dir="p", title="t", started_at=NOW)

    assert count_clicks_since(connection, "2026-11-19T00:00:00+09:00") == 1


def _attempt(connection: sqlite3.Connection, started: str, finished: str | None) -> int:
    save_id = start_save(
        connection,
        run_id=_run(connection, key=f"r-{started}"),
        post_id=None,
        post_dir="p",
        title="t",
        started_at=started,
    )
    if finished is not None:
        finish_save(
            connection,
            save_id,
            finished_at=finished,
            result="FAILED",
            failure_kind="other",
            detail=None,
            draft_count_after=None,
            shots_dir=None,
        )
    return save_id


@pytest.mark.parametrize(
    ("minute", "covered"),
    [
        ("10:00", True),
        ("10:01", True),
        ("10:03", True),
        ("10:04", False),
        ("09:59", False),
    ],
    ids=["start_minute", "during", "close_grace", "after_grace", "before_start"],
)
def test_attempt_covers_its_span_and_the_close_grace(
    connection: sqlite3.Connection, minute: str, covered: bool
) -> None:
    _attempt(connection, "2026-11-19T10:00:14+09:00", "2026-11-19T10:01:30+09:00")
    hour, mins = (int(part) for part in minute.split(":"))

    assert attempt_covers(connection, datetime(2026, 11, 19, hour, mins, tzinfo=KST), exclude=None) is covered


def test_unfinished_attempt_covers_half_an_hour_and_current_attempt_is_excluded(connection: sqlite3.Connection) -> None:
    _attempt(connection, "2026-11-19T09:00:00+09:00", None)
    current = _attempt(connection, "2026-11-19T10:30:05+09:00", None)

    assert attempt_covers(connection, datetime(2026, 11, 19, 9, 20, tzinfo=KST), exclude=current)
    assert not attempt_covers(connection, datetime(2026, 11, 19, 9, 40, tzinfo=KST), exclude=current)
    assert not attempt_covers(connection, datetime(2026, 11, 19, 10, 30, tzinfo=KST), exclude=current)
    assert attempt_covers(connection, datetime(2026, 11, 19, 10, 30, tzinfo=KST), exclude=None)


def test_finished_save_keeps_counts_and_result(connection: sqlite3.Connection) -> None:
    save_id = start_save(connection, run_id=_run(connection), post_id=None, post_dir="p", title="제목", started_at=NOW)
    mark_clicked(connection, save_id, clicked_at=NOW, draft_count_before=2)

    finish_save(
        connection,
        save_id,
        finished_at=NOW,
        result="SAVED",
        failure_kind=None,
        detail=None,
        draft_count_after=3,
        shots_dir="p/save/20261119-100000",
    )

    row = connection.execute(
        "SELECT RESULT, FAILURE_KIND, DRAFT_COUNT_BEFORE, DRAFT_COUNT_AFTER, SHOTS_DIR FROM saves WHERE ID = ?",
        (save_id,),
    ).fetchone()
    assert tuple(row) == ("SAVED", None, 2, 3, "p/save/20261119-100000")


def test_saved_post_is_not_overwritten_by_later_failure(connection: sqlite3.Connection) -> None:
    saved = _post(connection, STATUS_DRAFTED, "r1/post-01-k1")
    mark_post_saved(connection, saved, saved_at=NOW)
    drafted = _post(connection, STATUS_DRAFTED, "r1/post-02-k2")

    mark_post_save_failed(connection, saved, reason="대조 불일치")
    mark_post_save_failed(connection, drafted, reason="대조 불일치")

    rows = dict(connection.execute("SELECT ID, STATUS FROM posts").fetchall())
    reason = connection.execute("SELECT STATUS_REASON FROM posts WHERE ID = ?", (drafted,)).fetchone()[0]
    assert rows == {saved: STATUS_SAVED, drafted: STATUS_SAVE_FAILED}
    assert reason == "대조 불일치"


def test_save_failed_post_still_counts_as_written(connection: sqlite3.Connection) -> None:
    post_id = _post(connection, STATUS_SAVE_FAILED, "r1/post-01-k1")

    recent = recent_posts(connection, since="2026-11-01T00:00:00+09:00")

    assert [post.post_id for post in recent] == [post_id]
    found = find_post_by_dir(connection, "r1/post-01-k1")
    assert found is not None
    assert found.post_id == post_id
    assert find_post_by_dir(connection, "r1/post-09-k9") is None
