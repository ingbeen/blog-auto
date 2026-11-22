"""`claude -p` 호출 계층 — 인자 · 환경 화이트리스트 · 관대한 파싱 · 실패 분류 · 원문 보존 (DESIGN §4.1 · §4.2 · §9)."""

import json
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import pytest
from pydantic import BaseModel

from blog_auto.agent.billing_guard import BillingGuardError
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.invoke import (
    AgentRequest,
    AgentResult,
    RateLimit,
    RunOutput,
    build_args,
    build_env,
    invoke,
    parse_response,
)
from blog_auto.clock import KST
from blog_auto.config import AgentConfig, StepConfig, load_settings

WriteConfig = Callable[[dict[str, str]], Path]

FAKE_TOKEN = "sk-ant-oat01-fake-token-for-tests"
KNOWN_SECRET = "telegram-secret-value-123"
PROMPT = "기준금리 정리 요청 — 표준 입력으로만 가야 한다"
SESSION_ID = uuid.UUID("4f1c2d3e-5a6b-4c8d-9e0f-112233445566")
# 끄는 스위치 — [실측] 2026-11-17 P1 에서 전역 · 저장소 CLAUDE.md · git 상태 · 자동 메모리가 실림
OFF_SWITCHES = {
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
    "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS",
    "DISABLE_TELEMETRY",
    "DISABLE_AUTOUPDATER",
}
WHITELIST = {"PATH", "HOME", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "TZ", "LANG", *OFF_SWITCHES}
USAGE = {
    "input_tokens": 12,
    "output_tokens": 345,
    "cache_creation_input_tokens": 6789,
    "cache_read_input_tokens": 1011,
}


class Answer(BaseModel):
    title: str
    count: int


# 녹화본(docs/POC.md P3 의 실제 응답)의 출력 모델 — PoC 모델과 같은 모양
FIXTURES = Path(__file__).parent / "fixtures" / "agent"


class RecordedItem(BaseModel):
    keyword: str
    topic: Literal["policy", "economy", "finance"]
    score: int
    note: str | None


class RecordedClassification(BaseModel):
    items: list[RecordedItem]
    summary: str


def _envelope(**fields: Any) -> dict[str, Any]:
    envelope: dict[str, Any] = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "",
        "session_id": str(SESSION_ID),
        "total_cost_usd": 0.0123,
        "usage": USAGE,
    }
    envelope.update(fields)
    return envelope


def _stdout(**fields: Any) -> str:
    return json.dumps(_envelope(**fields), ensure_ascii=False)


def _option(args: Sequence[str], flag: str) -> str:
    return args[args.index(flag) + 1]


@dataclass(frozen=True)
class Call:
    args: list[str]
    env: dict[str, str]
    stdin: str
    cwd: Path
    timeout_seconds: int


@dataclass
class FakeRunner:
    """claude 대신 정해 둔 출력을 돌려주고, 받은 인자 · 환경 · 입력을 기록한다."""

    output: RunOutput | Exception
    calls: list[Call] = field(default_factory=list)

    def __call__(
        self, args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int
    ) -> RunOutput:
        self.calls.append(Call(list(args), dict(env), stdin, cwd, timeout_seconds))
        if isinstance(self.output, Exception):
            raise self.output
        return self.output


def _ok_runner(**fields: Any) -> FakeRunner:
    return FakeRunner(RunOutput(returncode=0, stdout=_stdout(**fields), stderr=""))


