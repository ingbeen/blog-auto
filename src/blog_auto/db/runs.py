"""실행 기록(`runs`)과 외부 API 호출 기록(`api_calls`) — 호출 상한은 이 기록으로 센다 (D76 · D78)."""

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


def start_run(
    connection: sqlite3.Connection,
    *,
    run_key: str,
    command: str,
    trigger_type: str,
    started_at: str,
    cli_version: str | None,
) -> int:
    cursor = connection.execute(
        "INSERT INTO runs (RUN_KEY, COMMAND, TRIGGER_TYPE, STARTED_AT, CLI_VERSION) VALUES (?, ?, ?, ?, ?)",
        (run_key, command, trigger_type, started_at, cli_version),
    )
    if cursor.lastrowid is None:
        raise RuntimeError(f"내부 불변조건 위반: runs INSERT 뒤 lastrowid 가 없음 (run_key={run_key})")
    return cursor.lastrowid


def finish_run(
    connection: sqlite3.Connection,
    run_id: int,
    *,
    finished_at: str,
    exit_code: int,
    summary: Mapping[str, Any],
) -> None:
    connection.execute(
        "UPDATE runs SET FINISHED_AT = ?, EXIT_CODE = ?, SUMMARY_JSON = ? WHERE ID = ?",
        (finished_at, exit_code, json.dumps(summary, ensure_ascii=False, default=str), run_id),
    )


@dataclass(frozen=True)
class ApiCallRecord:
    api: str
    endpoint: str
    called_at: str
    elapsed_ms: int | None
    http_status: int | None  # None = 응답을 받지 못함 (네트워크 오류)
    result: str
    raw_path: str | None


def record_api_call(connection: sqlite3.Connection, run_id: int | None, record: ApiCallRecord) -> None:
    connection.execute(
        "INSERT INTO api_calls (RUN_ID, API, ENDPOINT, CALLED_AT, ELAPSED_MS, HTTP_STATUS, RESULT, RAW_PATH)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            record.api,
            record.endpoint,
            record.called_at,
            record.elapsed_ms,
            record.http_status,
            record.result,
            record.raw_path,
        ),
    )


@dataclass(frozen=True)
class AgentCallRecord:
    step: str
    session_id: str
    model: str
    effort: str
    cost_usd: float | None
    input_tokens: int | None
    output_tokens: int | None
    cache_creation_tokens: int | None
    cache_read_tokens: int | None
    elapsed_seconds: float
    failure_kind: str | None  # None = 성공
    raw_path: str | None
    created_at: str


def record_agent_call(connection: sqlite3.Connection, run_id: int | None, record: AgentCallRecord) -> None:
    connection.execute(
        "INSERT INTO agent_calls (RUN_ID, STEP, SESSION_ID, MODEL, EFFORT, COST_USD, INPUT_TOKENS, OUTPUT_TOKENS,"
        " CACHE_CREATION_TOKENS, CACHE_READ_TOKENS, ELAPSED_SECONDS, FAILURE_KIND, RAW_PATH, CREATED_AT)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            record.step,
            record.session_id,
            record.model,
            record.effort,
            record.cost_usd,
            record.input_tokens,
            record.output_tokens,
            record.cache_creation_tokens,
            record.cache_read_tokens,
            record.elapsed_seconds,
            record.failure_kind,
            record.raw_path,
            record.created_at,
        ),
    )


def count_api_calls(connection: sqlite3.Connection, api: str, since: str) -> int:
    # 결과와 상관없이 시도마다 셈 — 콘솔이 거절된 호출도 세는지 알 수 없어 보수적으로
    row = connection.execute("SELECT COUNT(*) FROM api_calls WHERE API = ? AND CALLED_AT >= ?", (api, since)).fetchone()
    return int(row[0])
