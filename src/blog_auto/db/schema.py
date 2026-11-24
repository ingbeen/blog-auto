"""스키마 마이그레이션 — `PRAGMA user_version` 이 적용된 마이그레이션 수다 (DESIGN §6.1).

스키마를 바꿀 때는 기존 함수를 고치지 않고 함수를 하나 덧붙인다 — 이미 만든 DB 는 고친 함수를 다시 돌지 않는다.
"""

import sqlite3
from collections.abc import Callable

_V1_STATEMENTS = (
    """
    CREATE TABLE runs (
        ID INTEGER PRIMARY KEY,
        RUN_KEY TEXT NOT NULL UNIQUE,
        COMMAND TEXT NOT NULL,
        TRIGGER_TYPE TEXT NOT NULL,
        STARTED_AT TEXT NOT NULL,
        FINISHED_AT TEXT,
        EXIT_CODE INTEGER,
        REQUESTED_COUNT INTEGER,
        EFFECTIVE_COUNT INTEGER,
        CLI_VERSION TEXT,
        SUMMARY_JSON TEXT
    )
    """,
    """
    CREATE TABLE keywords (
        ID INTEGER PRIMARY KEY,
        KEYWORD TEXT NOT NULL UNIQUE,
        TOPIC TEXT NOT NULL,
        STATUS TEXT NOT NULL DEFAULT 'NEW',
        STATUS_REASON TEXT,
        FIRST_SEEN_AT TEXT NOT NULL,
        UPDATED_AT TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE keyword_snapshots (
        ID INTEGER PRIMARY KEY,
        KEYWORD_ID INTEGER NOT NULL REFERENCES keywords (ID),
        COLLECTED_ON TEXT NOT NULL,
        ORIGIN TEXT NOT NULL,
        MONTHLY_PC INTEGER,
        MONTHLY_MOBILE INTEGER,
        COMP_IDX TEXT,
        DOC_COUNT INTEGER,
        TREND_MULTIPLE REAL,
        SCORE REAL,
        RAW_JSON TEXT,
        UNIQUE (KEYWORD_ID, COLLECTED_ON)
    )
    """,
    """
    CREATE TABLE api_calls (
        ID INTEGER PRIMARY KEY,
        RUN_ID INTEGER REFERENCES runs (ID),
        API TEXT NOT NULL,
        ENDPOINT TEXT NOT NULL,
        CALLED_AT TEXT NOT NULL,
        ELAPSED_MS INTEGER,
        HTTP_STATUS INTEGER,
        RESULT TEXT NOT NULL,
        RAW_PATH TEXT
    )
    """,
    """
    CREATE TABLE indicators (
        SERIES_ID TEXT NOT NULL,
        PERIOD TEXT NOT NULL,
        VALUE REAL NOT NULL,
        UNIT TEXT,
        UPDATED_AT TEXT NOT NULL,
        PRIMARY KEY (SERIES_ID, PERIOD)
    )
    """,
    "CREATE INDEX idx_snapshots_collected_on ON keyword_snapshots (COLLECTED_ON)",
    "CREATE INDEX idx_api_calls_api_called_at ON api_calls (API, CALLED_AT)",
)


