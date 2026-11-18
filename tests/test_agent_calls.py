"""단계 호출 기록 — 호출마다 agent_calls 한 행 · 원문 파일 · 한도 사용률이 남는다 (DESIGN §4.2 · §4.5)."""

import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from blog_auto.agent.calls import AgentCaller, AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.invoke import RunOutput
from blog_auto.clock import KST
from blog_auto.config import AgentConfig, load_settings
from blog_auto.db.connection import connect

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 11, 18, 0, 10, tzinfo=KST)


class Ack(BaseModel):
    ok: bool


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


@pytest.fixture
def agent(write_config: WriteConfig, tmp_path: Path) -> AgentConfig:
    token_file = tmp_path / "token"
    token_file.write_text("sk-ant-oat01-test-token-value\n", encoding="utf-8")
    settings = load_settings(
        write_config(
            {
                'token_file = "~/.blog-auto/keys/claude-oauth-token"': f'token_file = "{token_file}"',
                'claude_bin = "claude"': 'claude_bin = "sh"',
            }
        ),
        tmp_path / ".env",
    )
    return settings.agent


def _caller(agent: AgentConfig, connection: sqlite3.Connection, runs_dir: Path, stdout: str) -> AgentCaller:
    def runner(
        args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int
    ) -> RunOutput:
        return RunOutput(returncode=0, stdout=stdout, stderr="")

    return AgentCaller(
        agent=agent,
        connection=connection,
        run_id=None,
        runs_dir=runs_dir,
        environ={"PATH": "/bin:/usr/bin"},
        known_secrets=(),
        now=lambda: NOW,
        runner=runner,
    )


def _stream(*messages: dict[str, Any]) -> str:
    return "\n".join(json.dumps(message, ensure_ascii=False) for message in messages) + "\n"


def _rate_limit_event(five_hour: float, seven_day: float) -> dict[str, Any]:
    windows = {"five_hour": {"utilization": five_hour}, "seven_day": {"utilization": seven_day}}
    return {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": windows}}


def test_call_records_row_raw_file_and_rate_limit(
    agent: AgentConfig, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    """호출 하나에 agent_calls 한 행 — 원문은 부른 쪽이 정한 폴더에, 경로는 runs/ 기준, 사용률도 함께.

    Given: 사용률 이벤트(5시간 0.21 · 7일 0.44)와 정상 결과가 오는 stream-json, 글 폴더의 raw/ 를 원문 폴더로
    When: 단계를 부르면
    Then: 응답 모델 · 세션 ID 를 돌려주고, 행에 글 ID, RAW_PATH 가 runs/ 기준 상대 경로로 그 폴더 안,
          사용률 두 칸이 이벤트 값
    """
    runs_dir = tmp_path / "runs"
    raw_dir = runs_dir / "20261118-0010-test" / "post-01-k7" / "raw"
    stdout = _stream(
        _rate_limit_event(0.21, 0.44),
        {"type": "result", "is_error": False, "structured_output": {"ok": True}, "total_cost_usd": 0.05},
    )
    caller = _caller(agent, connection, runs_dir, stdout)

    output, session_id = caller.call("WRITE", agent.steps.write, "프롬프트", Ack, raw_dir=raw_dir, post_id=7)

    row = connection.execute(
        "SELECT STEP, POST_ID, SESSION_ID, RAW_PATH, FIVE_HOUR_UTILIZATION, SEVEN_DAY_UTILIZATION FROM agent_calls"
    ).fetchone()
    assert output == Ack(ok=True)
    assert (row["STEP"], row["POST_ID"]) == ("WRITE", 7)
    assert row["SESSION_ID"] == session_id
    assert row["RAW_PATH"] == f"20261118-0010-test/post-01-k7/raw/write-{session_id}.json"
    assert (runs_dir / row["RAW_PATH"]).is_file()
    assert (row["FIVE_HOUR_UTILIZATION"], row["SEVEN_DAY_UTILIZATION"]) == (
        pytest.approx(0.21),
        pytest.approx(0.44),
    )


def test_missing_rate_limit_is_null(agent: AgentConfig, connection: sqlite3.Connection, tmp_path: Path) -> None:
    """경계: 사용률 이벤트가 없으면 두 칸은 NULL — 0 으로 지어 넣지 않는다.

    Given: 사용률 이벤트 없이 결과만 오는 응답
    When: 단계를 부르면
    Then: 사용률 두 칸이 NULL
    """
    runs_dir = tmp_path / "runs"
    stdout = _stream({"type": "result", "is_error": False, "structured_output": {"ok": True}})
    caller = _caller(agent, connection, runs_dir, stdout)

    caller.call("SELECT", agent.steps.select, "프롬프트", Ack, raw_dir=runs_dir / "run" / "raw" / "agent")

    row = connection.execute("SELECT FIVE_HOUR_UTILIZATION, SEVEN_DAY_UTILIZATION FROM agent_calls").fetchone()
    assert (row[0], row[1]) == (None, None)


def test_failed_call_is_recorded_then_raised(
    agent: AgentConfig, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    """실패한 호출도 행을 남긴 뒤 AgentStepError 로 올린다 — 쓴 양과 갈래를 잃지 않게.

    Given: 사용률 이벤트 뒤 사용 한도 실패가 오는 응답
    When: 단계를 부르면
    Then: AgentStepError(limit) 이고, 행의 FAILURE_KIND 는 limit · 사용률은 이벤트 값
    """
    runs_dir = tmp_path / "runs"
    stdout = _stream(
        _rate_limit_event(0.97, 0.6),
        {"type": "result", "is_error": True, "result": "You've hit your session limit"},
    )
    caller = _caller(agent, connection, runs_dir, stdout)

    with pytest.raises(AgentStepError) as excinfo:
        caller.call("RESEARCH", agent.steps.research, "프롬프트", Ack, raw_dir=runs_dir / "run" / "raw")

    row = connection.execute("SELECT FAILURE_KIND, FIVE_HOUR_UTILIZATION FROM agent_calls").fetchone()
    assert excinfo.value.kind is FailureKind.LIMIT
    assert (row["FAILURE_KIND"], row["FIVE_HOUR_UTILIZATION"]) == ("limit", pytest.approx(0.97))


def test_raw_dir_outside_runs_is_refused_before_calling(
    agent: AgentConfig, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    """원문 폴더가 runs/ 밖이면 claude 를 부르기 전에 거부한다 — 부른 뒤에 알면 쓴 양의 기록을 잃는다.

    Given: runs/ 밖의 원문 폴더
    When: 단계를 부르면
    Then: ValueError, claude 는 한 번도 실행되지 않았고 원문 파일도 없다
    """
    runs_dir = tmp_path / "runs"
    launched: list[Sequence[str]] = []

    def runner(
        args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int
    ) -> RunOutput:
        launched.append(args)
        return RunOutput(returncode=0, stdout=_stream({"type": "result", "structured_output": {"ok": True}}), stderr="")

    caller = AgentCaller(
        agent=agent,
        connection=connection,
        run_id=None,
        runs_dir=runs_dir,
        environ={"PATH": "/bin:/usr/bin"},
        known_secrets=(),
        now=lambda: NOW,
        runner=runner,
    )

    with pytest.raises(ValueError, match="runs 폴더"):
        caller.call("WRITE", agent.steps.write, "프롬프트", Ack, raw_dir=tmp_path / "elsewhere")

    assert launched == []
    assert not (tmp_path / "elsewhere").exists()
