import socket
from collections.abc import Iterator
from pathlib import Path

import pytest

from blog_auto.browser import chrome
from blog_auto.config import BrowserConfig

CHROME_PATH = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


class FakeProcess:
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
    config = _config(tmp_path, 9333)

    command = chrome.chrome_command(config, debug_port=9333)

    assert command == [
        str(CHROME_PATH),
        f"--user-data-dir={tmp_path}",
        "--no-first-run",
        "--remote-debugging-port=9333",
    ]


def test_login_opens_profile_without_debug_port(tmp_path: Path, spawn: SpawnRecorder) -> None:
    config = _config(tmp_path, _free_port())

    chrome.open_for_login(config)

    assert spawn.commands == [[str(CHROME_PATH), f"--user-data-dir={tmp_path}", "--no-first-run"]]


def test_launch_refuses_locked_profile(tmp_path: Path, spawn: SpawnRecorder) -> None:
    (tmp_path / chrome.PROFILE_LOCK_NAME).symlink_to("host-12345")
    config = _config(tmp_path, _free_port())

    with pytest.raises(chrome.ChromeError, match="이미 열려"):
        chrome.launch(config)

    assert spawn.commands == []


def test_launch_refuses_taken_port(tmp_path: Path, spawn: SpawnRecorder, listening_port: int) -> None:
    config = _config(tmp_path, listening_port)

    with pytest.raises(chrome.ChromeError, match="다른 프로그램"):
        chrome.launch(config)

    assert spawn.commands == []


def test_launch_fails_when_chrome_exits_before_debugger(tmp_path: Path, spawn: SpawnRecorder) -> None:
    config = _config(tmp_path, _free_port())

    with pytest.raises(chrome.ChromeError, match="열기 전에 끝났습니다"):
        chrome.launch(config)

    assert len(spawn.commands) == 1


class QuitRecorder:
    def __init__(self, lock: Path, *, closes: bool) -> None:
        self.lock = lock
        self.closes = closes
        self.requested: list[int] = []

    def __call__(self, pid: int) -> None:
        self.requested.append(pid)
        if self.closes:
            self.lock.unlink()


def _locked(tmp_path: Path, target: str = "host.local-4321") -> tuple[BrowserConfig, Path]:
    lock = tmp_path / chrome.PROFILE_LOCK_NAME
    lock.symlink_to(target)
    return _config(tmp_path, _free_port()), lock


def test_quit_running_asks_the_profile_chrome_to_quit_and_waits_for_the_lock(tmp_path: Path) -> None:
    config, lock = _locked(tmp_path)
    quits = QuitRecorder(lock, closes=True)

    pid = chrome.quit_running(
        config,
        read_command=lambda _: f"{CHROME_PATH} --user-data-dir={tmp_path} --no-first-run",
        request_quit=quits,
    )

    assert pid == 4321
    assert quits.requested == [4321]
    assert not chrome.profile_in_use(tmp_path)


@pytest.mark.parametrize(
    "command",
    [None, "/usr/bin/some-other-program --flag", f"{CHROME_PATH} --user-data-dir=/elsewhere/chrome-profile"],
)
def test_quit_running_leaves_a_process_that_is_not_this_profile_chrome(tmp_path: Path, command: str | None) -> None:
    config, lock = _locked(tmp_path)
    quits = QuitRecorder(lock, closes=True)

    with pytest.raises(chrome.ChromeError, match="끄지 않았습니다"):
        chrome.quit_running(config, read_command=lambda _: command, request_quit=quits)

    assert quits.requested == []


def test_quit_running_does_not_force_kill_when_chrome_stays_open(tmp_path: Path) -> None:
    config, lock = _locked(tmp_path)
    quits = QuitRecorder(lock, closes=False)

    with pytest.raises(chrome.ChromeError, match="강제로 끄지 않았습니다"):
        chrome.quit_running(
            config, read_command=lambda _: f"chrome --user-data-dir={tmp_path}", request_quit=quits, wait_seconds=0.3
        )

    assert quits.requested == [4321]
    assert chrome.profile_in_use(tmp_path)


@pytest.mark.parametrize(("target", "expected"), [("host.local-4321", 4321), ("host-name-77", 77), ("broken", None)])
def test_lock_owner_reads_the_number_after_the_last_hyphen(tmp_path: Path, target: str, expected: int | None) -> None:
    (tmp_path / chrome.PROFILE_LOCK_NAME).symlink_to(target)

    assert chrome.lock_owner(tmp_path) == expected


def test_lock_owner_without_lock_is_none(tmp_path: Path) -> None:
    assert chrome.lock_owner(tmp_path) is None
