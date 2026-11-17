"""Claude 인증 · 격리 점검 — auth status · 짧은 호출의 init · 응답이 기대와 다르면 문제를 하나씩 알린다 (§4.3)."""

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
    """auth status 와 stream-json 호출에 각각 정해 둔 출력을 돌려준다."""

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
    """auth status · init · 응답이 모두 기대대로면 문제가 없고 비용을 돌려준다.

    Given: 기대값의 auth status, 도구 StructuredOutput 뿐 · MCP · 플러그인 · 메모리 없음인 init, 정상 응답
    When: 점검하면
    Then: 문제 0건, 비용은 응답의 값
    """
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), _result()))

    report = machine.probe(claude)

    assert report.problems == ()
    assert report.total_cost_usd == pytest.approx(0.02)


def test_probe_call_is_short_stream_json_with_select_step(machine: Machine) -> None:
    """짧은 호출은 select 단계 설정 · stream-json 이고 프롬프트는 표준 입력이다.

    Given: 정상 환경
    When: 점검하면
    Then: 두 번째 호출이 stream-json(--verbose) · select 모델이고, 표준 입력이 비어 있지 않다
    """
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
    """auth status 의 설정 폴더 · 인증 방식이 기대와 다르면 그 문제 하나를 알린다.

    Given: configDirectory 또는 authMethod 가 다른 auth status
    When: 점검하면
    Then: 문제 1건, 그 항목 이름이 들어 있다
    """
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
    """init 에 기대 밖의 도구 · MCP · 플러그인 · 자동 메모리 · 작업 폴더가 보이면 그 문제 하나를 알린다.

    Given: 한 항목만 기대와 다른 init
    When: 점검하면
    Then: 문제 1건, 그 항목 이름이 들어 있다
    """
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(**fields), _result()))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert keyword in report.problems[0]


def test_rejected_token_points_to_save_script(machine: Machine) -> None:
    """토큰이 거부되면(401) 토큰 저장 스크립트를 안내하고, 메시지에 토큰 값이 없다.

    Given: init 은 정상이고 응답이 401 인증 실패이며 그 글에 토큰이 되울려진 상태
    When: 점검하면
    Then: 문제 1건 — 토큰 거부 · scripts/save-claude-token.sh 안내, 토큰 값 없음
    """
    rejected = _result(
        is_error=True, result=f"Failed to authenticate. API Error: 401 Invalid bearer token {FAKE_TOKEN}"
    )
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), rejected, returncode=1))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert "scripts/save-claude-token.sh" in report.problems[0]
    assert FAKE_TOKEN not in report.problems[0]


def test_missing_init_is_reported(machine: Machine) -> None:
    """경계: stream 에 init 도 결과도 없으면 둘 다 받지 못했다고 알린다.

    Given: stdout 이 빈 호출
    When: 점검하면
    Then: init 을 받지 못함 · 결과를 받지 못함
    """
    claude = FakeClaude(auth=machine.auth_ok(), stream=RunOutput(returncode=1, stdout="", stderr="boom"))

    report = machine.probe(claude)

    assert any("system/init" in problem for problem in report.problems)
    assert any("결과" in problem for problem in report.problems)


def test_unusable_key_file_stops_before_running(machine: Machine) -> None:
    """키 파일이 없으면 claude 를 실행하지 않고 그 문제만 알린다.

    Given: 키 파일이 없는 상태
    When: 점검하면
    Then: 문제 1건(키 파일), claude 미실행
    """
    machine.agent.token_file.unlink()
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), _result()))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert "키 파일" in report.problems[0]
    assert claude.calls == []


def test_api_key_in_environment_stops_before_running(machine: Machine) -> None:
    """ANTHROPIC_API_KEY 가 있으면 claude 를 실행하기 전에 거부한다 (D20).

    Given: 빈 ANTHROPIC_API_KEY 가 든 환경
    When: 점검하면
    Then: BillingGuardError, claude 미실행
    """
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), _result()))

    with pytest.raises(BillingGuardError):
        machine.probe(claude, environ={**machine.environ, "ANTHROPIC_API_KEY": ""})

    assert claude.calls == []


def test_problem_messages_are_masked(machine: Machine) -> None:
    """응답 글이 문제 메시지에 실려도 토큰 값은 가려진다.

    Given: 응답 글에 토큰이 되울려진 auth 외 실패(other)
    When: 점검하면
    Then: 문제 1건, 응답 글은 실리되 토큰 값은 없다
    """
    failed = _result(is_error=True, result=f"something went wrong {FAKE_TOKEN}")
    claude = FakeClaude(auth=machine.auth_ok(), stream=_stream(machine.init(), failed, returncode=1))

    report = machine.probe(claude)

    assert len(report.problems) == 1
    assert "something went wrong" in report.problems[0]
    assert FAKE_TOKEN not in report.problems[0]
