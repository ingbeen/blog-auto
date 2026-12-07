import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from blog_auto.db.connection import DatabaseError, connect, schema_version, transaction
from blog_auto.db.keywords import Snapshot, query_trends, save_keyword, upsert_snapshot
from blog_auto.db.reviews import KeywordReviewRecord, latest_reviews, record_reviews
from blog_auto.db.runs import ApiCallRecord, count_api_calls, record_api_call
from blog_auto.db.schema import MIGRATIONS, SCHEMA_VERSION, apply_migration

NOW = "2026-11-18T10:00:00+09:00"


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _snapshot(
    keyword_id: int,
    collected_on: str,
    increase: float | None,
    rising: bool = False,
    volume: int = 100,
    origin: str = "SEED",
) -> Snapshot:
    return Snapshot(
        keyword_id=keyword_id,
        collected_on=collected_on,
        origin=origin,
        monthly_pc=volume,
        monthly_mobile=None,
        comp_idx="높음",
        trend_multiple=None,
        search_increase=increase,
        rising=rising,
        raw={"searchad": {"relKeyword": "x"}},
    )


def _old_format_snapshot(connection: sqlite3.Connection, keyword_id: int, collected_on: str, score: float) -> None:
    connection.execute(
        "INSERT INTO keyword_snapshots (KEYWORD_ID, COLLECTED_ON, ORIGIN, DOC_COUNT, SCORE, RAW_JSON)"
        " VALUES (?, ?, 'SEED', 10, ?, '{}')",
        (keyword_id, collected_on, score),
    )


