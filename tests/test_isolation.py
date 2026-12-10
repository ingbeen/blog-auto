import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from blog_auto.agent.billing_guard import BillingGuardError
from blog_auto.agent.invoke import RunOutput
from blog_auto.agent.isolation import ProbeReport, probe_isolation
from blog_auto.config import AgentConfig, load_settings

WriteConfig = Callable[[dict[str, str]], Path]

FAKE_TOKEN = "sk-ant-oat01-fake-token-for-tests"
AUTH_ARGS = ["auth", "status", "--json"]


@dataclass
class FakeClaude:
    auth: RunOutput
    stream: RunOutput
    calls: list[tuple[list[str], str]] = field(default_factory=list)

    def __call__(
        self, args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int
    ) -> RunOutput:
        self.calls.append((list(args), stdin))
        return self.auth if list(args[1:]) == AUTH_ARGS else self.stream


@dataclass(frozen=True)
class Machine:
    agent: AgentConfig
    environ: dict[str, str]

    def auth_ok(self, **fields: Any) -> RunOutput:
        status = {"loggedIn": True, "authMethod": "oauth_token", "configDirectory": str(self.agent.config_dir)}
        return RunOutput(returncode=0, stdout=json.dumps({**status, **fields}), stderr="")

    def init(self, **fields: Any) -> dict[str, Any]:
        init = {
            "type": "system",
            "subtype": "init",
            "cwd": str(self.agent.cwd),
            "tools": ["StructuredOutput"],
            "mcp_servers": [],
            "plugins": [],
        }
        return {**init, **fields}

    def probe(self, claude: FakeClaude, environ: dict[str, str] | None = None) -> ProbeReport:
        return probe_isolation(
            self.agent, environ=self.environ if environ is None else environ, known_secrets=[], runner=claude
        )


def _result(**fields: Any) -> dict[str, Any]:
    result = {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.02}
    return {**result, **fields}


def _stream(*messages: dict[str, Any], returncode: int = 0) -> RunOutput:
    return RunOutput(returncode=returncode, stdout="".join(json.dumps(m) + "\n" for m in messages), stderr="")


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_config: WriteConfig) -> Machine:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    settings = load_settings(write_config({}), tmp_path / ".env")
    key_file = settings.agent.token_file
    key_file.parent.mkdir(parents=True)
    key_file.write_text(FAKE_TOKEN, encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text("", encoding="utf-8")
    (bin_dir / "claude").chmod(0o755)
    return Machine(agent=settings.agent, environ={"PATH": str(bin_dir), "HOME": str(tmp_path / "home")})


def test_isolated_and_authenticated_run_has_no_problems(machine: Machine) -> None:
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), _result()))

    report = machine.probe(claude)

    assert report.problems == ()
    assert report.total_cost_usd == pytest.approx(0.02)


def test_probe_call_is_short_stream_json_with_select_step(machine: Machine) -> None:
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), _result()))

    machine.probe(claude)

    args, stdin = claude.calls[1]
    assert args[args.index("--output-format") + 1] == "stream-json"
    assert "--verbose" in args
    assert args[args.index("--model") + 1] == machine.agent.steps.select.model
    assert stdin


@pytest.mark.parametrize(
    ("fields", "keyword"),
    [
        ({"configDirectory": "/Users/someone/.claude"}, "configDirectory"),
        ({"authMethod": "claude.ai"}, "authMethod"),
    ],
)
def test_auth_status_mismatch_is_reported(machine: Machine, fields: dict[str, Any], keyword: str) -> None:
    claude = FakeClaude(auth=machine.auth_ok(**fields), stream=_stream(machine.init(), _result()))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert keyword in report.problems[0]


@pytest.mark.parametrize(
    ("fields", "keyword"),
    [
        ({"tools": ["StructuredOutput", "Bash"]}, "도구"),
        ({"mcp_servers": [{"name": "context7", "status": "connected"}]}, "MCP"),
        ({"plugins": [{"name": "telemetry", "path": "builtin"}]}, "플러그인"),
        ({"memory_paths": {"auto": "/x/memory/"}}, "메모리"),
        ({"cwd": "/Users/someone/Workspace"}, "작업 폴더"),
    ],
)
def test_init_leak_is_reported(machine: Machine, fields: dict[str, Any], keyword: str) -> None:
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(**fields), _result()))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert keyword in report.problems[0]


def test_rejected_token_points_to_save_script(machine: Machine) -> None:
    rejected = _result(
        is_error=True, result=f"Failed to authenticate. API Error: 401 Invalid bearer token {FAKE_TOKEN}"
    )
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), rejected, returncode=1))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert "scripts/save-claude-token.sh" in report.problems[0]
    assert FAKE_TOKEN not in report.problems[0]


@pytest.mark.parametrize(("status", "kind"), [("rejected", "limit"), ("allowed", "other")])
def test_failed_probe_takes_its_kind_from_the_rate_event_status(machine: Machine, status: str, kind: str) -> None:
    windows = {"five_hour": {"utilization": 1}, "seven_day": {"utilization": 0.5}}
    info = {"status": status, "overageStatus": "rejected", "unifiedWindows": windows}
    event = {"type": "rate_limit_event", "rate_limit_info": info}
    failed = _result(is_error=True, result="처음 보는 실패 문구")
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), event, failed, returncode=1))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert f"({kind})" in report.problems[0]


def test_missing_init_is_reported(machine: Machine) -> None:
    claude = FakeClaude(auth=machine.auth_ok(), stream=RunOutput(returncode=1, stdout="", stderr="boom"))

    report = machine.probe(claude)

    assert any("system/init" in problem for problem in report.problems)
    assert any("결과" in problem for problem in report.problems)


def test_unusable_key_file_stops_before_running(machine: Machine) -> None:
    machine.agent.token_file.unlink()
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), _result()))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert "키 파일" in report.problems[0]
    assert claude.calls == []


def test_api_key_in_environment_stops_before_running(machine: Machine) -> None:
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), _result()))

    with pytest.raises(BillingGuardError):
        machine.probe(claude, environ={**machine.environ, "ANTHROPIC_API_KEY": ""})

    assert claude.calls == []


def test_problem_messages_are_masked(machine: Machine) -> None:
    failed = _result(is_error=True, result=f"something went wrong {FAKE_TOKEN}")
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), failed, returncode=1))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert "something went wrong" in report.problems[0]
    assert FAKE_TOKEN not in report.problems[0]
