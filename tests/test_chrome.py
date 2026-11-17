"""전용 크롬 실행 — 자동화 옵션 없이 띄우고, 프로필 · 포트가 이미 쓰이면 띄우지 않는다."""

import socket
from collections.abc import Iterator
from pathlib import Path

import pytest

from blog_auto.browser import chrome
from blog_auto.config import BrowserConfig

CHROME_PATH = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


class FakeProcess:
    """띄우자마자 끝난 크롬 — 이미 열린 크롬에 넘기고 끝난 경우와 같은 모양."""

    returncode = 0

    def poll(self) -> int:
        return self.returncode


class SpawnRecorder:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str]) -> FakeProcess:
        self.commands.append(command)
        return FakeProcess()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((chrome.DEBUG_HOST, 0))
        return probe.getsockname()[1]


def _config(profile_dir: Path, debug_port: int) -> BrowserConfig:
    return BrowserConfig(
        chrome_path=CHROME_PATH, profile_dir=profile_dir, debug_port=debug_port, delay_ms_min=0, delay_ms_max=0
    )


@pytest.fixture
def spawn(monkeypatch: pytest.MonkeyPatch) -> SpawnRecorder:
    recorder = SpawnRecorder()
    monkeypatch.setattr(chrome, "_spawn", recorder)
    return recorder


@pytest.fixture
def listening_port() -> Iterator[int]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind((chrome.DEBUG_HOST, 0))
        server.listen()
        yield server.getsockname()[1]


def test_debug_command_is_plain_chrome_with_port(tmp_path: Path) -> None:
    """디버깅용 실행 명령은 프로필 · 첫 실행 생략 · 포트뿐이다 — 자동화 옵션이 붙지 않는다 (D60).

    Given: 프로필 폴더와 포트 9333
    When: 디버깅 포트를 넣어 실행 명령을 만들면
    Then: 정확히 네 칸 — 크롬 경로, --user-data-dir, --no-first-run, --remote-debugging-port
    """
    config = _config(tmp_path, 9333)

    command = chrome.chrome_command(config, debug_port=9333)

    assert command == [
        str(CHROME_PATH),
        f"--user-data-dir={tmp_path}",
        "--no-first-run",
        "--remote-debugging-port=9333",
    ]


def test_login_opens_profile_without_debug_port(tmp_path: Path, spawn: SpawnRecorder) -> None:
    """로그인 창은 디버깅 포트를 열지 않는다 — 사람이 로그인하는 동안 다른 프로세스가 조종할 수 없게.

    Given: 프로필 폴더
    When: 로그인용으로 크롬을 열면
    Then: 크롬 경로 · 프로필 · 첫 실행 생략만으로 한 번 띄운다
    """
    config = _config(tmp_path, _free_port())

    chrome.open_for_login(config)

    assert spawn.commands == [[str(CHROME_PATH), f"--user-data-dir={tmp_path}", "--no-first-run"]]


def test_launch_refuses_locked_profile(tmp_path: Path, spawn: SpawnRecorder) -> None:
    """프로필 잠금이 있으면 띄우지 않는다 — 새 실행은 기존 창에 넘기고 끝나 포트가 열리지 않는다.

    Given: 프로필에 대상이 없는 잠금 링크(macOS 크롬이 만드는 모양)
    When: 디버깅용으로 띄우면
    Then: ChromeError, 크롬을 실행하지 않음
    """
    (tmp_path / chrome.PROFILE_LOCK_NAME).symlink_to("host-12345")
    config = _config(tmp_path, _free_port())

    with pytest.raises(chrome.ChromeError, match="이미 열려"):
        chrome.launch(config)

    assert spawn.commands == []


def test_launch_refuses_taken_port(tmp_path: Path, spawn: SpawnRecorder, listening_port: int) -> None:
    """디버깅 포트를 누가 이미 쓰고 있으면 띄우지 않는다 — 남의 브라우저에 붙지 않게.

    Given: 그 포트에서 듣고 있는 다른 프로그램
    When: 디버깅용으로 띄우면
    Then: ChromeError, 크롬을 실행하지 않음
    """
    config = _config(tmp_path, listening_port)

    with pytest.raises(chrome.ChromeError, match="다른 프로그램"):
        chrome.launch(config)

    assert spawn.commands == []


def test_launch_fails_when_chrome_exits_before_debugger(tmp_path: Path, spawn: SpawnRecorder) -> None:
    """크롬이 포트를 열기 전에 끝나면 기다리지 않고 실패한다.

    Given: 잠금 · 포트는 비었지만 띄우자마자 끝나는 크롬
    When: 디버깅용으로 띄우면
    Then: ChromeError, 실행은 한 번
    """
    config = _config(tmp_path, _free_port())

    with pytest.raises(chrome.ChromeError, match="열기 전에 끝났습니다"):
        chrome.launch(config)

    assert len(spawn.commands) == 1