@dataclass(frozen=True)
class Machine:
    """tmp_path 안에 꾸민 PC — HOME · 키 파일 · PATH 의 claude · 예시 설정."""

    home: Path
    bin_dir: Path
    agent: AgentConfig
    research: StepConfig
    select: StepConfig
    raw_path: Path
    environ: dict[str, str]

    @property
    def key_file(self) -> Path:
        return self.agent.token_file

    def request(self, step: StepConfig | None = None) -> AgentRequest:
        return AgentRequest(prompt=PROMPT, step=step or self.select, session_id=SESSION_ID, raw_path=self.raw_path)

    def invoke(
        self,
        runner: FakeRunner,
        *,
        environ: dict[str, str] | None = None,
        agent: AgentConfig | None = None,
        step: StepConfig | None = None,
    ) -> AgentResult[Answer]:
        return invoke(
            self.request(step),
            Answer,
            agent=agent or self.agent,
            environ=self.environ if environ is None else environ,
            known_secrets=[KNOWN_SECRET],
            runner=runner,
        )


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_config: WriteConfig) -> Machine:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    settings = load_settings(write_config({}), tmp_path / ".env")
    key_file = settings.agent.token_file
    key_file.parent.mkdir(parents=True)
    key_file.write_text(FAKE_TOKEN + "\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    claude = bin_dir / "claude"
    claude.write_text("", encoding="utf-8")
    claude.chmod(0o755)
    return Machine(
        home=home,
        bin_dir=bin_dir,
        agent=settings.agent,
        research=settings.agent.steps.research,
        select=settings.agent.steps.select,
        raw_path=tmp_path / "run" / "raw" / f"select-{SESSION_ID}.json",
        environ={"PATH": str(bin_dir), "HOME": str(home)},
    )


def _build_args(machine: Machine, step: StepConfig, agent: AgentConfig | None = None) -> list[str]:
    return build_args(
        agent or machine.agent,
        step,
        claude_path=machine.bin_dir / "claude",
        schema=Answer.model_json_schema(),
        session_id=SESSION_ID,
    )


# ---------------------------------------------------------------- 인자


def test_tool_step_gets_tools_and_allowed_tools(machine: Machine) -> None:
    """리서치처럼 도구가 있는 단계는 --tools 와 --allowedTools 에 같은 목록이 실린다.

    Given: 도구가 WebSearch · WebFetch 인 단계 설정
    When: 인자를 만들면
    Then: 두 플래그 모두 "WebSearch,WebFetch"
    """
    args = _build_args(machine, machine.research)

    assert _option(args, "--tools") == "WebSearch,WebFetch"
    assert _option(args, "--allowedTools") == "WebSearch,WebFetch"


def test_tool_less_step_disables_every_tool(machine: Machine) -> None:
    """경계: 도구 목록이 비면 --tools "" (모든 도구 끔) 이고 --allowedTools 는 없다.

    Given: 도구가 빈 단계 설정
    When: 인자를 만들면
    Then: --tools 값이 빈 문자열, --allowedTools 없음
    """
    args = _build_args(machine, machine.select)

    assert _option(args, "--tools") == ""
    assert "--allowedTools" not in args


def test_step_values_and_fixed_flags_are_passed(machine: Machine) -> None:
    """단계 설정의 모델 · effort · 예산 · 턴 상한과 세션 ID, 고정 플래그가 실린다.

    Given: 리서치 단계 설정과 미리 만든 세션 UUID
    When: 인자를 만들면
    Then: 값이 그대로 실리고, 출력은 stream-json(+ --verbose — CLI 가 -p 에서 이 조합을 요구, [실측] 2026-11-17)
          · MCP 는 지정한 것만 · 권한 질문은 아무도 받지 않음
          · local 설정(저장소 루트 .claude/settings.local.json 등)은 읽지 않음
    """
    step = machine.research

    args = _build_args(machine, step)

    assert args[:2] == [str(machine.bin_dir / "claude"), "-p"]
    assert _option(args, "--model") == step.model
    assert _option(args, "--effort") == step.effort
    assert float(_option(args, "--max-budget-usd")) == pytest.approx(step.budget_usd)
    assert int(_option(args, "--max-turns")) == step.max_turns
    assert _option(args, "--session-id") == str(SESSION_ID)
    # 한도 사용률(rate_limit_event)은 stream-json 에만 옴 (DESIGN §4.2)
    assert _option(args, "--output-format") == "stream-json"
    assert "--verbose" in args
    assert _option(args, "--permission-prompts") == "none"
    assert _option(args, "--setting-sources") == "user,project"
    assert "--strict-mcp-config" in args


@pytest.mark.parametrize(
    ("mode", "flag", "other_flag"),
    [
        ("append", "--append-system-prompt-file", "--system-prompt-file"),
        ("replace", "--system-prompt-file", "--append-system-prompt-file"),
    ],
)
def test_system_prompt_mode_picks_flag(machine: Machine, mode: str, flag: str, other_flag: str) -> None:
    """시스템 프롬프트 방식(append · replace)에 맞는 플래그 하나만 실린다.

    Given: system_prompt_mode 가 append 또는 replace 인 설정
    When: 인자를 만들면
    Then: 그 방식의 플래그에 시스템 프롬프트 파일 경로가 실리고, 다른 방식의 플래그는 없다
    """
    agent = machine.agent.model_copy(update={"system_prompt_mode": mode})

    args = _build_args(machine, machine.select, agent)

    assert _option(args, flag) == str(agent.system_prompt_file)
    assert other_flag not in args


def test_json_schema_comes_from_the_model(machine: Machine) -> None:
    """--json-schema 는 pydantic 모델에서 만든 스키마다 (손으로 쓴 스키마가 아니다).

    Given: 출력 모델 Answer
    When: 인자를 만들고 --json-schema 값을 다시 읽으면
    Then: 모델의 JSON 스키마와 같다
    """
    args = _build_args(machine, machine.select)

    assert json.loads(_option(args, "--json-schema")) == Answer.model_json_schema()


def test_prompt_goes_to_stdin_and_cwd_is_agent_folder(machine: Machine) -> None:
    """프롬프트는 인자가 아니라 표준 입력으로, 작업 폴더는 설정의 agent 폴더로 간다 (D24).

    Given: 프롬프트가 든 요청
    When: 호출하면
    Then: 표준 입력이 프롬프트이고 어느 인자에도 프롬프트가 없으며, cwd · 시간 상한이 설정값이다
    """
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    machine.invoke(runner)

    call = runner.calls[0]
    assert call.stdin == PROMPT
    assert all(PROMPT not in arg for arg in call.args)
    assert call.cwd == machine.agent.cwd
    assert call.timeout_seconds == machine.agent.timeout_seconds


# ---------------------------------------------------------------- 환경


def test_build_env_has_exactly_the_whitelist() -> None:
    """환경은 화이트리스트뿐이고, PATH 는 claude 가 있는 폴더로 시작하고, 끄는 스위치는 모두 켜져 있다.

    Given: claude 경로 · 홈 · Claude 전용 홈 · 토큰
    When: 환경을 만들면
    Then: 키가 정확히 화이트리스트이고 값이 그대로 실리며, 끄는 스위치는 전부 "1"
    """
    env = build_env(
        claude_path=Path("/opt/claude/bin/claude"),
        home=Path("/home/user"),
        config_dir=Path("/home/user/.blog-auto/claude-home"),
        token=FAKE_TOKEN,
    )

    assert set(env) == WHITELIST
    assert env["PATH"].split(":")[0] == "/opt/claude/bin"
    assert env["HOME"] == "/home/user"
    assert env["CLAUDE_CONFIG_DIR"] == "/home/user/.blog-auto/claude-home"
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == FAKE_TOKEN
    assert {name: env[name] for name in OFF_SWITCHES} == dict.fromkeys(OFF_SWITCHES, "1")


def test_parent_environment_does_not_leak(machine: Machine) -> None:
    """부모 환경의 다른 변수는 하나도 넘어가지 않는다 — 인증을 바꿀 수 있는 변수 포함.

    Given: API 인증 변수(ANTHROPIC_AUTH_TOKEN · ANTHROPIC_BASE_URL · CLAUDE_CODE_USE_BEDROCK) ·
           개발 세션 표시 · 다른 저장소 venv · 다른 비밀값이 든 부모 환경
    When: 호출하면
    Then: 넘긴 환경의 키는 정확히 화이트리스트이고, 토큰은 키 파일 값(줄바꿈 뗌)이다
    """
    polluted = {
        **machine.environ,
        "ANTHROPIC_AUTH_TOKEN": "sk-ant-not-allowed",
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
        "CLAUDE_CODE_USE_BEDROCK": "1",
        "CLAUDECODE": "1",
        "VIRTUAL_ENV": "/elsewhere/.venv",
        "TELEGRAM_BOT_TOKEN": KNOWN_SECRET,
    }
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    machine.invoke(runner, environ=polluted)

    env = runner.calls[0].env
    assert set(env) == WHITELIST
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == FAKE_TOKEN
    assert env["CLAUDE_CONFIG_DIR"] == str(machine.agent.config_dir)
    assert env["HOME"] == str(machine.home)
    assert env["PATH"].split(":")[0] == str(machine.bin_dir)


@pytest.mark.parametrize("value", ["", "sk-ant-api03-not-a-real-key"])
def test_api_key_in_environment_stops_before_running(machine: Machine, value: str) -> None:
    """ANTHROPIC_API_KEY 가 있으면(빈 값이어도) claude 를 실행하기 전에 거부한다 (D20).

    Given: ANTHROPIC_API_KEY 가 든 부모 환경
    When: 호출하면
    Then: BillingGuardError 이고 claude 는 한 번도 실행되지 않는다
    """
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    with pytest.raises(BillingGuardError):
        machine.invoke(runner, environ={**machine.environ, "ANTHROPIC_API_KEY": value})

    assert runner.calls == []


def test_token_is_read_from_key_file_on_every_call(machine: Machine) -> None:
    """토큰은 호출할 때마다 키 파일에서 읽는다 — 토큰을 바꾸면 다음 호출부터 새 값이다.

    Given: 첫 호출 뒤 키 파일을 다른 토큰으로 바꾼 상태
    When: 다시 호출하면
    Then: 두 번째 호출의 토큰이 새 값이다
    """
    runner = _ok_runner(structured_output={"title": "t", "count": 1})
    machine.invoke(runner)
    machine.key_file.write_text("sk-ant-oat01-rotated-token", encoding="utf-8")

    machine.invoke(runner)

    assert [call.env["CLAUDE_CODE_OAUTH_TOKEN"] for call in runner.calls] == [
        FAKE_TOKEN,
        "sk-ant-oat01-rotated-token",
    ]


@pytest.mark.parametrize("problem", ["missing", "blank"])
def test_unusable_key_file_is_auth_failure(machine: Machine, problem: str) -> None:
    """키 파일이 없거나 공백뿐이면 claude 를 실행하지 않고 auth 실패다 (전체 중단 갈래).

    Given: 키 파일이 없거나 줄바꿈만 든 상태
    When: 호출하면
    Then: auth 실패, claude 미실행
    """
    if problem == "missing":
        machine.key_file.unlink()
    else:
        machine.key_file.write_text("\n", encoding="utf-8")
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    result = machine.invoke(runner)

    assert result.failure is FailureKind.AUTH
    assert runner.calls == []


def test_claude_missing_from_path_is_other_failure(machine: Machine) -> None:
    """claude 를 PATH 에서 못 찾으면 실행하지 않고 other 실패다.

    Given: claude 가 없는 PATH
    When: 호출하면
    Then: other 실패, claude 미실행
    """
    (machine.bin_dir / "claude").unlink()
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    result = machine.invoke(runner)

    assert result.failure is FailureKind.OTHER
    assert runner.calls == []


# ---------------------------------------------------------------- 파싱


def test_structured_output_wins_over_result() -> None:
    """structured_output 이 있으면 result 의 JSON 보다 먼저 쓴다.

    Given: structured_output 과 result 에 서로 다른 객체
    When: 파싱하면
    Then: structured_output 쪽
    """
    stdout = _stdout(result='{"title": "result 쪽", "count": 1}', structured_output={"title": "구조화 쪽", "count": 2})

    parsed = parse_response(stdout)

    assert parsed.payload == {"title": "구조화 쪽", "count": 2}


@pytest.mark.parametrize(
    "result",
    [
        '```json\n{"title": "펜스", "count": 3}\n```',
        '정리했습니다.\n{"title": "펜스", "count": 3}\n이상입니다.',
    ],
    ids=["code_fence", "chatter"],
)
def test_outer_object_is_cut_from_result(result: str) -> None:
    """structured_output 이 없으면 result 에서 바깥 {…} 를 잘라 읽는다 — 코드펜스 · 앞뒤 군말.

    Given: 코드펜스나 군말로 감싼 JSON 이 든 result
    When: 파싱하면
    Then: 안쪽 객체
    """
    parsed = parse_response(_stdout(result=result))

    assert parsed.payload == {"title": "펜스", "count": 3}


@pytest.mark.parametrize("result", ["JSON 을 만들 수 없습니다", "{title: 따옴표 없음}", "[1, 2]"])
def test_result_without_object_gives_no_payload(result: str) -> None:
    """경계: result 에 읽을 수 있는 객체가 없으면 payload 가 없다.

    Given: 글뿐이거나 · 깨진 JSON 이거나 · 객체가 아닌 JSON 인 result
    When: 파싱하면
    Then: payload 가 None
    """
    parsed = parse_response(_stdout(result=result))

    assert parsed.payload is None


def test_message_array_uses_result_message() -> None:
    """stdout 이 메시지 배열이어도 type=result 메시지를 찾아 쓴다 (CLI 응답 모양이 바뀌어도 안 죽게).

    Given: system · assistant · result 메시지의 배열
    When: 파싱하면
    Then: result 메시지의 structured_output 과 usage
    """
    messages = [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": []}},
        _envelope(structured_output={"title": "배열", "count": 5}),
    ]

    parsed = parse_response(json.dumps(messages, ensure_ascii=False))

    assert parsed.payload == {"title": "배열", "count": 5}
    assert parsed.usage == USAGE


def test_noise_line_before_json_is_skipped() -> None:
    """JSON 앞에 경고 줄이 섞여도 결과 객체를 찾는다.

    Given: 경고 한 줄 뒤에 결과 JSON 이 오는 stdout
    When: 파싱하면
    Then: 결과 객체를 읽는다
    """
    stdout = "warning: something unrelated\n" + _stdout(structured_output={"title": "경고 뒤", "count": 6})

    parsed = parse_response(stdout)

    assert parsed.payload == {"title": "경고 뒤", "count": 6}


@pytest.mark.parametrize("stdout", ["", "Error: boom"])
def test_non_json_stdout_has_no_envelope(stdout: str) -> None:
    """경계: stdout 이 비었거나 JSON 이 아니면 결과 객체가 없다.

    Given: 빈 stdout · 오류 글뿐인 stdout
    When: 파싱하면
    Then: envelope · payload 모두 없음, usage 는 빈 값
    """
    parsed = parse_response(stdout)

    assert parsed.envelope is None
    assert parsed.payload is None
    assert parsed.usage == {}


def _rate_limit_event(windows: Any) -> dict[str, Any]:
    # P11 원문(poc/out/e2e-20261118-085359/raw/before-*.json)의 모양
    return {
        "type": "rate_limit_event",
        "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour", "unifiedWindows": windows},
        "session_id": str(SESSION_ID),
    }


