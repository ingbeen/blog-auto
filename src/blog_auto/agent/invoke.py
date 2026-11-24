"""`claude -p` 호출 계층 (DESIGN §4.1 · §4.2) — 단계 이름을 모르고, 단계별 값은 부르는 쪽이 넘긴다."""

import json
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from blog_auto.agent.billing_guard import ensure_no_api_key
from blog_auto.agent.failures import FailureKind, classify_agent_failure
from blog_auto.clock import KST
from blog_auto.config import AgentConfig, StepConfig
from blog_auto.fileio import write_text_atomic
from blog_auto.masking import mask_secrets

# claude 가 부르는 시스템 명령(git 등)만 — 사용자 셸의 PATH 를 물려주지 않음
SYSTEM_PATH_DIRS = ("/usr/bin", "/bin")
FIXED_ENV = {
    "TZ": "Asia/Seoul",
    "LANG": "ko_KR.UTF-8",
    "DISABLE_AUTOUPDATER": "1",
    # 위쪽 폴더의 CLAUDE.md(전역 · 저장소)가 CLAUDE_CONFIG_DIR 격리와 무관하게 실림 — P1 실측
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    # 저장소의 git 상태 스냅숏이 컨텍스트에 실리지 않게
    "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS": "1",
    "DISABLE_TELEMETRY": "1",
}


@dataclass(frozen=True)
class AgentRequest:
    prompt: str
    step: StepConfig
    session_id: uuid.UUID
    raw_path: Path


@dataclass(frozen=True)
class RateLimit:
    """호출 도중 마지막으로 받은 계정 전체 한도 사용률 (0 ~ 1).

    호출 도중에 와서 그 호출이 쓴 양은 다음 호출의 값에 드러난다 (P11 실측). None = 값을 읽지 못함.
    """

    five_hour_utilization: float | None
    seven_day_utilization: float | None
    five_hour_resets_at: datetime | None = None  # 그 창이 다시 차는 시각 (KST)
    seven_day_resets_at: datetime | None = None
    status: str | None = None  # allowed · allowed_warning · rejected — rejected 면 지금 호출이 거부된다


@dataclass(frozen=True)
class AgentResult[T: BaseModel]:
    session_id: uuid.UUID
    output: T | None
    failure: FailureKind | None
    detail: str
    total_cost_usd: float | None
    usage: Mapping[str, Any]
    # 모델별 사용량 — 예산 초과 응답은 usage 가 0 이고 실제 양은 여기에만 있음 (P3 실측)
    model_usage: Mapping[str, Any]
    rate_limit: RateLimit | None
    raw_path: Path


@dataclass(frozen=True)
class RunOutput:
    returncode: int | None  # 시간 초과로 끊었으면 None
    stdout: str
    stderr: str


class Runner(Protocol):
    def __call__(
        self, args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int
    ) -> RunOutput: ...


@dataclass(frozen=True)
class ParsedResponse:
    envelope: Mapping[str, Any] | None
    payload: dict[str, Any] | None
    is_error: bool
    total_cost_usd: float | None
    usage: Mapping[str, Any]
    model_usage: Mapping[str, Any]
    rate_limit: RateLimit | None


_NO_RESPONSE = ParsedResponse(
    envelope=None, payload=None, is_error=False, total_cost_usd=None, usage={}, model_usage={}, rate_limit=None
)