_V2_STATEMENTS = (
    # POST_ID 는 posts(07 단계)가 생기기 전이라 외래 키를 걸지 않음
    """
    CREATE TABLE agent_calls (
        ID INTEGER PRIMARY KEY,
        POST_ID INTEGER,
        RUN_ID INTEGER REFERENCES runs (ID),
        STEP TEXT NOT NULL,
        SESSION_ID TEXT NOT NULL UNIQUE,
        MODEL TEXT,
        EFFORT TEXT,
        COST_USD REAL,
        INPUT_TOKENS INTEGER,
        OUTPUT_TOKENS INTEGER,
        CACHE_CREATION_TOKENS INTEGER,
        CACHE_READ_TOKENS INTEGER,
        ELAPSED_SECONDS REAL,
        FAILURE_KIND TEXT,
        RAW_PATH TEXT,
        CREATED_AT TEXT NOT NULL
    )
    """,
    # AI 검토 판정 이력 — 덧붙이기만 하고, 유효 기간 안의 마지막 판정을 다시 쓴다 (D95)
    """
    CREATE TABLE keyword_reviews (
        ID INTEGER PRIMARY KEY,
        KEYWORD TEXT NOT NULL,
        TOPIC TEXT NOT NULL,
        VERDICT TEXT NOT NULL,
        REASON TEXT,
        NOTE TEXT,
        RUN_ID INTEGER REFERENCES runs (ID),
        SESSION_ID TEXT,
        REVIEWED_AT TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_keyword_reviews_keyword ON keyword_reviews (KEYWORD, REVIEWED_AT)",
)


_V3_STATEMENTS = (
    # 글 한 편 (07). 끝 상태(DRAFTED · GATE_FAILED · SKIPPED …)가 아니면 중단된 글
    """
    CREATE TABLE posts (
        ID INTEGER PRIMARY KEY,
        RUN_ID INTEGER NOT NULL REFERENCES runs (ID),
        KEYWORD_ID INTEGER NOT NULL REFERENCES keywords (ID),
        FORMAT TEXT NOT NULL,
        SEARCH_INTENT TEXT NOT NULL,
        TITLE TEXT,
        STATUS TEXT NOT NULL,
        STATUS_REASON TEXT,
        POST_DIR TEXT NOT NULL,
        SAVED_AT TEXT,
        PUBLISHED_URL TEXT,
        PUBLISHED_AT TEXT,
        CREATED_AT TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_posts_status ON posts (STATUS)",
    # 한도 사용률 (0 ~ 1) — stream-json 의 rate_limit_event (DESIGN §4.2)
    "ALTER TABLE agent_calls ADD COLUMN FIVE_HOUR_UTILIZATION REAL",
    "ALTER TABLE agent_calls ADD COLUMN SEVEN_DAY_UTILIZATION REAL",
)


_V4_STATEMENTS = (
    # 임시저장 시도 한 번 (08). 「저장」을 누르기 직전에 CLICKED_AT 을 커밋한다 — 하루 상한은 이 칸으로 센다 (D103).
    # POST_ID 가 NULL 이면 DB 에 없는 글 패키지(손으로 만든 시험 패키지 등). RESULT 가 NULL 이면 도중에 끊긴 시도
    """
    CREATE TABLE saves (
        ID INTEGER PRIMARY KEY,
        RUN_ID INTEGER NOT NULL REFERENCES runs (ID),
        POST_ID INTEGER REFERENCES posts (ID),
        POST_DIR TEXT NOT NULL,
        TITLE TEXT NOT NULL,
        STARTED_AT TEXT NOT NULL,
        CLICKED_AT TEXT,
        FINISHED_AT TEXT,
        RESULT TEXT,
        FAILURE_KIND TEXT,
        DETAIL TEXT,
        DRAFT_COUNT_BEFORE INTEGER,
        DRAFT_COUNT_AFTER INTEGER,
        SHOTS_DIR TEXT
    )
    """,
    "CREATE INDEX idx_saves_clicked_at ON saves (CLICKED_AT)",
)


_V5_STATEMENTS = (
    # 발행 칸 — 노출 모니터링을 만들지 않아 쓰는 곳이 없음 (D138)
    "ALTER TABLE posts DROP COLUMN PUBLISHED_URL",
    "ALTER TABLE posts DROP COLUMN PUBLISHED_AT",
)


_V6_STATEMENTS = (
    # 부른 Claude 계정 — 실행이 계정을 우선순위대로 고르고 바꾼다 (D140). 그 전 행은 NULL
    "ALTER TABLE agent_calls ADD COLUMN ACCOUNT TEXT",
)


_V7_STATEMENTS = (
    # 읽고 쓰는 곳이 없는 칸 — 실행 편수는 요약 JSON 에 있다
    "ALTER TABLE runs DROP COLUMN REQUESTED_COUNT",
    "ALTER TABLE runs DROP COLUMN EFFECTIVE_COUNT",
)


def _migrate_to_v1(connection: sqlite3.Connection) -> None:
    for statement in _V1_STATEMENTS:
        connection.execute(statement)


def _migrate_to_v2(connection: sqlite3.Connection) -> None:
    for statement in _V2_STATEMENTS:
        connection.execute(statement)


def _migrate_to_v3(connection: sqlite3.Connection) -> None:
    for statement in _V3_STATEMENTS:
        connection.execute(statement)


def _migrate_to_v4(connection: sqlite3.Connection) -> None:
    for statement in _V4_STATEMENTS:
        connection.execute(statement)


def _migrate_to_v5(connection: sqlite3.Connection) -> None:
    for statement in _V5_STATEMENTS:
        connection.execute(statement)


def _migrate_to_v6(connection: sqlite3.Connection) -> None:
    for statement in _V6_STATEMENTS:
        connection.execute(statement)


def _migrate_to_v7(connection: sqlite3.Connection) -> None:
    for statement in _V7_STATEMENTS:
        connection.execute(statement)


MIGRATIONS: tuple[Callable[[sqlite3.Connection], None], ...] = (
    _migrate_to_v1,
    _migrate_to_v2,
    _migrate_to_v3,
    _migrate_to_v4,
    _migrate_to_v5,
    _migrate_to_v6,
    _migrate_to_v7,
)
SCHEMA_VERSION = len(MIGRATIONS)