def _window(utilization: Any) -> dict[str, Any]:
    return {"utilization": utilization, "resetsAt": 1794967200}


def _stream(*messages: dict[str, Any]) -> str:
    return "\n".join(json.dumps(message, ensure_ascii=False) for message in messages) + "\n"


def test_stream_json_uses_result_and_last_rate_limit_event() -> None:
    """stream-json 은 한 줄에 메시지 하나 — 결과는 result 메시지, 사용률은 마지막 rate_limit_event 의 값이다.

    Given: init · 사용률 이벤트 2개(0.18 → 0.19) · assistant · result 순의 줄
    When: 파싱하면
    Then: result 의 structured_output, 사용률은 뒤 이벤트의 5시간 0.19 · 7일 0.44
    """
    stdout = _stream(
        {"type": "system", "subtype": "init", "tools": ["StructuredOutput"]},
        _rate_limit_event({"five_hour": _window(0.18), "seven_day": _window(0.43)}),
        {"type": "assistant", "message": {"content": []}},
        _rate_limit_event({"five_hour": _window(0.19), "seven_day": _window(0.44)}),
        _envelope(structured_output={"title": "스트림", "count": 8}),
    )

    parsed = parse_response(stdout)

    assert parsed.payload == {"title": "스트림", "count": 8}
    assert _utilizations(parsed.rate_limit) == (0.19, 0.44)


