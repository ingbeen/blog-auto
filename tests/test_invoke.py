import base64
import json
import sys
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
    run_subprocess,
)
from blog_auto.clock import KST
from blog_auto.config import AgentConfig, StepConfig, load_settings

WriteConfig = Callable[[dict[str, str]], Path]

FAKE_TOKEN = "sk-ant-oat01-fake-token-for-tests"
KNOWN_SECRET = "telegram-secret-value-123"
PROMPT = "기준금리 정리 요청 — 표준 입력으로만 가야 한다"
SESSION_ID = uuid.UUID("4f1c2d3e-5a6b-4c8d-9e0f-112233445566")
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


def test_tool_step_gets_tools_and_allowed_tools(machine: Machine) -> None:
    args = _build_args(machine, machine.research)

    assert _option(args, "--tools") == "WebSearch,WebFetch"
    assert _option(args, "--allowedTools") == "WebSearch,WebFetch"


def test_tool_less_step_disables_every_tool(machine: Machine) -> None:
    args = _build_args(machine, machine.select)

    assert _option(args, "--tools") == ""
    assert "--allowedTools" not in args


def test_step_values_and_fixed_flags_are_passed(machine: Machine) -> None:
    step = machine.research

    args = _build_args(machine, step)

    assert args[:2] == [str(machine.bin_dir / "claude"), "-p"]
    assert _option(args, "--model") == step.model
    assert _option(args, "--effort") == step.effort
    assert float(_option(args, "--max-budget-usd")) == pytest.approx(step.budget_usd)
    assert int(_option(args, "--max-turns")) == step.max_turns
    assert _option(args, "--session-id") == str(SESSION_ID)
    assert _option(args, "--output-format") == "stream-json"
    assert "--verbose" in args
    assert _option(args, "--permission-prompts") == "none"
    assert _option(args, "--setting-sources") == "user,project"
    assert "--strict-mcp-config" in args


def test_system_prompt_is_appended(machine: Machine) -> None:
    args = _build_args(machine, machine.select)

    assert _option(args, "--append-system-prompt-file") == str(machine.agent.system_prompt_file)
    assert "--system-prompt-file" not in args


def test_json_schema_comes_from_the_model(machine: Machine) -> None:
    args = _build_args(machine, machine.select)

    assert json.loads(_option(args, "--json-schema")) == Answer.model_json_schema()


def test_prompt_goes_to_stdin_and_cwd_is_agent_folder(machine: Machine) -> None:
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    machine.invoke(runner)

    call = runner.calls[0]
    assert call.stdin == PROMPT
    assert all(PROMPT not in arg for arg in call.args)
    assert call.cwd == machine.agent.cwd
    assert call.timeout_seconds == machine.agent.timeout_seconds


def _invoke_with_images(machine: Machine, runner: FakeRunner, images: tuple[Path, ...]) -> AgentResult[Answer]:
    request = AgentRequest(
        prompt=PROMPT, step=machine.select, session_id=SESSION_ID, raw_path=machine.raw_path, images=images
    )
    return invoke(
        request, Answer, agent=machine.agent, environ=machine.environ, known_secrets=[KNOWN_SECRET], runner=runner
    )


def test_a_text_request_has_no_input_format_option(machine: Machine) -> None:
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    machine.invoke(runner)

    assert "--input-format" not in runner.calls[0].args


def test_an_image_request_sends_one_stream_json_message_with_the_images_before_the_prompt(
    machine: Machine, tmp_path: Path
) -> None:
    photo, chart = tmp_path / "photo.JPG", tmp_path / "chart.png"
    photo.write_bytes(b"\xff\xd8\xff jpeg bytes")
    chart.write_bytes(b"\x89PNG png bytes")
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    result = _invoke_with_images(machine, runner, (photo, chart))

    call = runner.calls[0]
    assert result.output == Answer(title="t", count=1)
    assert call.args[1:4] == ["-p", "--input-format", "stream-json"]
    lines = call.stdin.splitlines()
    message = json.loads(lines[0])
    content = message["message"]["content"]
    assert (len(lines), message["type"], message["message"]["role"]) == (1, "user", "user")
    assert [(block["source"]["media_type"], base64.b64decode(block["source"]["data"])) for block in content[:2]] == [
        ("image/jpeg", photo.read_bytes()),
        ("image/png", chart.read_bytes()),
    ]
    assert content[2] == {"type": "text", "text": PROMPT}


def test_an_image_request_records_the_image_paths_but_not_the_image_bytes(machine: Machine, tmp_path: Path) -> None:
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"\xff\xd8\xff jpeg bytes")

    _invoke_with_images(machine, _ok_runner(structured_output={"title": "t", "count": 1}), (photo,))

    record = json.loads(machine.raw_path.read_text(encoding="utf-8"))
    assert record["images"] == [str(photo)]
    assert record["prompt"] == PROMPT
    assert base64.b64encode(photo.read_bytes()).decode() not in machine.raw_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["missing.jpg", "anim.gif"], ids=["missing", "not_jpg_or_png"])
