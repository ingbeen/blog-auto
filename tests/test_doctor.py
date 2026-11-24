import subprocess
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from blog_auto.agent.billing_guard import BillingGuardError
from blog_auto.agent.isolation import ProbeReport
from blog_auto.config import Settings, load_settings
from blog_auto.doctor import CheckResult, Status, run_checks

WriteConfig = Callable[[dict[str, str]], Path]

FAKE_VERSION = "9.9.9 (Claude Code)"
EXAMPLE_CHROME_LINE = 'chrome_path = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"'
ISOLATION = "Claude 인증·격리"


def _fake_version(_: Path) -> str:
    return FAKE_VERSION


def _isolated(_: Settings) -> ProbeReport:
    return ProbeReport(problems=(), total_cost_usd=0.02)


@dataclass(frozen=True)
class Machine:
    home: Path
    profile_dir: Path
    config_file: Path
    env_file: Path
    bin_dir: Path
    chrome: Path
    environ: dict[str, str]

    @property
    def blog_home(self) -> Path:
        return self.home / ".blog-auto"

    @property
    def key_file(self) -> Path:
        return self.blog_home / "keys" / "claude-oauth-token"

    def check(
        self,
        read_version: Callable[[Path], str] = _fake_version,
        probe_isolation: Callable[[Settings], ProbeReport] = _isolated,
    ) -> dict[str, CheckResult]:
        results = run_checks(
            environ=self.environ,
            load_settings=lambda: load_settings(self.config_file, self.env_file),
            env_file=self.env_file,
            read_version=read_version,
            probe_isolation=probe_isolation,
        )
        return {result.name: result for result in results}


def _make_executable(path: Path) -> None:
    path.write_text("", encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_config: WriteConfig) -> Machine:
    home = tmp_path / "home"
    profile_dir = tmp_path / "chrome-profile"
    for folder in (home / ".blog-auto" / "claude-home", home / ".blog-auto" / "keys", profile_dir):
        folder.mkdir(parents=True)
        folder.chmod(0o700)
    key_file = home / ".blog-auto" / "keys" / "claude-oauth-token"
    key_file.write_text("not-a-real-token", encoding="utf-8")
    key_file.chmod(0o600)
    chrome = tmp_path / "chrome"
    _make_executable(chrome)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _make_executable(bin_dir / "claude")
    monkeypatch.setenv("HOME", str(home))
    config_file = write_config({EXAMPLE_CHROME_LINE: f'chrome_path = "{chrome}"'})
    return Machine(
        home=home,
        profile_dir=profile_dir,
        config_file=config_file,
        env_file=tmp_path / ".env",
        bin_dir=bin_dir,
        chrome=chrome,
        environ={"PATH": str(bin_dir), "HOME": str(home)},
    )


def test_prepared_machine_passes_every_check(machine: Machine) -> None:
    results = machine.check()

    assert {name: result.status for name, result in results.items()} == {
        "ANTHROPIC_API_KEY": Status.OK,
        ".env 권한": Status.OK,
        "설정": Status.OK,
        "Claude 전용 홈": Status.OK,
        "크롬 프로필": Status.OK,
        "키 폴더": Status.OK,
        "키 파일": Status.OK,
        "크롬": Status.OK,
        "claude": Status.OK,
        ISOLATION: Status.OK,
    }
    assert FAKE_VERSION in results["claude"].detail


def test_api_key_in_environment_fails(machine: Machine) -> None:
    prepared = replace(machine, environ={**machine.environ, "ANTHROPIC_API_KEY": ""})

    results = prepared.check()

    assert results["ANTHROPIC_API_KEY"].status is Status.FAIL


@pytest.mark.parametrize("problem", ["missing", "empty", "mode_644"])
def test_key_file_problems_fail(machine: Machine, problem: str) -> None:
    if problem == "missing":
        machine.key_file.unlink()
    elif problem == "empty":
        machine.key_file.write_text("", encoding="utf-8")
    else:
        machine.key_file.chmod(0o644)

    results = machine.check()

    assert results["키 파일"].status is Status.FAIL


@pytest.mark.parametrize("problem", ["missing", "mode_755"])
def test_private_folder_problems_fail(machine: Machine, problem: str) -> None:
    folder = machine.profile_dir
    if problem == "missing":
        folder.rmdir()
    else:
        folder.chmod(0o755)

    results = machine.check()

    assert results["크롬 프로필"].status is Status.FAIL


@pytest.mark.parametrize(("mode", "expected"), [(0o600, Status.OK), (0o644, Status.FAIL)])
def test_env_file_must_be_private_when_present(machine: Machine, mode: int, expected: Status) -> None:
    machine.env_file.write_text("", encoding="utf-8")
    machine.env_file.chmod(mode)

    results = machine.check()

    assert results[".env 권한"].status is expected


def test_non_executable_chrome_fails(machine: Machine) -> None:
    machine.chrome.chmod(0o644)

    results = machine.check()

    assert results["크롬"].status is Status.FAIL


def test_claude_missing_from_path_fails(machine: Machine) -> None:
    (machine.bin_dir / "claude").unlink()

    results = machine.check()

    assert results["claude"].status is Status.FAIL


@pytest.mark.parametrize(
    "error",
    [OSError("exec format error"), subprocess.CalledProcessError(1, ["claude", "--version"])],
)
def test_claude_version_failure_fails(machine: Machine, error: Exception) -> None:
    def broken(_: Path) -> str:
        raise error

    results = machine.check(read_version=broken)

    assert results["claude"].status is Status.FAIL


def test_config_failure_skips_dependent_checks(machine: Machine) -> None:
    machine.config_file.unlink()

    results = machine.check()

    assert results["설정"].status is Status.FAIL
    assert {name for name, result in results.items() if result.status is Status.SKIPPED} == {
        "Claude 전용 홈",
        "크롬 프로필",
        "키 폴더",
        "키 파일",
        "크롬",
        "claude",
        ISOLATION,
    }
    assert results["ANTHROPIC_API_KEY"].status is Status.OK
    assert results[".env 권한"].status is Status.OK


def test_isolation_problems_fail_with_each_problem(machine: Machine) -> None:
    problems = ("플러그인이 실렸습니다: ['telemetry']", "토큰이 거부됐습니다")

    results = machine.check(probe_isolation=lambda _: ProbeReport(problems=problems, total_cost_usd=None))

    assert results[ISOLATION].status is Status.FAIL
    assert all(problem in results[ISOLATION].detail for problem in problems)


def test_isolation_check_blocked_by_billing_guard_fails_without_crashing(machine: Machine) -> None:
    def guarded(_: Settings) -> ProbeReport:
        raise BillingGuardError("ANTHROPIC_API_KEY 가 환경에 있습니다")

    results = machine.check(probe_isolation=guarded)

    assert results[ISOLATION].status is Status.FAIL


@pytest.mark.parametrize(
    ("cost", "shown"),
    [(0.0016640000000000001, "비용 0.001664 USD"), (None, "비용 알 수 없음")],
)
def test_isolation_cost_is_shown_without_float_noise(machine: Machine, cost: float | None, shown: str) -> None:
    results = machine.check(probe_isolation=lambda _: ProbeReport(problems=(), total_cost_usd=cost))

    assert results[ISOLATION].status is Status.OK
    assert shown in results[ISOLATION].detail