def test_no_rate_limit_event_gives_none() -> None:
    """경계: 사용률 이벤트가 없으면(json 한 덩어리 응답 · 실행 전 실패) 사용률은 없음이다.

    Given: result 메시지 하나뿐인 stdout · 빈 stdout
    When: 파싱하면
    Then: rate_limit 이 None
    """
    assert parse_response(_stdout()).rate_limit is None
    assert parse_response("").rate_limit is None


def test_unreadable_window_value_is_none() -> None:
    """경계: 창이 빠졌거나 값이 숫자가 아니면 그 창만 None — 지어낸 0 을 넣지 않는다.

    Given: 5시간 창의 utilization 이 글자이고 7일 창이 없는 이벤트
    When: 파싱하면
    Then: 두 사용률 모두 None, 7일 창이 다시 차는 시각도 None (이벤트는 있었음)
    """
    stdout = _stream(_rate_limit_event({"five_hour": _window("n/a")}), _envelope())

    parsed = parse_response(stdout)

    assert parsed.rate_limit is not None
    assert _utilizations(parsed.rate_limit) == (None, None)
    assert parsed.rate_limit.seven_day_resets_at is None


def test_rate_limit_is_read_even_without_result_message() -> None:
    """시간 초과처럼 result 가 오지 않아도 그때까지 받은 사용률은 남긴다 — 쓴 양을 놓치지 않게.

    Given: 사용률 이벤트 뒤에 끊긴 stdout (result 없음)
    When: 파싱하면
    Then: 결과 객체는 없고 사용률은 있다
    """
    stdout = _stream(_rate_limit_event({"five_hour": _window(0.3), "seven_day": _window(0.5)}))

    parsed = parse_response(stdout)

    assert parsed.envelope is None
    assert _utilizations(parsed.rate_limit) == (0.3, 0.5)


