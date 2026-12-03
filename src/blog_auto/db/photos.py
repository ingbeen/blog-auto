import sqlite3
from dataclasses import dataclass

RESULT_OK = "OK"
RESULT_LIMIT = "LIMIT"
RESULT_CAPACITY = "CAPACITY"
RESULT_AUTH = "AUTH"
RESULT_FAILED = "FAILED"
RESULT_MANUAL = "MANUAL"


@dataclass(frozen=True)
class PhotoCallRecord:
    post_id: int | None
    account: str
    model: str
    width: int | None
    height: int | None
    steps: int | None
    seed: int | None
    http_status: int | None
    error_codes: str | None
    neurons: float | None
    elapsed_seconds: float | None
    result: str
    usage_day: str
    created_at: str


def record_photo_call(connection: sqlite3.Connection, run_id: int | None, record: PhotoCallRecord) -> None:
    connection.execute(
        "INSERT INTO photo_calls (RUN_ID, POST_ID, ACCOUNT, MODEL, WIDTH, HEIGHT, STEPS, SEED, HTTP_STATUS,"
        " ERROR_CODES, NEURONS, ELAPSED_SECONDS, RESULT, USAGE_DAY, CREATED_AT)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            record.post_id,
            record.account,
            record.model,
            record.width,
            record.height,
            record.steps,
            record.seed,
            record.http_status,
            record.error_codes,
            record.neurons,
            record.elapsed_seconds,
            record.result,
            record.usage_day,
            record.created_at,
        ),
    )


def neurons_used(connection: sqlite3.Connection, account: str, usage_day: str) -> float:
    row = connection.execute(
        "SELECT COALESCE(SUM(NEURONS), 0) FROM photo_calls WHERE ACCOUNT = ? AND USAGE_DAY = ?", (account, usage_day)
    ).fetchone()
    return float(row[0])
