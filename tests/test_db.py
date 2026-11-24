"""DB — 마이그레이션 · 트랜잭션 · 키워드 상태 · 스냅샷 덮어쓰기 · 호출 수 · 조회 (DESIGN §6.1, D76 · D77)."""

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


def _snapshot(keyword_id: int, collected_on: str, score: float | None, doc_count: int | None = 10) -> Snapshot:
    return Snapshot(
        keyword_id=keyword_id,
        collected_on=collected_on,
        origin="SEED",
        monthly_pc=100,
        monthly_mobile=None,
        comp_idx="높음",
        doc_count=doc_count,
        trend_multiple=None,
        score=score,
        raw={"searchad": {"relKeyword": "x"}},
    )


def test_fresh_db_is_migrated_with_wal(tmp_path: Path) -> None:
    """새 DB 는 열 때 현재 스키마 버전까지 만들어지고 WAL 모드다.

    Given: 없는 DB 파일
    When: connect 하면
    Then: user_version 이 SCHEMA_VERSION, 06 이 쓰는 테이블이 있고 journal_mode 는 wal
    """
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
    """06 에서 만든 v2 DB 는 열 때 v3 이후가 덧붙고, 이미 쌓인 행은 그대로다 — 기존 마이그레이션은 다시 돌지 않는다.

    Given: v1 · v2 마이그레이션만 돈 DB 에 agent_calls 한 행 (06 의 기록)
    When: connect 하면
    Then: 현재 버전, posts 테이블이 생기고, 그 행은 남고 새 사용률 칸은 NULL
    """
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
    """노출 모니터링을 만들지 않아 posts 의 발행 칸은 쓰는 곳이 없다 — 열 때 칸만 빠지고 글 행은 그대로다 (D138).

    Given: v1 ~ v4 마이그레이션만 돈 DB 에 임시저장한 글 한 행
    When: connect 하면
    Then: 현재 버전, posts 에 PUBLISHED_URL · PUBLISHED_AT 이 없고, 그 행의 제목 · 상태 · 저장 시각과 상태 인덱스는 남음
    """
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
    """실행이 계정을 고르면서 호출마다 계정을 남긴다 — 열 때 칸이 생기고, 그 전 호출 행은 계정 모름(NULL) (D140).

    Given: v1 ~ v5 마이그레이션만 돈 DB 에 호출 한 행
    When: connect 하면
    Then: 현재 버전, agent_calls 에 ACCOUNT 칸, 그 행은 남고 ACCOUNT 는 NULL
    """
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
    """runs 의 편수 칸(요청 · 실효)은 쓰는 곳이 없다 — 열 때 칸만 빠지고 실행 행은 그대로다.

    Given: v1 ~ v6 마이그레이션만 돈 DB 에 끝난 실행 한 행 (편수 칸은 NULL)
    When: connect 하면
    Then: 현재 버전, runs 에 REQUESTED_COUNT · EFFECTIVE_COUNT 가 없고, 그 행의 명령 · 종료 코드 · 요약은 남음
    """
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


def test_reopening_keeps_data_and_version(tmp_path: Path) -> None:
    """다시 열어도 마이그레이션이 다시 돌지 않아 데이터가 남는다.

    Given: 키워드 한 행을 넣고 닫은 DB
    When: 다시 connect 하면
    Then: 행이 그대로, 버전도 그대로
    """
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
    """코드보다 새 스키마의 DB 는 열지 않는다 — 모르는 구조에 쓰지 않게.

    Given: user_version 을 SCHEMA_VERSION + 1 로 올린 DB
    When: connect 하면
    Then: DatabaseError (최신으로 받으라는 안내)
    """
    path = tmp_path / "blog.db"
    opened = connect(path)
    opened.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    opened.close()

    with pytest.raises(DatabaseError, match="최신"):
        connect(path)


def test_transaction_rolls_back_on_error(connection: sqlite3.Connection) -> None:
    """트랜잭션 안에서 예외가 나면 그 안의 쓰기가 모두 되돌려진다.

    Given: 키워드를 넣은 뒤 예외를 내는 트랜잭션
    When: 실행하면
    Then: 예외가 그대로 올라오고 keywords 는 비어 있다
    """
    with pytest.raises(ValueError, match="중간 실패"), transaction(connection):
        save_keyword(connection, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW)
        raise ValueError("중간 실패")

    assert connection.execute("SELECT COUNT(*) FROM keywords").fetchone()[0] == 0