def build_args(
    agent: AgentConfig,
    step: StepConfig,
    *,
    claude_path: Path,
    schema: Mapping[str, Any],
    session_id: uuid.UUID,
) -> list[str]:
    tools = ",".join(step.tools)
    args = [
        str(claude_path),
        "-p",
        # 한도 사용률(rate_limit_event)은 stream-json 에만 옴 — json 출력에는 없음 (P11 실측)
        "--output-format",
        "stream-json",
        # -p 에서 stream-json 은 --verbose 없이 거부됨 (CLI 오류 실측)
        "--verbose",
        "--json-schema",
        json.dumps(schema, ensure_ascii=False),
        "--model",
        step.model,
        "--effort",
        step.effort,
        "--session-id",
        str(session_id),
        "--tools",
        tools,
        "--strict-mcp-config",
        # local 제외 — 개발 세션이 저장소 루트에 만드는 .claude/settings.local.json 을 읽지 않게 (P1 실측)
        "--setting-sources",
        "user,project",
        "--permission-prompts",
        "none",
        "--max-budget-usd",
        str(step.budget_usd),
        "--max-turns",
        str(step.max_turns),
        # 덧붙임 — 바꿔 쓰면 CLI 기본 프롬프트의 도구 안내까지 빠진다
        "--append-system-prompt-file",
        str(agent.system_prompt_file),
    ]
    if step.tools:
        # 묻지 않고 쓰게 허용 — --permission-prompts none 이라 허용 목록 밖의 도구는 거부됨
        args += ["--allowedTools", tools]
    return args


@dataclass(frozen=True)
class Launch:
    claude_path: Path
    token: str
    env: dict[str, str]


@dataclass(frozen=True)
class LaunchProblem:
    failure: FailureKind
    detail: str
    token: str | None = None


def prepare_launch(agent: AgentConfig, environ: Mapping[str, str]) -> Launch | LaunchProblem:
    try:
        # 호출할 때마다 읽음 — 키 파일만 바꾸면 다음 호출부터 새 토큰
        token = agent.token_file.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as exc:
        return LaunchProblem(
            FailureKind.AUTH,
            f"키 파일을 읽지 못했습니다: {agent.token_file} ({exc}) → scripts/save-claude-token.sh 로 다시 저장하세요",
        )
    if not token:
        return LaunchProblem(
            FailureKind.AUTH,
            f"키 파일이 비어 있습니다: {agent.token_file} → scripts/save-claude-token.sh 로 다시 저장하세요",
        )
    found = shutil.which(Path(agent.claude_bin).expanduser(), path=environ.get("PATH", ""))
    if found is None:
        return LaunchProblem(
            FailureKind.OTHER,
            f"'{agent.claude_bin}' 를 PATH 에서 찾지 못했습니다 "
            "→ config.toml 의 [agent] claude_bin 이나 실행 환경의 PATH 를 확인하세요",
            token=token,
        )
    claude_path = Path(found)
    # HOME 은 설정의 `~` 를 펼친 값과 같게 — 이 프로세스의 홈
    env = build_env(claude_path=claude_path, home=Path.home(), config_dir=agent.config_dir, token=token)
    return Launch(claude_path=claude_path, token=token, env=env)


def build_env(*, claude_path: Path, home: Path, config_dir: Path, token: str) -> dict[str, str]:
    return {
        "PATH": ":".join((str(claude_path.parent), *SYSTEM_PATH_DIRS)),
        "HOME": str(home),
        "CLAUDE_CONFIG_DIR": str(config_dir),
        "CLAUDE_CODE_OAUTH_TOKEN": token,
        **FIXED_ENV,
    }


def parse_response(stdout: str) -> ParsedResponse:
    rate_limit = _find_rate_limit(stdout)
    envelope = _find_envelope(stdout)
    if envelope is None:
        return replace(_NO_RESPONSE, rate_limit=rate_limit)
    cost = envelope.get("total_cost_usd")
    usage = envelope.get("usage")
    model_usage = envelope.get("modelUsage")
    return ParsedResponse(
        envelope=envelope,
        payload=_find_payload(envelope),
        is_error=envelope.get("is_error") is True,
        total_cost_usd=float(cost) if isinstance(cost, int | float) and not isinstance(cost, bool) else None,
        usage=usage if isinstance(usage, dict) else {},
        model_usage=model_usage if isinstance(model_usage, dict) else {},
        rate_limit=rate_limit,
    )