def test_reset_times_and_status_are_read_even_when_rejected() -> None:
    """다시 차는 시각(유닉스 초 → KST)과 상태도 읽는다 — 호출이 거부(rejected)돼도 사용률 이벤트는 온다 (D129).

    Given: 상태 rejected, 7일 사용률 1 · 다시 차는 시각 1795374000 인 이벤트 (`[실측] 2026-11-22` 의 값)
    When: 파싱하면
    Then: 7일 1.0 · 11-23 04:00 KST · 상태 rejected
    """
    event = _rate_limit_event({"five_hour": _window(0), "seven_day": {"utilization": 1, "resetsAt": 1795374000}})
    event["rate_limit_info"]["status"] = "rejected"

    rate = parse_response(_stream(event)).rate_limit

    assert rate is not None
    assert rate.seven_day_utilization == 1.0
    assert rate.seven_day_resets_at == datetime(2026, 11, 23, 4, 0, tzinfo=KST)
    assert rate.status == "rejected"


def _utilizations(rate: RateLimit | None) -> tuple[float | None, float | None]:
    if rate is None:
        raise AssertionError("사용률 이벤트를 읽지 못했습니다")
    return rate.five_hour_utilization, rate.seven_day_utilization


# ---------------------------------------------------------------- 결과 · 실패 분류


