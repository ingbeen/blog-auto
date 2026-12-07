import sqlite3
from collections.abc import Sequence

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
    "ALTER TABLE agent_calls ADD COLUMN FIVE_HOUR_UTILIZATION REAL",
    "ALTER TABLE agent_calls ADD COLUMN SEVEN_DAY_UTILIZATION REAL",
)


_V4_STATEMENTS = (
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
    "ALTER TABLE posts DROP COLUMN PUBLISHED_URL",
    "ALTER TABLE posts DROP COLUMN PUBLISHED_AT",
)


_V6_STATEMENTS = ("ALTER TABLE agent_calls ADD COLUMN ACCOUNT TEXT",)


_V7_STATEMENTS = (
    "ALTER TABLE runs DROP COLUMN REQUESTED_COUNT",
    "ALTER TABLE runs DROP COLUMN EFFECTIVE_COUNT",
)


_V8_STATEMENTS = (
    """
    CREATE TABLE comments (
        ID INTEGER PRIMARY KEY,
        RUN_ID INTEGER NOT NULL REFERENCES runs (ID),
        TARGET_LINE TEXT NOT NULL,
        BLOG_ID TEXT NOT NULL,
        LOG_NO TEXT,
        TITLE TEXT,
        COMMENT TEXT,
        STARTED_AT TEXT NOT NULL,
        CLICKED_AT TEXT,
        FINISHED_AT TEXT,
        RESULT TEXT,
        REASON TEXT,
        LIKED INTEGER
    )
    """,
    "CREATE INDEX idx_comments_clicked_at ON comments (CLICKED_AT)",
    "CREATE INDEX idx_comments_post ON comments (BLOG_ID, LOG_NO)",
)


_V9_STATEMENTS = ("ALTER TABLE keyword_reviews ADD COLUMN CRITERIA_HASH TEXT",)


_V10_STATEMENTS = (
    "ALTER TABLE keyword_snapshots ADD COLUMN SEARCH_INCREASE REAL",
    "ALTER TABLE keyword_snapshots ADD COLUMN RISING INTEGER",
)


_V11_STATEMENTS = (
    """
    CREATE TABLE season_events (
        ID INTEGER PRIMARY KEY,
        SOURCE TEXT NOT NULL,
        EVENT_KEY TEXT NOT NULL,
        KIND TEXT NOT NULL,
        NAME TEXT NOT NULL,
        START_ON TEXT NOT NULL,
        END_ON TEXT NOT NULL,
        DETAIL TEXT NOT NULL,
        CITE TEXT NOT NULL,
        DAY_OFF INTEGER,
        KEYWORD TEXT,
        PUBLISH_FROM TEXT,
        PUBLISH_TO TEXT,
        FIRST_SEEN_AT TEXT NOT NULL,
        UPDATED_AT TEXT NOT NULL,
        UNIQUE (SOURCE, EVENT_KEY)
    )
    """,
    "CREATE INDEX idx_season_events_start ON season_events (START_ON)",
    """
    CREATE TABLE season_fetches (
        SOURCE TEXT NOT NULL,
        PERIOD TEXT NOT NULL,
        FETCHED_AT TEXT NOT NULL,
        RUN_ID INTEGER REFERENCES runs (ID),
        EVENT_COUNT INTEGER NOT NULL,
        PRIMARY KEY (SOURCE, PERIOD)
    )
    """,
    """
    CREATE TABLE season_news_seen (
        TITLE_KEY TEXT PRIMARY KEY,
        SEEN_AT TEXT NOT NULL
    )
    """,
    "ALTER TABLE keywords ADD COLUMN SEASON_EVENT TEXT",
)


_V12_STATEMENTS = (
    """
    CREATE TABLE season_retries (
        SOURCE TEXT NOT NULL,
        PERIOD TEXT NOT NULL,
        FAILED_AT TEXT NOT NULL,
        RUN_ID INTEGER REFERENCES runs (ID),
        PRIMARY KEY (SOURCE, PERIOD)
    )
    """,
)


_V13_STATEMENTS = ("ALTER TABLE comments ADD COLUMN SOURCE TEXT NOT NULL DEFAULT 'LIST'",)


_V14_STATEMENTS = (
    """
    CREATE TABLE buddy_requests (
        ID INTEGER PRIMARY KEY,
        RUN_ID INTEGER NOT NULL REFERENCES runs (ID),
        COMMENT_ID INTEGER NOT NULL REFERENCES comments (ID),
        BLOG_ID TEXT NOT NULL,
        MESSAGE TEXT NOT NULL,
        STARTED_AT TEXT NOT NULL,
        CLICKED_AT TEXT,
        FINISHED_AT TEXT,
        RESULT TEXT,
        REASON TEXT
    )
    """,
    "CREATE INDEX idx_buddy_requests_clicked_at ON buddy_requests (CLICKED_AT)",
    "CREATE INDEX idx_buddy_requests_blog ON buddy_requests (BLOG_ID)",
)


_V15_STATEMENTS = (
    """
    CREATE TABLE photo_calls (
        ID INTEGER PRIMARY KEY,
        RUN_ID INTEGER REFERENCES runs (ID),
        POST_ID INTEGER REFERENCES posts (ID),
        ACCOUNT TEXT NOT NULL,
        MODEL TEXT NOT NULL,
        WIDTH INTEGER,
        HEIGHT INTEGER,
        STEPS INTEGER,
        SEED INTEGER,
        HTTP_STATUS INTEGER,
        ERROR_CODES TEXT,
        NEURONS REAL,
        ELAPSED_SECONDS REAL,
        RESULT TEXT NOT NULL,
        USAGE_DAY TEXT NOT NULL,
        CREATED_AT TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_photo_calls_account_day ON photo_calls (ACCOUNT, USAGE_DAY)",
)


_V16_STATEMENTS = (
    """
    CREATE TABLE season_measures (
        SIGNATURE TEXT PRIMARY KEY,
        TERMS TEXT,
        COMMON_NAME INTEGER,
        MEASURED_AT TEXT,
        TERM TEXT,
        VOLUME INTEGER,
        LAST_YEAR_TERM TEXT,
        LAST_YEAR_VOLUME INTEGER,
        SCORE INTEGER,
        RAW_JSON TEXT,
        UPDATED_AT TEXT NOT NULL
    )
    """,
)


_V17_STATEMENTS = (
    "ALTER TABLE season_measures ADD COLUMN RISE_LEAD_DAYS INTEGER",
    "UPDATE season_measures SET MEASURED_AT = NULL",
)


MIGRATIONS: tuple[tuple[str, ...], ...] = (
    _V1_STATEMENTS,
    _V2_STATEMENTS,
    _V3_STATEMENTS,
    _V4_STATEMENTS,
    _V5_STATEMENTS,
    _V6_STATEMENTS,
    _V7_STATEMENTS,
    _V8_STATEMENTS,
    _V9_STATEMENTS,
    _V10_STATEMENTS,
    _V11_STATEMENTS,
    _V12_STATEMENTS,
    _V13_STATEMENTS,
    _V14_STATEMENTS,
    _V15_STATEMENTS,
    _V16_STATEMENTS,
    _V17_STATEMENTS,
)
SCHEMA_VERSION = len(MIGRATIONS)


def apply_migration(connection: sqlite3.Connection, statements: Sequence[str]) -> None:
    for statement in statements:
        connection.execute(statement)