def test_collect_does_not_overwrite_used_status(connection: sqlite3.Connection) -> None:
    """선정에 쓰인(USED) 키워드는 다시 수집돼도 상태가 바뀌지 않는다.

    Given: USED 로 바꾼 키워드
    When: 제외 사유와 함께 다시 저장하면
    Then: 상태는 USED 그대로
    """
    keyword_id = save_keyword(connection, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW)
    connection.execute("UPDATE keywords SET STATUS = 'USED' WHERE ID = ?", (keyword_id,))

    save_keyword(connection, keyword="연말정산", topic="POLICY", exclusion_reason="제외 키워드: 연말", now=NOW)

    row = connection.execute("SELECT STATUS, STATUS_REASON FROM keywords WHERE ID = ?", (keyword_id,)).fetchone()
    assert (row["STATUS"], row["STATUS_REASON"]) == ("USED", None)


def test_lifting_exclusion_returns_keyword_to_new(connection: sqlite3.Connection) -> None:
    """제외 키워드를 지운 뒤 다시 수집하면 EXCLUDED 가 NEW 로 돌아온다.

    Given: 제외 사유로 저장된 키워드
    When: 사유 없이 다시 저장하면
    Then: NEW, 사유 없음
    """
    keyword_id = save_keyword(
        connection, keyword="선거공약", topic="POLICY", exclusion_reason="제외 키워드: 선거", now=NOW
    )
    excluded = connection.execute("SELECT STATUS FROM keywords WHERE ID = ?", (keyword_id,)).fetchone()["STATUS"]

    save_keyword(connection, keyword="선거공약", topic="POLICY", exclusion_reason=None, now=NOW)

    row = connection.execute("SELECT STATUS, STATUS_REASON FROM keywords WHERE ID = ?", (keyword_id,)).fetchone()
    assert excluded == "EXCLUDED"
    assert (row["STATUS"], row["STATUS_REASON"]) == ("NEW", None)


def test_keyword_keeps_first_topic(connection: sqlite3.Connection) -> None:
    """같은 키워드가 다른 주제에서 또 나와도 처음 주제를 유지한다.

    Given: POLICY 로 저장된 키워드
    When: FINANCE 로 다시 저장하면
    Then: 같은 ID, 주제는 POLICY
    """
    first = save_keyword(connection, keyword="IRP", topic="POLICY", exclusion_reason=None, now=NOW)

    second = save_keyword(connection, keyword="IRP", topic="FINANCE", exclusion_reason=None, now=NOW)

    topic = connection.execute("SELECT TOPIC FROM keywords WHERE ID = ?", (first,)).fetchone()["TOPIC"]
    assert second == first
    assert topic == "POLICY"


def test_same_day_snapshot_is_overwritten(connection: sqlite3.Connection) -> None:
    """같은 날 다시 수집하면 그 날 스냅샷 한 행을 덮어쓴다 (D77).

    Given: 같은 키워드 · 같은 날의 스냅샷 두 번 (점수 1.0 → 2.5)
    When: 둘 다 upsert 하면
    Then: 행은 하나, 점수는 나중 값
    """
    keyword_id = save_keyword(connection, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW)

    upsert_snapshot(connection, _snapshot(keyword_id, "2026-11-18", 1.0))
    upsert_snapshot(connection, _snapshot(keyword_id, "2026-11-18", 2.5))

    rows = connection.execute("SELECT SCORE FROM keyword_snapshots WHERE KEYWORD_ID = ?", (keyword_id,)).fetchall()
    assert [row["SCORE"] for row in rows] == [pytest.approx(2.5)]


def test_api_calls_are_counted_from_kst_boundary(connection: sqlite3.Connection) -> None:
    """호출 수는 since 시각 이후만 센다 — 자정 직전 호출은 그날로 치지 않는다 (D76).

    Given: 23:59:59 와 다음 날 00:00:00 의 SEARCH 호출, 다음 날 DATALAB 호출
    When: 다음 날 00:00:00 부터 SEARCH 를 세면
    Then: 1
    """
    for api, called_at in (
        ("SEARCH", "2026-11-17T23:59:59+09:00"),
        ("SEARCH", "2026-11-18T00:00:00+09:00"),
        ("DATALAB", "2026-11-18T00:00:01+09:00"),
    ):
        record_api_call(connection, None, ApiCallRecord(api, "/x", called_at, 1, 200, "OK", None))

    assert count_api_calls(connection, "SEARCH", "2026-11-18T00:00:00+09:00") == 1