def run_subprocess(
    args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int
) -> RunOutput:
    try:
        completed = subprocess.run(
            list(args),
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=dict(env),
            cwd=cwd,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        # 시간 초과 때 모인 출력은 text=True 여도 bytes 로 옴 (subprocess 문서)
        return RunOutput(returncode=None, stdout=_decode(exc.stdout), stderr=_decode(exc.stderr))
    return RunOutput(returncode=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)


def invoke[T: BaseModel](
    request: AgentRequest,
    output_model: type[T],
    *,
    agent: AgentConfig,
    environ: Mapping[str, str],
    known_secrets: Iterable[str] = (),
    runner: Runner = run_subprocess,
) -> AgentResult[T]:
    ensure_no_api_key(environ)
    attempt = _attempt(request, output_model, agent=agent, environ=environ, runner=runner)
    secrets = [*known_secrets, *([attempt.token] if attempt.token else [])]
    _write_raw_record(request, attempt, secrets)
    return AgentResult(
        session_id=request.session_id,
        output=attempt.output,
        failure=attempt.failure,
        detail=mask_secrets(attempt.detail, secrets),
        total_cost_usd=attempt.parsed.total_cost_usd,
        usage=attempt.parsed.usage,
        model_usage=attempt.parsed.model_usage,
        rate_limit=attempt.parsed.rate_limit,
        raw_path=request.raw_path,
    )


@dataclass(frozen=True)
class _Attempt[T: BaseModel]:
    output: T | None = None
    failure: FailureKind | None = None
    detail: str = ""
    token: str | None = None
    args: list[str] | None = None
    run: RunOutput | None = None
    duration_seconds: float | None = None
    parsed: ParsedResponse = field(default=_NO_RESPONSE)


def _attempt[T: BaseModel](
    request: AgentRequest,
    output_model: type[T],
    *,
    agent: AgentConfig,
    environ: Mapping[str, str],
    runner: Runner,
) -> _Attempt[T]:
    launch = prepare_launch(agent, environ)
    if isinstance(launch, LaunchProblem):
        return _Attempt(failure=launch.failure, detail=launch.detail, token=launch.token)
    token = launch.token
    args = build_args(
        agent,
        request.step,
        claude_path=launch.claude_path,
        schema=output_model.model_json_schema(),
        session_id=request.session_id,
    )
    started = time.monotonic()
    try:
        run = runner(args, env=launch.env, stdin=request.prompt, cwd=agent.cwd, timeout_seconds=agent.timeout_seconds)
    except OSError as exc:
        return _Attempt(
            failure=FailureKind.OTHER, token=token, args=args, detail=f"claude 를 실행하지 못했습니다: {exc}"
        )
    parsed = parse_response(run.stdout)
    ran: _Attempt[T] = _Attempt(
        token=token, args=args, run=run, duration_seconds=time.monotonic() - started, parsed=parsed
    )
    if run.returncode is None:
        return replace(ran, failure=FailureKind.OTHER, detail=f"시간 초과({agent.timeout_seconds}초)로 끊었습니다")
    if run.returncode != 0 or parsed.is_error or parsed.envelope is None:
        return replace(
            ran, failure=classify_agent_failure([run.stdout, run.stderr]), detail=_describe_failure(run, parsed)
        )
    if parsed.payload is None:
        return replace(ran, failure=FailureKind.OTHER, detail="응답에서 JSON 객체를 찾지 못했습니다")
    try:
        output = output_model.model_validate(parsed.payload)
    except ValidationError as exc:
        return replace(ran, failure=FailureKind.OTHER, detail=f"응답이 스키마와 맞지 않습니다 — {_describe(exc)}")
    return replace(ran, output=output)


def _find_envelope(stdout: str) -> dict[str, Any] | None:
    # 통째로 → 줄 단위(뒤에서부터) — 경고 줄이 섞이거나 메시지가 줄마다 와도 결과 메시지를 찾게
    for text in (stdout, *reversed(stdout.splitlines())):
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and value.get("type", "result") == "result":
            return value
        if isinstance(value, list):
            results = [item for item in value if isinstance(item, dict) and item.get("type") == "result"]
            if results:
                return results[-1]
    return None


def json_lines(text: str) -> list[dict[str, Any]]:
    """줄마다 JSON 객체로 읽히는 것만 — 경고 줄 · 깨진 줄은 건너뛴다."""
    messages: list[dict[str, Any]] = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            messages.append(value)
    return messages


def _find_rate_limit(stdout: str) -> RateLimit | None:
    info: Mapping[str, Any] | None = None
    for message in json_lines(stdout):
        if message.get("type") == "rate_limit_event":
            candidate = message.get("rate_limit_info")
            if isinstance(candidate, dict):
                info = candidate
    if info is None:
        return None
    windows = info.get("unifiedWindows")
    windows = windows if isinstance(windows, dict) else {}
    status = info.get("status")
    return RateLimit(
        five_hour_utilization=_utilization(windows, "five_hour"),
        seven_day_utilization=_utilization(windows, "seven_day"),
        five_hour_resets_at=_resets_at(windows, "five_hour"),
        seven_day_resets_at=_resets_at(windows, "seven_day"),
        status=status if isinstance(status, str) else None,
    )


def _utilization(windows: Mapping[str, Any], name: str) -> float | None:
    value = _window_number(windows, name, "utilization")
    return None if value is None else float(value)


def _resets_at(windows: Mapping[str, Any], name: str) -> datetime | None:
    # resetsAt 은 유닉스 초 ([실측] 2026-11-20 rate_limit_info.unifiedWindows)
    value = _window_number(windows, name, "resetsAt")
    return None if value is None else datetime.fromtimestamp(value, KST)


def _window_number(windows: Mapping[str, Any], name: str, key: str) -> int | float | None:
    window = windows.get(name)
    value = window.get(key) if isinstance(window, dict) else None
    return value if isinstance(value, int | float) and not isinstance(value, bool) else None


def _find_payload(envelope: Mapping[str, Any]) -> dict[str, Any] | None:
    structured = envelope.get("structured_output")
    if isinstance(structured, dict):
        return structured
    for text in (structured, envelope.get("result")):
        if isinstance(text, str) and (payload := _cut_outer_object(text)) is not None:
            return payload
    return None


def _cut_outer_object(text: str) -> dict[str, Any] | None:
    # 처음 { 부터 마지막 } 까지 — 코드펜스 · 앞뒤 군말을 버림
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        return None
    try:
        value = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _describe_failure(run: RunOutput, parsed: ParsedResponse) -> str:
    parts = [f"종료 코드 {run.returncode}"]
    if parsed.envelope is not None:
        parts += [
            value for key in ("subtype", "result") if isinstance(value := parsed.envelope.get(key), str) and value
        ]
    elif run.stdout.strip():
        parts.append(run.stdout.strip())
    if run.stderr.strip():
        parts.append(run.stderr.strip())
    return "claude 가 실패를 알렸습니다 — " + " · ".join(parts)


def _describe(exc: ValidationError) -> str:
    errors = exc.errors(include_url=False, include_input=False)
    return "; ".join(f"{'.'.join(str(part) for part in error['loc']) or '전체'}: {error['msg']}" for error in errors)


def _write_raw_record(request: AgentRequest, attempt: _Attempt[Any], secrets: Sequence[str]) -> None:
    def mask(text: str) -> str:
        return mask_secrets(text, secrets)

    run = attempt.run
    record = {
        "session_id": str(request.session_id),
        "prompt": mask(request.prompt),
        "args": None if attempt.args is None else [mask(arg) for arg in attempt.args],
        "returncode": None if run is None else run.returncode,
        "timed_out": run is not None and run.returncode is None,
        "duration_seconds": attempt.duration_seconds,
        "stdout": None if run is None else mask(run.stdout),
        "stderr": None if run is None else mask(run.stderr),
        "failure": attempt.failure,
        "detail": mask(attempt.detail),
    }
    write_text_atomic(request.raw_path, json.dumps(record, ensure_ascii=False, indent=2) + "\n")


def _decode(output: bytes | str | None) -> str:
    if output is None:
        return ""
    return output.decode("utf-8", errors="replace") if isinstance(output, bytes) else output
