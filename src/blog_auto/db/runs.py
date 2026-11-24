"""실행 기록(`runs`)과 외부 API 호출 기록(`api_calls`) — 호출 상한은 이 기록으로 센다 (D76 · D78)."""

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Literal

# 실행 종류 — 사람이 돌렸는지 launchd 가 돌렸는지 (runs.TRIGGER_TYPE)
Trigger = Literal["MANUAL", "SCHEDULE"]


def start_run(
    connection: sqlite3.Connection,
    *,
    run_key: str,
    command: str,
    trigger_type: Trigger,
    started_at: str,
) -> int:
    cursor = connection.execute(
        "INSERT INTO runs (RUN_KEY, COMMAND, TRIGGER_TYPE, STARTED_AT, CLI_VERSION) VALUES (?, ?, ?, ?, ?)",
        (run_key, command, trigger_type, started_at, _cli_version()),
    )
    if cursor.lastrowid is None:
        raise RuntimeError(f"내부 불변조건 위반: runs INSERT 뒤 lastrowid 가 없음 (run_key={run_key})")
    return cursor.lastrowid


def _cli_version() -> str | None:
    try:
        return version("blog-auto")
    except PackageNotFoundError:
        return None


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
    post_id: int | None  # None = 글과 무관한 호출 (수집 · 선정)
    session_id: str
    model: str
    effort: str
    cost_usd: float | None
    input_tokens: int | None
    output_tokens: int | None
    cache_creation_tokens: int | None
    cache_read_tokens: int | None
    elapsed_seconds: float
    # 호출 도중 받은 계정 전체 한도 사용률 (0 ~ 1). None = 받지 못함 (DESIGN §4.2)
    five_hour_utilization: float | None
    seven_day_utilization: float | None
    failure_kind: str | None  # None = 성공
    raw_path: str | None
    created_at: str
    account: str | None = None  # 부른 Claude 계정 이름 — None = 모름 (D140)


def record_agent_call(connection: sqlite3.Connection, run_id: int | None, record: AgentCallRecord) -> None:
    connection.execute(
        "INSERT INTO agent_calls (RUN_ID, POST_ID, STEP, SESSION_ID, MODEL, EFFORT, COST_USD, INPUT_TOKENS,"
        " OUTPUT_TOKENS, CACHE_CREATION_TOKENS, CACHE_READ_TOKENS, ELAPSED_SECONDS, FIVE_HOUR_UTILIZATION,"
        " SEVEN_DAY_UTILIZATION, FAILURE_KIND, RAW_PATH, CREATED_AT, ACCOUNT)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            record.post_id,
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
            record.five_hour_utilization,
            record.seven_day_utilization,
            record.failure_kind,
            record.raw_path,
            record.created_at,
            record.account,
        ),
    )


def count_api_calls(connection: sqlite3.Connection, api: str, since: str) -> int:
    # 결과와 상관없이 시도마다 셈 — 콘솔이 거절된 호출도 세는지 알 수 없어 보수적으로
    row = connection.execute("SELECT COUNT(*) FROM api_calls WHERE API = ? AND CALLED_AT >= ?", (api, since)).fetchone()
    return int(row[0])


@dataclass(frozen=True)
class AgentCallUsage:
    post_id: int | None
    step: str
    model: str | None
    effort: str | None
    cost_usd: float | None
    elapsed_seconds: float | None
    five_hour_utilization: float | None
    seven_day_utilization: float | None
    failure_kind: str | None
    account: str | None = None


def run_agent_calls(connection: sqlite3.Connection, run_id: int) -> list[AgentCallUsage]:
    """실행 하나의 에이전트 호출 — 부른 순서대로."""
    rows = connection.execute(
        "SELECT POST_ID, STEP, MODEL, EFFORT, COST_USD, ELAPSED_SECONDS, FIVE_HOUR_UTILIZATION, SEVEN_DAY_UTILIZATION,"
        " FAILURE_KIND, ACCOUNT FROM agent_calls WHERE RUN_ID = ? ORDER BY ID",
        (run_id,),
    ).fetchall()
    return [
        AgentCallUsage(
            post_id=row["POST_ID"],
            step=row["STEP"],
            model=row["MODEL"],
            effort=row["EFFORT"],
            cost_usd=row["COST_USD"],
            elapsed_seconds=row["ELAPSED_SECONDS"],
            five_hour_utilization=row["FIVE_HOUR_UTILIZATION"],
            seven_day_utilization=row["SEVEN_DAY_UTILIZATION"],
            failure_kind=row["FAILURE_KIND"],
            account=row["ACCOUNT"],
        )
        for row in rows
    ]