def test_an_image_that_cannot_be_sent_fails_as_other_without_running_claude(
    machine: Machine, tmp_path: Path, name: str
) -> None:
    image = tmp_path / name
    if name.endswith(".gif"):
        image.write_bytes(b"GIF89a")
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    result = _invoke_with_images(machine, runner, (image,))

    assert result.failure is FailureKind.OTHER
    assert "그림을 읽지 못했습니다" in result.detail
    assert runner.calls == []


def test_build_env_has_exactly_the_whitelist() -> None:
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
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    with pytest.raises(BillingGuardError):
        machine.invoke(runner, environ={**machine.environ, "ANTHROPIC_API_KEY": value})

    assert runner.calls == []


def test_token_is_read_from_key_file_on_every_call(machine: Machine) -> None:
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
    if problem == "missing":
        machine.key_file.unlink()
    else:
        machine.key_file.write_text("\n", encoding="utf-8")
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    result = machine.invoke(runner)

    assert result.failure is FailureKind.AUTH
    assert runner.calls == []


def test_claude_missing_from_path_is_other_failure(machine: Machine) -> None:
    (machine.bin_dir / "claude").unlink()
    runner = _ok_runner(structured_output={"title": "t", "count": 1})

    result = machine.invoke(runner)

    assert result.failure is FailureKind.OTHER
    assert runner.calls == []


def test_structured_output_wins_over_result() -> None:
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
    parsed = parse_response(_stdout(result=result))

    assert parsed.payload == {"title": "펜스", "count": 3}


@pytest.mark.parametrize("result", ["JSON 을 만들 수 없습니다", "{title: 따옴표 없음}", "[1, 2]"])
def test_result_without_object_gives_no_payload(result: str) -> None:
    parsed = parse_response(_stdout(result=result))

    assert parsed.payload is None


def test_message_array_uses_result_message() -> None:
    messages = [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": []}},
        _envelope(structured_output={"title": "배열", "count": 5}),
    ]

    parsed = parse_response(json.dumps(messages, ensure_ascii=False))

    assert parsed.payload == {"title": "배열", "count": 5}
    assert parsed.usage == USAGE


def test_noise_line_before_json_is_skipped() -> None:
    stdout = "warning: something unrelated\n" + _stdout(structured_output={"title": "경고 뒤", "count": 6})

    parsed = parse_response(stdout)

    assert parsed.payload == {"title": "경고 뒤", "count": 6}


@pytest.mark.parametrize("stdout", ["", "Error: boom"])
def test_non_json_stdout_has_no_envelope(stdout: str) -> None:
    parsed = parse_response(stdout)

    assert parsed.envelope is None
    assert parsed.payload is None
    assert parsed.usage == {}


def _rate_limit_event(windows: Any) -> dict[str, Any]:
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
    assert parse_response(_stdout()).rate_limit is None
    assert parse_response("").rate_limit is None


def test_unreadable_window_value_is_none() -> None:
    stdout = _stream(_rate_limit_event({"five_hour": _window("n/a")}), _envelope())

    parsed = parse_response(stdout)

    assert parsed.rate_limit is not None
    assert _utilizations(parsed.rate_limit) == (None, None)
    assert parsed.rate_limit.seven_day_resets_at is None


def test_rate_limit_is_read_even_without_result_message() -> None:
    stdout = _stream(_rate_limit_event({"five_hour": _window(0.3), "seven_day": _window(0.5)}))

    parsed = parse_response(stdout)

    assert parsed.envelope is None
    assert _utilizations(parsed.rate_limit) == (0.3, 0.5)


def test_reset_times_and_status_are_read_even_when_rejected() -> None:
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


def test_success_returns_validated_model_and_usage_components(machine: Machine) -> None:
    runner = _ok_runner(structured_output={"title": "정상", "count": 7})

    result = machine.invoke(runner)

    assert result.failure is None
    assert result.output == Answer(title="정상", count=7)
    assert result.usage == USAGE
    assert result.total_cost_usd == pytest.approx(0.0123)
    assert result.session_id == SESSION_ID


def test_failed_run_still_reports_rate_limit(machine: Machine) -> None:
    stdout = _stream(
        _rate_limit_event({"five_hour": _window(0.97), "seven_day": _window(0.6)}),
        _envelope(is_error=True, subtype="error_during_execution", result="You've hit your session limit"),
    )
    runner = FakeRunner(RunOutput(returncode=1, stdout=stdout, stderr=""))

    result = machine.invoke(runner)

    assert result.failure is FailureKind.LIMIT
    assert _utilizations(result.rate_limit) == (0.97, 0.6)


@pytest.mark.parametrize(("status", "expected"), [("rejected", FailureKind.LIMIT), ("allowed", FailureKind.OTHER)])
def test_failure_in_unknown_words_follows_the_status_of_the_last_rate_event(
    machine: Machine, status: str, expected: FailureKind
) -> None:
    event = _rate_limit_event({"five_hour": _window(1), "seven_day": _window(0.5)})
    event["rate_limit_info"].update(status=status, overageStatus="rejected")
    stdout = _stream(event, _envelope(is_error=True, result="처음 보는 실패 문구"))
    runner = FakeRunner(RunOutput(returncode=1, stdout=stdout, stderr=""))

    result = machine.invoke(runner)

    assert result.failure is expected


