"""Claude 인증 · 격리 점검 (DESIGN §4.3) — auth status 와 짧은 실제 호출 1번. `blog doctor` 가 쓴다.

auth status 는 토큰이 맞는지 검사하지 않고, 틀린 토큰에도 system/init 은 나온다 (P1 실측).
그래서 응답까지 받아 본다.
"""

import json
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from blog_auto.agent.billing_guard import ensure_no_api_key
from blog_auto.agent.failures import FailureKind, classify_agent_failure
from blog_auto.agent.invoke import (
    LaunchProblem,
    RateLimit,
    Runner,
    RunOutput,
    build_args,
    parse_response,
    prepare_launch,
    run_subprocess,
)
from blog_auto.config import AgentConfig, StepConfig
from blog_auto.masking import mask_secrets

PROBE_PROMPT = "ok 는 true 로 답하라."
PROBE_TIMEOUT_SECONDS = 120
EXPECTED_AUTH_METHOD = "oauth_token"
# --json-schema 를 주면 CLI 가 더하는 도구 — CLI 2.1.280 실측
STRUCTURED_OUTPUT_TOOL = "StructuredOutput"


class ProbeAck(BaseModel):
    ok: bool


@dataclass(frozen=True)
class ProbeReport:
    problems: tuple[str, ...]
    total_cost_usd: float | None
    rate_limit: RateLimit | None = None  # 계정 전체 한도 사용률 — 호출이 거부돼도 온다 ([실측] 2026-11-22)


def probe_isolation(
    agent: AgentConfig,
    *,
    environ: Mapping[str, str],
    known_secrets: Iterable[str] = (),
    runner: Runner = run_subprocess,
) -> ProbeReport:
    ensure_no_api_key(environ)
    launch = prepare_launch(agent, environ)
    if isinstance(launch, LaunchProblem):
        secrets = [*known_secrets, *([launch.token] if launch.token else [])]
        return ProbeReport(problems=(mask_secrets(launch.detail, secrets),), total_cost_usd=None)
    secrets = [*known_secrets, launch.token]
    step = agent.steps.select
    try:
        status = runner(
            [str(launch.claude_path), "auth", "status", "--json"],
            env=launch.env,
            stdin="",
            cwd=agent.cwd,
            timeout_seconds=PROBE_TIMEOUT_SECONDS,
        )
        args = build_args(
            agent,
            step,
            claude_path=launch.claude_path,
            schema=ProbeAck.model_json_schema(),
            session_id=uuid.uuid4(),
        )
        run = runner(args, env=launch.env, stdin=PROBE_PROMPT, cwd=agent.cwd, timeout_seconds=PROBE_TIMEOUT_SECONDS)
    except OSError as exc:
        return ProbeReport(
            problems=(mask_secrets(f"claude 를 실행하지 못했습니다: {exc}", secrets),), total_cost_usd=None
        )
    init = next((m for m in _json_lines(run.stdout) if m.get("type") == "system" and m.get("subtype") == "init"), None)
    parsed = parse_response(run.stdout)
    problems = [
        *_check_auth_status(status, agent),
        *_check_init(init, agent, step),
        *_check_result(parsed.envelope, run),
    ]
    return ProbeReport(
        problems=tuple(mask_secrets(problem, secrets) for problem in problems),
        total_cost_usd=parsed.total_cost_usd,
        rate_limit=parsed.rate_limit,
    )


def _check_auth_status(status: RunOutput, agent: AgentConfig) -> list[str]:
    try:
        value = json.loads(status.stdout)
    except json.JSONDecodeError:
        value = None
    if not isinstance(value, dict):
        return [f"claude auth status 응답을 읽지 못했습니다 (종료 코드 {status.returncode}): {status.stderr.strip()}"]
    problems: list[str] = []
    config_dir = value.get("configDirectory")
    if config_dir != str(agent.config_dir):
        problems.append(
            f"configDirectory 가 {config_dir} 입니다 (기대: {agent.config_dir}) → CLAUDE_CONFIG_DIR 격리 확인"
        )
    auth_method = value.get("authMethod")
    if auth_method != EXPECTED_AUTH_METHOD:
        problems.append(
            f"authMethod 가 {auth_method} 입니다 (기대: {EXPECTED_AUTH_METHOD}) → 키 파일 토큰으로 인증되지 않음"
        )
    return problems


def _check_init(init: Mapping[str, Any] | None, agent: AgentConfig, step: StepConfig) -> list[str]:
    if init is None:
        return ["system/init 을 받지 못했습니다 — 격리 상태를 확인할 수 없음"]
    problems: list[str] = []
    expected_tools = {STRUCTURED_OUTPUT_TOOL, *step.tools}
    tools = init.get("tools")
    if not isinstance(tools, list) or set(tools) != expected_tools:
        problems.append(f"도구가 기대와 다릅니다: {tools} (기대: {sorted(expected_tools)})")
    if mcp_servers := init.get("mcp_servers"):
        problems.append(f"MCP 서버가 붙었습니다: {_names(mcp_servers)}")
    if plugins := init.get("plugins"):
        problems.append(f"플러그인이 실렸습니다: {_names(plugins)}")
    if init.get("memory_paths"):
        problems.append("자동 메모리가 켜져 있습니다 (memory_paths) → CLAUDE_CODE_DISABLE_AUTO_MEMORY 확인")
    if init.get("cwd") != str(agent.cwd):
        problems.append(f"작업 폴더가 {init.get('cwd')} 입니다 (기대: {agent.cwd})")
    return problems


def _check_result(result: Mapping[str, Any] | None, run: RunOutput) -> list[str]:
    if result is None:
        return [f"응답 결과를 받지 못했습니다 (종료 코드 {run.returncode}): {run.stderr.strip()}"]
    if run.returncode == 0 and result.get("is_error") is not True:
        return []
    kind = classify_agent_failure([run.stdout, run.stderr])
    if kind is FailureKind.AUTH:
        return ["토큰이 거부됐습니다 → scripts/save-claude-token.sh 로 다시 저장하세요 (docs/SETUP.md §3)"]
    reason = result.get("result") or result.get("subtype")
    return [f"짧은 호출이 실패했습니다 ({kind}): {reason}"]


def _json_lines(text: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            messages.append(value)
    return messages


def _names(items: object) -> list[str]:
    if not isinstance(items, list):
        return [str(items)]
    return [str(item.get("name")) if isinstance(item, dict) else str(item) for item in items]
