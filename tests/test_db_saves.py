"""임시저장 기록 — saves 테이블(v4) · 하루 상한 셈 · posts 의 SAVED · SAVE_FAILED (DESIGN §6.1, D103)."""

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
    """07 에서 만든 v3 DB 는 열 때 saves 가 덧붙고 posts 행은 그대로다.

    Given: v1 ~ v3 마이그레이션만 돈 DB 에 posts 한 행
    When: connect 하면
    Then: 현재 버전, saves 테이블, posts 행은 남음
    """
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
    """하루 상한은 「저장」을 누른 기록만 센다 — 시작만 한 시도는 세지 않고, 경계 시각은 포함 (D103).

    Given: 누른 시도 2건(어제 23:59 · 오늘 00:00), 누르기 전에 끝난 시도 1건
    When: 오늘 00:00 부터 세면
    Then: 1
    """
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
    """앞선 시도의 시작 분부터 끝 + 2분(크롬을 닫는 동안 보관될 수 있음)까지만 우리 것으로 본다 (D107).

    Given: 10:00:14 에 시작해 10:01:30 에 끝난 시도
    When: 그 분의 보관 시각을 물으면
    Then: 10:00 · 10:01 · 10:03 은 참, 10:04 · 09:59 는 거짓
    """
    _attempt(connection, "2026-11-19T10:00:14+09:00", "2026-11-19T10:01:30+09:00")
    hour, mins = (int(part) for part in minute.split(":"))

    assert attempt_covers(connection, datetime(2026, 11, 19, hour, mins, tzinfo=KST), exclude=None) is covered


def test_unfinished_attempt_covers_half_an_hour_and_current_attempt_is_excluded(connection: sqlite3.Connection) -> None:
    """끝을 못 적은 시도(강제 종료)는 시작부터 30분까지, 지금 시도는 빼고 본다 — 사람이 닫은 직후에 시작했을 수 있다.

    Given: 09:00 에 시작해 끝을 못 적은 시도, 10:30 에 시작한 지금 시도
    When: 09:20 · 09:40 · 10:30 을 물으면
    Then: 09:20 참, 09:40 거짓, 10:30 은 지금 시도를 빼면 거짓 · 빼지 않으면 참
    """
    _attempt(connection, "2026-11-19T09:00:00+09:00", None)
    current = _attempt(connection, "2026-11-19T10:30:05+09:00", None)

    assert attempt_covers(connection, datetime(2026, 11, 19, 9, 20, tzinfo=KST), exclude=current)
    assert not attempt_covers(connection, datetime(2026, 11, 19, 9, 40, tzinfo=KST), exclude=current)
    assert not attempt_covers(connection, datetime(2026, 11, 19, 10, 30, tzinfo=KST), exclude=current)
    assert attempt_covers(connection, datetime(2026, 11, 19, 10, 30, tzinfo=KST), exclude=None)


def test_finished_save_keeps_counts_and_result(connection: sqlite3.Connection) -> None:
    """끝난 시도에는 결과 · 실패 갈래 · 저장 전후 글 수 · 스크린샷 폴더가 남는다.

    Given: 누른 뒤 확인까지 한 시도
    When: 끝을 기록하면
    Then: 그 값들이 한 행에
    """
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
    """이미 임시저장된 글을 다시 저장하다 실패해도 SAVED 그대로 — DRAFTED 는 SAVE_FAILED 가 된다.

    Given: SAVED 글 하나, DRAFTED 글 하나
    When: 둘 다 저장 실패를 기록하면
    Then: SAVED 는 그대로, DRAFTED 는 SAVE_FAILED + 사유
    """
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
    """저장만 실패한 글도 「최근 내 글」 — 선정 · 유사도가 그 글을 본다.

    Given: SAVE_FAILED 글 하나
    When: 최근 글을 찾으면
    Then: 그 글이 나옴, 글 폴더로도 찾힘
    """
    post_id = _post(connection, STATUS_SAVE_FAILED, "r1/post-01-k1")

    recent = recent_posts(connection, since="2026-11-01T00:00:00+09:00")

    assert [post.post_id for post in recent] == [post_id]
    found = find_post_by_dir(connection, "r1/post-01-k1")
    assert found is not None
    assert found.post_id == post_id
    assert find_post_by_dir(connection, "r1/post-09-k9") is None