@pytest.mark.parametrize(
    ("result_text", "expected"),
    [("Claude AI usage limit reached", FailureKind.LIMIT), ("something went wrong", FailureKind.OTHER)],
)
def test_is_error_fails_even_with_exit_code_zero(machine: Machine, result_text: str, expected: FailureKind) -> None:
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
    runner = FakeRunner(
        RunOutput(returncode=1, stdout=_stdout(is_error=True, subtype="error_max_budget_usd"), stderr="")
    )

    result = machine.invoke(runner)

    assert result.failure is FailureKind.BUDGET
    assert result.usage == USAGE
    assert result.total_cost_usd == pytest.approx(0.0123)


def test_auth_message_in_stderr_is_auth_failure(machine: Machine) -> None:
    runner = FakeRunner(RunOutput(returncode=1, stdout="", stderr="OAuth token has expired"))

    result = machine.invoke(runner)

    assert result.failure is FailureKind.AUTH
    assert result.usage == {}


def test_schema_mismatch_is_other_failure(machine: Machine) -> None:
    runner = _ok_runner(structured_output={"title": "t", "count": "많음"})

    result = machine.invoke(runner)

    assert result.failure is FailureKind.OTHER
    assert result.output is None
    assert result.usage == USAGE


def test_success_without_object_is_other_failure(machine: Machine) -> None:
    runner = _ok_runner(result="죄송합니다, 정리하지 못했습니다")

    result = machine.invoke(runner)

    assert result.failure is FailureKind.OTHER


def test_timeout_is_other_failure_and_keeps_partial_output(machine: Machine) -> None:
    runner = FakeRunner(RunOutput(returncode=None, stdout="partial", stderr=""))

    result = machine.invoke(runner)

    assert result.failure is FailureKind.OTHER
    assert json.loads(result.raw_path.read_text(encoding="utf-8"))["stdout"] == "partial"


def test_timed_out_subprocess_output_is_text_although_python_hands_over_bytes(tmp_path: Path) -> None:
    script = "import sys, time; sys.stdout.write('부분 출력'); sys.stdout.flush(); time.sleep(10)"

    run = run_subprocess(
        [sys.executable, "-c", script], env={"PYTHONIOENCODING": "utf-8"}, stdin="", cwd=tmp_path, timeout_seconds=2
    )

    assert run.returncode is None
    assert run.stdout == "부분 출력"


def test_launch_error_is_other_failure(machine: Machine) -> None:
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
    result = _invoke_recorded(machine, "p3-schema-success.json", returncode=0)

    assert result.failure is None
    assert result.output is not None
    assert [item.keyword for item in result.output.items] == ["청년 월세 지원", "기준금리", "ISA 계좌"]
    assert result.usage["output_tokens"] == 528
    assert result.usage["cache_creation_input_tokens"] == 6025
    assert result.total_cost_usd == pytest.approx(0.029384)


def test_recorded_budget_response_keeps_model_usage(machine: Machine) -> None:
    result = _invoke_recorded(machine, "p3-budget-exceeded.json", returncode=1)

    assert result.failure is FailureKind.BUDGET
    assert result.usage["output_tokens"] == 0
    assert result.model_usage["claude-sonnet-5-5"]["outputTokens"] == 435
    assert result.total_cost_usd == pytest.approx(0.0062556)


def test_recorded_five_hour_limit_response_is_a_limit_failure(machine: Machine) -> None:
    result = _invoke_recorded(machine, "limit-5-hour-cli-2.1.339.jsonl", returncode=1)

    assert result.failure is FailureKind.LIMIT
    assert result.rate_limit is not None and result.rate_limit.status == "rejected"


def test_missing_model_usage_is_empty() -> None:
    without = parse_response(_stdout())
    not_object = parse_response(_stdout(modelUsage="n/a"))

    assert without.model_usage == {}
    assert not_object.model_usage == {}


def test_raw_record_keeps_input_and_output(machine: Machine) -> None:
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
    echo = f"token={FAKE_TOKEN} secret={KNOWN_SECRET}"
    runner = FakeRunner(RunOutput(returncode=1, stdout=_stdout(is_error=True, result=echo), stderr=echo))

    result = machine.invoke(runner)

    raw_text = machine.raw_path.read_text(encoding="utf-8")
    for secret in (FAKE_TOKEN, KNOWN_SECRET):
        assert secret not in raw_text
        assert secret not in result.detail


def test_raw_record_is_written_even_when_nothing_runs(machine: Machine) -> None:
    machine.key_file.unlink()

    machine.invoke(_ok_runner())

    record = json.loads(machine.raw_path.read_text(encoding="utf-8"))
    assert record["args"] is None


def test_no_temporary_file_is_left_behind(machine: Machine) -> None:
    machine.invoke(_ok_runner(structured_output={"title": "t", "count": 1}))

    assert list(machine.raw_path.parent.iterdir()) == [machine.raw_path]