def test_fresh_db_is_migrated_with_wal(tmp_path: Path) -> None:
    opened = connect(tmp_path / "sub" / "blog.db")

    tables = {row[0] for row in opened.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    mode = opened.execute("PRAGMA journal_mode").fetchone()[0]
    version = schema_version(opened)
    opened.close()

    assert version == SCHEMA_VERSION
    assert {
        "runs",
        "keywords",
        "keyword_snapshots",
        "api_calls",
        "indicators",
        "agent_calls",
        "keyword_reviews",
        "posts",
    } <= tables
    assert mode == "wal"


def test_v2_db_gains_posts_and_rate_limit_columns_keeping_rows(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    old = sqlite3.connect(path, autocommit=True)
    for statements in MIGRATIONS[:2]:
        apply_migration(old, statements)
    old.execute("PRAGMA user_version = 2")
    old.execute(
        "INSERT INTO agent_calls (STEP, SESSION_ID, CREATED_AT) VALUES ('KEYWORD_REVIEW', 's-06', '2026-11-18')"
    )
    old.close()

    opened = connect(path)
    version = schema_version(opened)
    tables = {row[0] for row in opened.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    row = opened.execute(
        "SELECT STEP, FIVE_HOUR_UTILIZATION, SEVEN_DAY_UTILIZATION FROM agent_calls WHERE SESSION_ID = 's-06'"
    ).fetchone()
    opened.close()

    assert version == SCHEMA_VERSION
    assert "posts" in tables
    assert tuple(row) == ("KEYWORD_REVIEW", None, None)


def test_v4_db_drops_publish_columns_keeping_posts(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    old = sqlite3.connect(path, autocommit=True)
    old.execute("PRAGMA foreign_keys = OFF")
    for statements in MIGRATIONS[:4]:
        apply_migration(old, statements)
    old.execute("PRAGMA user_version = 4")
    old.execute(
        "INSERT INTO posts (RUN_ID, KEYWORD_ID, FORMAT, SEARCH_INTENT, TITLE, STATUS, POST_DIR, SAVED_AT, CREATED_AT)"
        " VALUES (1, 1, 'POLICY', '의도', '제목', 'SAVED', 'r/post-01-k1', '2026-11-23T13:20:06+09:00', '2026-11-23')"
    )
    old.close()

    opened = connect(path)
    version = schema_version(opened)
    columns = {row[1] for row in opened.execute("PRAGMA table_info(posts)")}
    row = opened.execute("SELECT TITLE, STATUS, SAVED_AT FROM posts WHERE POST_DIR = 'r/post-01-k1'").fetchone()
    indexes = {row[1] for row in opened.execute("PRAGMA index_list(posts)")}
    opened.close()

    assert version == SCHEMA_VERSION
    assert not {"PUBLISHED_URL", "PUBLISHED_AT"} & columns
    assert tuple(row) == ("제목", "SAVED", "2026-11-23T13:20:06+09:00")
    assert "idx_posts_status" in indexes


def test_v5_db_gains_the_account_column_keeping_calls(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    old = sqlite3.connect(path, autocommit=True)
    old.execute("PRAGMA foreign_keys = OFF")
    for statements in MIGRATIONS[:5]:
        apply_migration(old, statements)
    old.execute("PRAGMA user_version = 5")
    old.execute(
        "INSERT INTO agent_calls (RUN_ID, STEP, SESSION_ID, MODEL, EFFORT, CREATED_AT)"
        " VALUES (1, 'SELECT', 's1', 'claude-opus-5-5', 'high', '2026-11-24T00:32:54+09:00')"
    )
    old.close()

    opened = connect(path)
    version = schema_version(opened)
    row = opened.execute("SELECT STEP, ACCOUNT FROM agent_calls WHERE SESSION_ID = 's1'").fetchone()
    opened.close()

    assert version == SCHEMA_VERSION
    assert tuple(row) == ("SELECT", None)


def test_v6_db_drops_the_count_columns_keeping_runs(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    old = sqlite3.connect(path, autocommit=True)
    for statements in MIGRATIONS[:6]:
        apply_migration(old, statements)
    old.execute("PRAGMA user_version = 6")
    old.execute(
        "INSERT INTO runs (RUN_KEY, COMMAND, TRIGGER_TYPE, STARTED_AT, FINISHED_AT, EXIT_CODE, SUMMARY_JSON)"
        " VALUES ('20261124-0030-7201', 'RUN', 'SCHEDULE', '2026-11-24T00:30:00+09:00',"
        " '2026-11-24T01:10:00+09:00', 1, '{\"count\": 2}')"
    )
    old.close()

    opened = connect(path)
    version = schema_version(opened)
    columns = {row[1] for row in opened.execute("PRAGMA table_info(runs)")}
    row = opened.execute(
        "SELECT COMMAND, EXIT_CODE, SUMMARY_JSON FROM runs WHERE RUN_KEY = '20261124-0030-7201'"
    ).fetchone()
    opened.close()

    assert version == SCHEMA_VERSION
    assert not {"REQUESTED_COUNT", "EFFECTIVE_COUNT"} & columns
    assert tuple(row) == ("RUN", 1, '{"count": 2}')


def test_v7_db_gains_the_comments_table_keeping_saves(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    old = sqlite3.connect(path, autocommit=True)
    for statements in MIGRATIONS[:7]:
        apply_migration(old, statements)
    old.execute("PRAGMA user_version = 7")
    old.execute(
        "INSERT INTO runs (RUN_KEY, COMMAND, TRIGGER_TYPE, STARTED_AT) VALUES"
        " ('20261125-0030-aaaa', 'RUN', 'SCHEDULE', '2026-11-25T00:30:00+09:00')"
    )
    old.execute(
        "INSERT INTO saves (RUN_ID, POST_DIR, TITLE, STARTED_AT, CLICKED_AT, RESULT) VALUES"
        " (1, 'r1/post-01-k1', '제목', '2026-11-25T00:40:00+09:00', '2026-11-25T00:41:00+09:00', 'SAVED')"
    )
    old.close()

    opened = connect(path)
    version = schema_version(opened)
    tables = {row[0] for row in opened.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    saved = opened.execute("SELECT TITLE, RESULT FROM saves").fetchall()
    opened.close()

    assert version == SCHEMA_VERSION
    assert "comments" in tables
    assert [tuple(row) for row in saved] == [("제목", "SAVED")]


def test_v12_db_marks_the_existing_comments_as_list_comments(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    old = sqlite3.connect(path, autocommit=True)
    for statements in MIGRATIONS[:12]:
        apply_migration(old, statements)
    old.execute("PRAGMA user_version = 12")
    old.execute(
        "INSERT INTO runs (RUN_KEY, COMMAND, TRIGGER_TYPE, STARTED_AT) VALUES"
        " ('20261130-0030-aaaa', 'RUN', 'SCHEDULE', '2026-11-30T00:30:00+09:00')"
    )
    old.execute(
        "INSERT INTO comments (RUN_ID, TARGET_LINE, BLOG_ID, LOG_NO, STARTED_AT, CLICKED_AT, RESULT) VALUES"
        " (1, 'https://blog.naver.com/a_blog', 'a_blog', '7', '2026-11-30T00:40:00+09:00',"
        " '2026-11-30T00:41:00+09:00', 'COMMENTED')"
    )
    old.close()

    opened = connect(path)
    version = schema_version(opened)
    row = opened.execute("SELECT BLOG_ID, RESULT, SOURCE FROM comments").fetchone()
    opened.close()

    assert version == SCHEMA_VERSION
    assert tuple(row) == ("a_blog", "COMMENTED", "LIST")


def test_v16_db_gains_the_rise_column_and_clears_when_each_season_measure_was_taken(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    old = sqlite3.connect(path, autocommit=True)
    for statements in MIGRATIONS[:16]:
        apply_migration(old, statements)
    old.execute("PRAGMA user_version = 16")
    old.execute(
        "INSERT INTO season_measures (SIGNATURE, TERMS, COMMON_NAME, MEASURED_AT, TERM, VOLUME, SCORE, UPDATED_AT)"
        " VALUES ('festival|제야의종타종행사|2026-12-31', '[\"제야의 종\"]', 0, '2026-12-06T19:07:36+09:00',"
        " '제야의종', 2730, 115558, '2026-12-06T19:07:36+09:00')"
    )
    old.close()

    opened = connect(path)
    version = schema_version(opened)
    row = opened.execute(
        "SELECT TERMS, MEASURED_AT, TERM, VOLUME, SCORE, RISE_LEAD_DAYS FROM season_measures"
    ).fetchone()
    opened.close()

    assert version == SCHEMA_VERSION
    assert tuple(row) == ('["제야의 종"]', None, "제야의종", 2730, 115558, None)


def test_reopening_keeps_data_and_version(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    first = connect(path)
    save_keyword(first, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW)
    first.close()

    second = connect(path)
    count = second.execute("SELECT COUNT(*) FROM keywords").fetchone()[0]
    version = schema_version(second)
    second.close()

    assert count == 1
    assert version == SCHEMA_VERSION


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "blog.db"
    opened = connect(path)
    opened.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    opened.close()

    with pytest.raises(DatabaseError, match="최신"):
        connect(path)


def test_transaction_rolls_back_on_error(connection: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="중간 실패"), transaction(connection):
        save_keyword(connection, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW)
        raise ValueError("중간 실패")

    assert connection.execute("SELECT COUNT(*) FROM keywords").fetchone()[0] == 0


def test_transaction_holds_the_write_lock_from_its_start(tmp_path: Path) -> None:
    db_file = tmp_path / "blog.db"
    opened = connect(db_file)
    other = sqlite3.connect(db_file, timeout=0, autocommit=True)

    with transaction(opened), pytest.raises(sqlite3.OperationalError, match="locked"):
        other.execute("BEGIN IMMEDIATE")

    other.close()
    opened.close()


def test_collect_does_not_overwrite_used_status(connection: sqlite3.Connection) -> None:
    keyword_id = save_keyword(connection, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW)
    connection.execute("UPDATE keywords SET STATUS = 'USED' WHERE ID = ?", (keyword_id,))

    save_keyword(connection, keyword="연말정산", topic="POLICY", exclusion_reason="제외 키워드: 연말", now=NOW)

    row = connection.execute("SELECT STATUS, STATUS_REASON FROM keywords WHERE ID = ?", (keyword_id,)).fetchone()
    assert (row["STATUS"], row["STATUS_REASON"]) == ("USED", None)


def test_lifting_exclusion_returns_keyword_to_new(connection: sqlite3.Connection) -> None:
    keyword_id = save_keyword(
        connection, keyword="선거공약", topic="POLICY", exclusion_reason="제외 키워드: 선거", now=NOW
    )
    excluded = connection.execute("SELECT STATUS FROM keywords WHERE ID = ?", (keyword_id,)).fetchone()["STATUS"]

    save_keyword(connection, keyword="선거공약", topic="POLICY", exclusion_reason=None, now=NOW)

    row = connection.execute("SELECT STATUS, STATUS_REASON FROM keywords WHERE ID = ?", (keyword_id,)).fetchone()
    assert excluded == "EXCLUDED"
    assert (row["STATUS"], row["STATUS_REASON"]) == ("NEW", None)


def test_keyword_keeps_first_topic(connection: sqlite3.Connection) -> None:
    first = save_keyword(connection, keyword="IRP", topic="POLICY", exclusion_reason=None, now=NOW)

    second = save_keyword(connection, keyword="IRP", topic="FINANCE", exclusion_reason=None, now=NOW)

    topic = connection.execute("SELECT TOPIC FROM keywords WHERE ID = ?", (first,)).fetchone()["TOPIC"]
    assert second == first
    assert topic == "POLICY"


def test_same_day_snapshot_is_overwritten(connection: sqlite3.Connection) -> None:
    keyword_id = save_keyword(connection, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW)

    upsert_snapshot(connection, _snapshot(keyword_id, "2026-11-18", 1.0))
    upsert_snapshot(connection, _snapshot(keyword_id, "2026-11-18", 2.5))

    rows = connection.execute(
        "SELECT SEARCH_INCREASE FROM keyword_snapshots WHERE KEYWORD_ID = ?", (keyword_id,)
    ).fetchall()
    assert [row["SEARCH_INCREASE"] for row in rows] == [pytest.approx(2.5)]


def test_overwriting_an_old_format_row_clears_its_score_and_doc_count(connection: sqlite3.Connection) -> None:
    keyword_id = save_keyword(connection, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW)
    _old_format_snapshot(connection, keyword_id, "2026-11-18", 12.5)

    upsert_snapshot(connection, _snapshot(keyword_id, "2026-11-18", 300.0, rising=True))

    row = connection.execute(
        "SELECT SCORE, DOC_COUNT, SEARCH_INCREASE, RISING FROM keyword_snapshots WHERE KEYWORD_ID = ?", (keyword_id,)
    ).fetchone()
    assert tuple(row) == (None, None, pytest.approx(300.0), 1)


def test_api_calls_are_counted_from_kst_boundary(connection: sqlite3.Connection) -> None:
    for api, called_at in (
        ("SEARCH", "2026-11-17T23:59:59+09:00"),
        ("SEARCH", "2026-11-18T00:00:00+09:00"),
        ("DATALAB", "2026-11-18T00:00:01+09:00"),
    ):
        record_api_call(connection, None, ApiCallRecord(api, "/x", called_at, 1, 200, "OK", None))

    assert count_api_calls(connection, "SEARCH", "2026-11-18T00:00:00+09:00") == 1


def test_news_origin_only_breaks_ties_after_rising_and_increase(connection: sqlite3.Connection) -> None:
    ids = {
        name: save_keyword(connection, keyword=name, topic="ECONOMY", exclusion_reason=None, now=NOW)
        for name in ("시드뜸", "시드큼", "뉴스작음", "뉴스안잼")
    }
    upsert_snapshot(connection, _snapshot(ids["시드뜸"], "2026-11-18", 1500.0, rising=True))
    upsert_snapshot(connection, _snapshot(ids["시드큼"], "2026-11-18", 800.0))
    upsert_snapshot(connection, _snapshot(ids["뉴스작음"], "2026-11-18", 10.0, origin="NEWS"))
    upsert_snapshot(connection, _snapshot(ids["뉴스안잼"], "2026-11-18", None, origin="NEWS"))

    rows = query_trends(connection, since="2026-11-18", topic=None, status=None, limit=10)

    assert [row.keyword for row in rows] == ["시드뜸", "시드큼", "뉴스작음", "뉴스안잼"]


def test_trends_use_latest_snapshot_rising_first_then_by_increase_with_unmeasured_as_zero(
    connection: sqlite3.Connection,
) -> None:
    ids = {
        name: save_keyword(connection, keyword=name, topic="ECONOMY", exclusion_reason=None, now=NOW)
        for name in ("A", "B", "C", "D", "E")
    }
    upsert_snapshot(connection, _snapshot(ids["A"], "2026-11-17", 9000.0, rising=True))
    upsert_snapshot(connection, _snapshot(ids["A"], "2026-11-18", 50.0))
    upsert_snapshot(connection, _snapshot(ids["B"], "2026-11-18", 10.0, rising=True))
    upsert_snapshot(connection, _snapshot(ids["C"], "2026-11-18", None))
    _old_format_snapshot(connection, ids["D"], "2026-11-18", 64.0)
    upsert_snapshot(connection, _snapshot(ids["E"], "2026-11-18", -100.0))

    rows = query_trends(connection, since="2026-11-17", topic=None, status=None, limit=10)

    assert [(row.keyword, row.collected_on) for row in rows] == [
        ("B", "2026-11-18"),
        ("A", "2026-11-18"),
        ("C", "2026-11-18"),
        ("D", "2026-11-18"),
        ("E", "2026-11-18"),
    ]


def test_trends_break_equal_increases_news_first_then_by_monthly_volume(connection: sqlite3.Connection) -> None:
    ids = {
        name: save_keyword(connection, keyword=name, topic="ECONOMY", exclusion_reason=None, now=NOW)
        for name in ("가계부채", "달러인덱스", "환율")
    }
    upsert_snapshot(connection, _snapshot(ids["가계부채"], "2026-11-18", None, volume=1_000, origin="NEWS"))
    upsert_snapshot(connection, _snapshot(ids["달러인덱스"], "2026-11-18", None, volume=9_000))
    upsert_snapshot(connection, _snapshot(ids["환율"], "2026-11-18", None, volume=90_000))

    rows = query_trends(connection, since="2026-11-18", topic=None, status=None, limit=10)

    assert [row.keyword for row in rows] == ["가계부채", "환율", "달러인덱스"]


def test_trends_filter_topic_status_and_since(connection: sqlite3.Connection) -> None:
    rows_to_add = (
        ("경제A", "ECONOMY", None, "2026-11-18"),
        ("경제제외", "ECONOMY", "제외 키워드: 선거", "2026-11-18"),
        ("정책A", "POLICY", None, "2026-11-18"),
        ("경제옛날", "ECONOMY", None, "2026-11-10"),
    )
    for keyword, topic, reason, day in rows_to_add:
        keyword_id = save_keyword(connection, keyword=keyword, topic=topic, exclusion_reason=reason, now=NOW)
        upsert_snapshot(connection, _snapshot(keyword_id, day, 1.0))

    rows = query_trends(connection, since="2026-11-17", topic="ECONOMY", status="NEW", limit=10)

    assert [row.keyword for row in rows] == ["경제A"]


def test_trends_carry_keyword_id(connection: sqlite3.Connection) -> None:
    ids = {
        name: save_keyword(connection, keyword=name, topic="POLICY", exclusion_reason=None, now=NOW)
        for name in ("근로장려금", "연말정산")
    }
    for keyword_id in ids.values():
        upsert_snapshot(connection, _snapshot(keyword_id, "2026-11-18", 1.0))

    rows = query_trends(connection, since="2026-11-18", topic=None, status=None, limit=10)

    assert {row.keyword: row.keyword_id for row in rows} == ids


def test_ai_review_can_reassign_topic(connection: sqlite3.Connection) -> None:
    keyword_id = save_keyword(connection, keyword="적금계산기", topic="ECONOMY", exclusion_reason=None, now=NOW)

    save_keyword(connection, keyword="적금계산기", topic="FINANCE", exclusion_reason=None, now=NOW, reassign_topic=True)

    assert connection.execute("SELECT TOPIC FROM keywords WHERE ID = ?", (keyword_id,)).fetchone()[0] == "FINANCE"


def test_latest_review_within_period_wins(connection: sqlite3.Connection) -> None:
    record_reviews(
        connection,
        None,
        [
            KeywordReviewRecord("A", "policy", "REJECT", "person", "x", "s1", "2026-10-01T00:00:00+09:00", "c1"),
            KeywordReviewRecord("A", "policy", "REJECT", "person", "x", "s2", "2026-11-10T00:00:00+09:00", "c1"),
            KeywordReviewRecord("A", "policy", "KEEP", None, None, "s3", "2026-11-17T00:00:00+09:00", "c1"),
            KeywordReviewRecord("B", "policy", "KEEP", None, None, "s1", "2026-10-01T00:00:00+09:00", "c1"),
        ],
    )

    found = latest_reviews(connection, ["A", "B"], "2026-10-19T00:00:00+09:00", "c1")

    assert {keyword: record.verdict for keyword, record in found.items()} == {"A": "KEEP"}


def test_reviews_under_other_criteria_are_ignored_even_if_newer(connection: sqlite3.Connection) -> None:
    record_reviews(
        connection,
        None,
        [
            KeywordReviewRecord("A", "policy", "REJECT", "person", "x", "s1", "2026-11-10T00:00:00+09:00", "c-now"),
            KeywordReviewRecord("A", "realestate", "KEEP", None, None, "s2", "2026-11-17T00:00:00+09:00", "c-old"),
            KeywordReviewRecord("B", "policy", "KEEP", None, None, "s2", "2026-11-17T00:00:00+09:00", "c-old"),
        ],
    )

    found = latest_reviews(connection, ["A", "B"], "2026-10-19T00:00:00+09:00", "c-now")

    assert {keyword: (record.verdict, record.criteria_hash) for keyword, record in found.items()} == {
        "A": ("REJECT", "c-now")
    }