def test_success_returns_validated_model_and_usage_components(machine: Machine) -> None:
    """성공하면 모델로 검증한 출력과 사용량 성분을 그대로 돌려준다 (합계만 남기지 않는다).

    Given: structured_output 과 usage 4성분 · 비용이 든 정상 응답
    When: 호출하면
    Then: 실패 없음, 출력은 Answer, usage 는 받은 성분 그대로, 비용 그대로
    """
    runner = _ok_runner(structured_output={"title": "정상", "count": 7})

    result = machine.invoke(runner)

    assert result.failure is None
    assert result.output == Answer(title="정상", count=7)
    assert result.usage == USAGE
    assert result.total_cost_usd == pytest.approx(0.0123)
    assert result.session_id == SESSION_ID


def test_failed_run_still_reports_rate_limit(machine: Machine) -> None:
    """실패한 호출도 받은 사용률을 돌려준다 — 한도에 닿은 호출의 값이 가장 필요하다.

    Given: 사용률 이벤트(5시간 0.97) 뒤에 사용 한도 실패 result 가 오는 stdout, 종료 코드 1
    When: 호출하면
    Then: limit 실패이고 사용률이 실린다
    """
    stdout = _stream(
        _rate_limit_event({"five_hour": _window(0.97), "seven_day": _window(0.6)}),
        _envelope(is_error=True, subtype="error_during_execution", result="You've hit your session limit"),
    )
    runner = FakeRunner(RunOutput(returncode=1, stdout=stdout, stderr=""))

    result = machine.invoke(runner)

    assert result.failure is FailureKind.LIMIT
    assert _utilizations(result.rate_limit) == (0.97, 0.6)


@pytest.mark.parametrize(
    ("result_text", "expected"),
    [("Claude AI usage limit reached", FailureKind.LIMIT), ("something went wrong", FailureKind.OTHER)],
)
def test_is_error_fails_even_with_exit_code_zero(machine: Machine, result_text: str, expected: FailureKind) -> None:
    """is_error 가 true 면 종료 코드가 0 이고 모델에 맞는 객체가 와도 실패이고, 문구로 갈래를 가른다.

    Given: 종료 코드 0, is_error=true, 모델에 맞는 structured_output 이 함께 든 응답
    When: 호출하면
    Then: 문구에 맞는 갈래의 실패, 출력 없음
    """
    stdout = _stdout(
        is_error=True,
        subtype="error_during_execution",
        result=result_text,
        structured_output={"title": "t", "count": 1},
    )
    runner = FakeRunner(RunOutput(returncode=0, stdout=stdout, stderr=""))

    result = machine.invoke(runner)

    assert result.failure is expected
    assert result.output is None


