"""blog doctor 점검 — 준비된 환경이면 전부 정상이고, 빠진 것은 그 항목만 정상이 아니다."""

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
    """tmp_path 안에 꾸민 PC — HOME · 저장소 밖 폴더 · 키 파일 · 크롬 · claude."""

    home: Path
    profile_dir: Path  # 테스트 설정의 크롬 프로필 — tmp_path/chrome-profile (tests/conftest.py)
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
    """준비된 환경이면 모든 점검이 정상이다.

    Given: 폴더 700 · 키 파일 600 · 크롬 · PATH 의 claude 가 갖춰진 환경
    When: 점검하면
    Then: 전부 정상이고, claude 행에 버전이 실린다
    """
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
    """경계: ANTHROPIC_API_KEY 가 빈 값으로만 있어도 실패다.

    Given: 빈 ANTHROPIC_API_KEY 가 든 환경
    When: 점검하면
    Then: 그 항목이 실패
    """
    prepared = replace(machine, environ={**machine.environ, "ANTHROPIC_API_KEY": ""})

    results = prepared.check()

    assert results["ANTHROPIC_API_KEY"].status is Status.FAIL


@pytest.mark.parametrize("problem", ["missing", "empty", "mode_644"])
def test_key_file_problems_fail(machine: Machine, problem: str) -> None:
    """키 파일은 있어야 하고, 비어 있지 않아야 하고, 권한이 600 이어야 한다.

    Given: 키 파일이 없거나 · 0바이트이거나 · 644 인 환경
    When: 점검하면
    Then: 키 파일 항목이 실패
    """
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
    """저장소 밖 폴더는 있어야 하고 권한이 700 이어야 한다.

    Given: 크롬 프로필 폴더가 없거나 755 인 환경
    When: 점검하면
    Then: 크롬 프로필 항목이 실패
    """
    folder = machine.profile_dir
    if problem == "missing":
        folder.rmdir()
    else:
        folder.chmod(0o755)

    results = machine.check()

    assert results["크롬 프로필"].status is Status.FAIL


@pytest.mark.parametrize(("mode", "expected"), [(0o600, Status.OK), (0o644, Status.FAIL)])
def test_env_file_must_be_private_when_present(machine: Machine, mode: int, expected: Status) -> None:
    """`.env` 는 있으면 600 이어야 한다 (없으면 정상 — 준비된 환경 테스트).

    Given: 권한이 600 또는 644 인 .env
    When: 점검하면
    Then: 600 은 정상, 644 는 실패
    """
    machine.env_file.write_text("", encoding="utf-8")
    machine.env_file.chmod(mode)

    results = machine.check()

    assert results[".env 권한"].status is expected


def test_non_executable_chrome_fails(machine: Machine) -> None:
    """크롬 경로가 실행 파일이 아니면 실패다.

    Given: 실행 권한이 없는 크롬 경로
    When: 점검하면
    Then: 크롬 항목이 실패
    """
    machine.chrome.chmod(0o644)

    results = machine.check()

    assert results["크롬"].status is Status.FAIL


def test_claude_missing_from_path_fails(machine: Machine) -> None:
    """claude 가 PATH 에 없으면 실패다.

    Given: claude 가 없는 PATH
    When: 점검하면
    Then: claude 항목이 실패
    """
    (machine.bin_dir / "claude").unlink()

    results = machine.check()

    assert results["claude"].status is Status.FAIL


@pytest.mark.parametrize(
    "error",
    [OSError("exec format error"), subprocess.CalledProcessError(1, ["claude", "--version"])],
)
def test_claude_version_failure_fails(machine: Machine, error: Exception) -> None:
    """claude --version 이 실행되지 않거나 실패하면 실패다.

    Given: 버전 읽기가 예외를 내는 환경
    When: 점검하면
    Then: claude 항목이 실패
    """

    def broken(_: Path) -> str:
        raise error

    results = machine.check(read_version=broken)

    assert results["claude"].status is Status.FAIL


def test_config_failure_skips_dependent_checks(machine: Machine) -> None:
    """설정을 못 읽으면 설정에 기대는 점검은 건너뛰고, 기대지 않는 점검은 그대로 한다.

    Given: config.toml 이 없는 환경
    When: 점검하면
    Then: 설정은 실패, 폴더 · 키 · 크롬 · claude · 인증 격리는 건너뜀, API 키 · .env 는 정상
    """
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
    """인증 · 격리 점검이 문제를 알리면 실패이고, 내용에 문제가 모두 실린다.

    Given: 문제 2건을 돌려주는 점검
    When: 점검하면
    Then: 인증 격리 항목이 실패, 두 문제가 내용에 있다
    """
    problems = ("플러그인이 실렸습니다: ['telemetry']", "토큰이 거부됐습니다")

    results = machine.check(probe_isolation=lambda _: ProbeReport(problems=problems, total_cost_usd=None))

    assert results[ISOLATION].status is Status.FAIL
    assert all(problem in results[ISOLATION].detail for problem in problems)


def test_isolation_billing_guard_fails(machine: Machine) -> None:
    """점검이 과금 가드에 막히면(API 키가 있음) 그 항목이 실패다 — doctor 가 죽지 않는다.

    Given: BillingGuardError 를 내는 점검
    When: 점검하면
    Then: 인증 격리 항목이 실패
    """

    def guarded(_: Settings) -> ProbeReport:
        raise BillingGuardError("ANTHROPIC_API_KEY 가 환경에 있습니다")

    results = machine.check(probe_isolation=guarded)

    assert results[ISOLATION].status is Status.FAIL


@pytest.mark.parametrize(
    ("cost", "shown"),
    [(0.0016640000000000001, "비용 0.001664 USD"), (None, "비용 알 수 없음")],
)
def test_isolation_cost_is_shown_without_float_noise(machine: Machine, cost: float | None, shown: str) -> None:
    """인증 · 격리 점검의 비용은 소수점 6자리로 보이고, 응답에 비용이 없으면 「알 수 없음」이다.

    Given: 부동소수 오차가 붙은 비용 / 비용이 없는 성공 응답
    When: 점검하면
    Then: 인증 격리 항목이 정상, 내용에 정리된 비용 표기
    """
    results = machine.check(probe_isolation=lambda _: ProbeReport(problems=(), total_cost_usd=cost))

    assert results[ISOLATION].status is Status.OK
    assert shown in results[ISOLATION].detail