def test_trends_use_latest_snapshot_ordered_by_score(connection: sqlite3.Connection) -> None:
    """조회는 키워드마다 기간 안 가장 최근 스냅샷이고, 점수 높은 순 · 점수 없음은 뒤다.

    Given: A(17일 점수 1 → 18일 점수 5), B(18일 점수 3), C(18일 점수 없음)
    When: 17일 이후로 조회하면
    Then: A(18일) · B · C 순서
    """
    ids = {
        name: save_keyword(connection, keyword=name, topic="ECONOMY", exclusion_reason=None, now=NOW)
        for name in ("A", "B", "C")
    }
    upsert_snapshot(connection, _snapshot(ids["A"], "2026-11-17", 1.0))
    upsert_snapshot(connection, _snapshot(ids["A"], "2026-11-18", 5.0))
    upsert_snapshot(connection, _snapshot(ids["B"], "2026-11-18", 3.0))
    upsert_snapshot(connection, _snapshot(ids["C"], "2026-11-18", None, doc_count=None))

    rows = query_trends(connection, since="2026-11-17", topic=None, status=None, limit=10)

    assert [(row.keyword, row.collected_on) for row in rows] == [
        ("A", "2026-11-18"),
        ("B", "2026-11-18"),
        ("C", "2026-11-18"),
    ]


def test_trends_filter_topic_status_and_since(connection: sqlite3.Connection) -> None:
    """주제 · 상태 · 기간 조건이 모두 걸린다.

    Given: ECONOMY NEW(18일), ECONOMY EXCLUDED(18일), POLICY NEW(18일), ECONOMY NEW(10일만)
    When: 17일 이후 · ECONOMY · NEW 로 조회하면
    Then: ECONOMY NEW(18일) 하나
    """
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
    """조회 결과는 키워드 ID 를 함께 준다 — 선정 단계가 후보를 id 로 돌려받는다 (D95).

    Given: 두 키워드의 스냅샷
    When: 조회하면
    Then: 행마다 그 키워드를 저장할 때 받은 ID
    """
    ids = {
        name: save_keyword(connection, keyword=name, topic="POLICY", exclusion_reason=None, now=NOW)
        for name in ("근로장려금", "연말정산")
    }
    for keyword_id in ids.values():
        upsert_snapshot(connection, _snapshot(keyword_id, "2026-11-18", 1.0))

    rows = query_trends(connection, since="2026-11-18", topic=None, status=None, limit=10)

    assert {row.keyword: row.keyword_id for row in rows} == ids


def test_ai_review_can_reassign_topic(connection: sqlite3.Connection) -> None:
    """AI 검토가 정한 주제(reassign_topic)는 처음 주제를 바꾼다 — 그렇지 않으면 처음 주제 유지.

    Given: ECONOMY 로 처음 저장된 적금계산기
    When: FINANCE 로 reassign_topic 과 함께 저장하면
    Then: FINANCE
    """
    keyword_id = save_keyword(connection, keyword="적금계산기", topic="ECONOMY", exclusion_reason=None, now=NOW)

    save_keyword(connection, keyword="적금계산기", topic="FINANCE", exclusion_reason=None, now=NOW, reassign_topic=True)

    assert connection.execute("SELECT TOPIC FROM keywords WHERE ID = ?", (keyword_id,)).fetchone()[0] == "FINANCE"


def test_latest_review_within_period_wins(connection: sqlite3.Connection) -> None:
    """판정은 since 이후 것 중 가장 최근 것을 쓴다 — since 보다 오래된 판정은 없는 것으로 본다.

    Given: A 의 판정 세 개 (10-01 REJECT · 11-10 REJECT · 11-17 KEEP), B 의 10-01 판정
    When: 10-19 이후로 찾으면
    Then: A 는 11-17 KEEP, B 는 없음
    """
    record_reviews(
        connection,
        None,
        [
            KeywordReviewRecord("A", "policy", "REJECT", "person", "x", "s1", "2026-10-01T00:00:00+09:00"),
            KeywordReviewRecord("A", "policy", "REJECT", "person", "x", "s2", "2026-11-10T00:00:00+09:00"),
            KeywordReviewRecord("A", "policy", "KEEP", None, None, "s3", "2026-11-17T00:00:00+09:00"),
            KeywordReviewRecord("B", "policy", "KEEP", None, None, "s1", "2026-10-01T00:00:00+09:00"),
        ],
    )

    found = latest_reviews(connection, ["A", "B"], "2026-10-19T00:00:00+09:00")

    assert {keyword: record.verdict for keyword, record in found.items()} == {"A": "KEEP"}