def test_failed_run_still_reports_usage(machine: Machine) -> None:
    """실패해도 stdout 에 응답이 있으면 쓴 양을 함께 돌려준다 — 예산 초과.

    Given: 종료 코드 1, subtype=error_max_budget_usd, usage · 비용이 든 응답
    When: 호출하면
    Then: budget 실패이고 usage · 비용이 실린다
    """
    runner = FakeRunner(
        RunOutput(returncode=1, stdout=_stdout(is_error=True, subtype="error_max_budget_usd"), stderr="")
    )

    result = machine.invoke(runner)

    assert result.failure is FailureKind.BUDGET
    assert result.usage == USAGE
    assert result.total_cost_usd == pytest.approx(0.0123)


def test_auth_message_in_stderr_is_auth_failure(machine: Machine) -> None:
    """stdout 이 JSON 이 아니어도 stderr 의 문구로 갈래를 가른다.

    Given: 종료 코드 1, stdout 은 글, stderr 에 토큰 만료 문구
    When: 호출하면
    Then: auth 실패, usage 는 빈 값
    """
    runner = FakeRunner(RunOutput(returncode=1, stdout="", stderr="OAuth token has expired"))

    result = machine.invoke(runner)

    assert result.failure is FailureKind.AUTH
    assert result.usage == {}


def test_schema_mismatch_is_other_failure(machine: Machine) -> None:
    """응답 객체가 모델과 맞지 않으면 other 실패다 (DESIGN §7.3 스키마 검사).

    Given: count 가 숫자가 아닌 structured_output
    When: 호출하면
    Then: other 실패, 출력 없음, usage 는 실린다
    """
    runner = _ok_runner(structured_output={"title": "t", "count": "많음"})

    result = machine.invoke(runner)

    assert result.failure is FailureKind.OTHER
    assert result.output is None
    assert result.usage == USAGE


def test_success_without_object_is_other_failure(machine: Machine) -> None:
    """정상 종료여도 응답에서 객체를 못 찾으면 other 실패다.

    Given: structured_output 없이 글뿐인 result
    When: 호출하면
    Then: other 실패
    """
    runner = _ok_runner(result="죄송합니다, 정리하지 못했습니다")

    result = machine.invoke(runner)

    assert result.failure is FailureKind.OTHER


def test_timeout_is_other_failure_and_keeps_partial_output(machine: Machine) -> None:
    """시간 초과로 끊기면 other 실패이고, 그때까지의 출력은 원문에 남는다.

    Given: 시간 초과(종료 코드 없음)와 일부 출력
    When: 호출하면
    Then: other 실패, 원문 파일의 stdout 이 그 일부 출력
    """
    runner = FakeRunner(RunOutput(returncode=None, stdout="partial", stderr=""))

    result = machine.invoke(runner)

    assert result.failure is FailureKind.OTHER
    assert json.loads(result.raw_path.read_text(encoding="utf-8"))["stdout"] == "partial"


def test_launch_error_is_other_failure(machine: Machine) -> None:
    """claude 를 띄우지 못하면(OSError) other 실패다.

    Given: 실행 단계에서 OSError 가 나는 상태
    When: 호출하면
    Then: other 실패
    """
    runner = FakeRunner(OSError("exec format error"))

    result = machine.invoke(runner)

    assert result.failure is FailureKind.OTHER


def _invoke_recorded(machine: Machine, name: str, returncode: int) -> AgentResult[RecordedClassification]:
    stdout = (FIXTURES / name).read_text(encoding="utf-8")
    runner = FakeRunner(RunOutput(returncode=returncode, stdout=stdout, stderr=""))
    return invoke(
        machine.request(), RecordedClassification, agent=machine.agent, environ=machine.environ, runner=runner
    )


def test_recorded_success_response_is_validated(machine: Machine) -> None:
    """실제 CLI(2.1.280) 성공 응답을 모델로 검증하고 사용량 성분을 그대로 돌려준다.

    Given: P3 에서 녹화한 성공 응답 (structured_output · usage · modelUsage)
    When: 호출하면
    Then: 실패 없음, 키워드 3개가 순서대로, usage · 비용은 녹화본 값
    """
    result = _invoke_recorded(machine, "p3-schema-success.json", returncode=0)

    assert result.failure is None
    assert result.output is not None
    assert [item.keyword for item in result.output.items] == ["청년 월세 지원", "기준금리", "ISA 계좌"]
    assert result.usage["output_tokens"] == 528
    assert result.usage["cache_creation_input_tokens"] == 6025
    assert result.total_cost_usd == pytest.approx(0.029384)


