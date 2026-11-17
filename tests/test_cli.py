"""`blog` 명령 — 하위 명령 doctor 가 보이고, 점검 결과대로 종료 코드를 낸다. chrome login 은 전용 프로필 크롬을 연다."""

from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from blog_auto import cli, doctor
from blog_auto.browser import chrome
from blog_auto.config import BrowserConfig, Settings, load_settings
from blog_auto.doctor import CheckResult, Status

runner = CliRunner()

WriteConfig = Callable[[dict[str, str]], Path]


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    loaded = load_settings(write_config({}), tmp_path / ".env")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)
    return loaded


def test_help_lists_doctor_command() -> None:
    """`blog --help` 에 doctor 하위 명령이 보인다.

    Given: blog 명령
    When: --help 로 부르면
    Then: 종료 코드 0, 출력에 doctor
    """
    result = runner.invoke(cli.app, ["--help"])

    assert result.exit_code == 0
    assert "doctor" in result.output


@pytest.mark.parametrize(("status", "exit_code"), [(Status.OK, 0), (Status.FAIL, 1), (Status.SKIPPED, 1)])
def test_doctor_exit_code_follows_results(monkeypatch: pytest.MonkeyPatch, status: Status, exit_code: int) -> None:
    """전부 정상일 때만 종료 코드 0 이다 — 건너뜀도 정상이 아니다.

    Given: 점검 결과가 한 줄인 doctor
    When: blog doctor 를 부르면
    Then: 정상이면 0, 실패 · 건너뜀이면 1
    """
    monkeypatch.setattr(doctor, "run_checks", lambda **_: [CheckResult("설정", status, "내용")])

    result = runner.invoke(cli.app, ["doctor"])

    assert result.exit_code == exit_code


def test_doctor_prints_brackets_literally(monkeypatch: pytest.MonkeyPatch) -> None:
    """내용의 대괄호(`[browser]`)가 rich 마크업으로 사라지지 않는다.

    Given: 내용에 "[browser] chrome_path" 가 든 결과
    When: blog doctor 를 부르면
    Then: 출력에 그 글자가 그대로 있다
    """
    detail = "config.toml 의 [browser] chrome_path 를 확인하세요"
    monkeypatch.setattr(doctor, "run_checks", lambda **_: [CheckResult("크롬", Status.FAIL, detail)])

    result = runner.invoke(cli.app, ["doctor"])

    assert "[browser] chrome_path" in result.output


def test_chrome_login_opens_profile(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    """`blog chrome login` 은 설정의 브라우저 값으로 로그인용 크롬을 한 번 연다.

    Given: 예시 설정
    When: blog chrome login 을 부르면
    Then: 종료 코드 0, 설정의 [browser] 로 한 번 열림
    """
    opened: list[BrowserConfig] = []
    monkeypatch.setattr(chrome, "open_for_login", opened.append)

    result = runner.invoke(cli.app, ["chrome", "login"])

    assert result.exit_code == 0
    assert opened == [settings.browser]


def test_chrome_login_reports_failure(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    """크롬을 열지 못하면 이유를 보여 주고 종료 코드 1 이다.

    Given: 실행에 실패하는 크롬
    When: blog chrome login 을 부르면
    Then: 종료 코드 1, 출력에 이유
    """

    def fail(_: BrowserConfig) -> None:
        raise chrome.ChromeError("크롬을 실행하지 못했습니다: [browser] chrome_path")

    monkeypatch.setattr(chrome, "open_for_login", fail)

    result = runner.invoke(cli.app, ["chrome", "login"])

    assert result.exit_code == 1
    assert "[browser] chrome_path" in result.output