def test_recorded_budget_response_keeps_model_usage(machine: Machine) -> None:
    """예산 초과 응답은 최상위 usage 가 0 이고 실제 사용량은 modelUsage 에만 있다 — 둘 다 돌려준다.

    Given: P3 에서 녹화한 예산 초과 응답 (종료 코드 1, subtype=error_max_budget_usd)
    When: 호출하면
    Then: budget 실패, usage 의 출력 토큰은 0, modelUsage 의 출력 토큰은 435, 비용은 녹화본 값
    """
    result = _invoke_recorded(machine, "p3-budget-exceeded.json", returncode=1)

    assert result.failure is FailureKind.BUDGET
    assert result.usage["output_tokens"] == 0
    assert result.model_usage["claude-sonnet-5-5"]["outputTokens"] == 435
    assert result.total_cost_usd == pytest.approx(0.0062556)


def test_missing_model_usage_is_empty() -> None:
    """경계: modelUsage 가 없거나 객체가 아니면 빈 값이다.

    Given: modelUsage 가 없는 응답 · 글자인 응답
    When: 파싱하면
    Then: model_usage 가 빈 값
    """
    without = parse_response(_stdout())
    not_object = parse_response(_stdout(modelUsage="n/a"))

    assert without.model_usage == {}
    assert not_object.model_usage == {}


# ---------------------------------------------------------------- 원문 보존


def test_raw_record_keeps_input_and_output(machine: Machine) -> None:
    """원문 파일에 프롬프트 · 인자 · 종료 코드 · stdout · stderr 가 남는다.

    Given: 정상 응답
    When: 호출하면
    Then: 요청의 raw_path 에 원문이 있고, stdout 이 받은 그대로다
    """
    stdout = _stdout(structured_output={"title": "t", "count": 1})
    runner = FakeRunner(RunOutput(returncode=0, stdout=stdout, stderr="note"))

    result = machine.invoke(runner)

    record = json.loads(machine.raw_path.read_text(encoding="utf-8"))
    assert result.raw_path == machine.raw_path
    assert record["prompt"] == PROMPT
    assert record["args"] == runner.calls[0].args
    assert record["returncode"] == 0
    assert record["stdout"] == stdout
    assert record["stderr"] == "note"


def test_raw_record_and_detail_are_masked(machine: Machine) -> None:
    """원문 파일과 실패 사유에 토큰 · 알려 준 비밀값이 남지 않는다.

    Given: result 와 stderr 에 토큰과 비밀값을 되울리는 실패 응답
    When: 호출하면
    Then: 원문 파일 · 실패 사유 어디에도 두 값이 없다
    """
    echo = f"token={FAKE_TOKEN} secret={KNOWN_SECRET}"
    runner = FakeRunner(RunOutput(returncode=1, stdout=_stdout(is_error=True, result=echo), stderr=echo))

    result = machine.invoke(runner)

    raw_text = machine.raw_path.read_text(encoding="utf-8")
    for secret in (FAKE_TOKEN, KNOWN_SECRET):
        assert secret not in raw_text
        assert secret not in result.detail


def test_raw_record_is_written_even_when_nothing_runs(machine: Machine) -> None:
    """claude 를 실행하기 전에 실패해도 원문 파일이 남는다 — 왜 멈췄는지 되짚을 수 있게.

    Given: 키 파일이 없는 상태
    When: 호출하면
    Then: 원문 파일이 있고 인자는 비어 있다
    """
    machine.key_file.unlink()

    machine.invoke(_ok_runner())

    record = json.loads(machine.raw_path.read_text(encoding="utf-8"))
    assert record["args"] is None


def test_no_temporary_file_is_left_behind(machine: Machine) -> None:
    """원문은 임시 파일 → rename 으로 쓰고, 끝나면 원문 파일 하나만 남는다.

    Given: 빈 raw 폴더
    When: 호출하면
    Then: 폴더에 원문 파일 하나뿐
    """
    machine.invoke(_ok_runner(structured_output={"title": "t", "count": 1}))

    assert list(machine.raw_path.parent.iterdir()) == [machine.raw_path]
