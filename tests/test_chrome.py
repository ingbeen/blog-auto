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


# ---------------------------------------------------------------- 사람이 켜 둔 전용 크롬 끄기 (D119)


class QuitRecorder:
    """종료를 요청한 프로세스 번호를 적고, closes 면 크롬이 닫히듯 잠금 링크를 지운다."""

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
    """잠금 링크의 프로세스가 이 프로필로 띄운 크롬이면 ⌘Q 처럼 종료를 요청하고 잠금이 풀릴 때까지 기다린다.

    Given: 「host.local-4321」 잠금, 4321 의 실행 줄에 이 프로필의 --user-data-dir, 요청을 받으면 닫히는 크롬
    When: 끄면
    Then: 4321 에 종료 요청 한 번, 돌려준 번호 4321, 잠금 없음
    """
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
    """남은 잠금의 번호를 다른 프로그램이 물려받았을 수 있다 — 이 프로필의 크롬이 아니면 종료를 요청하지 않는다.

    Given: 잠금의 번호가 가리키는 프로세스가 없음 · 다른 프로그램 · 다른 프로필의 크롬
    When: 끄면
    Then: ChromeError, 종료 요청 없음
    """
    config, lock = _locked(tmp_path)
    quits = QuitRecorder(lock, closes=True)

    with pytest.raises(chrome.ChromeError, match="끄지 않았습니다"):
        chrome.quit_running(config, read_command=lambda _: command, request_quit=quits)

    assert quits.requested == []


def test_quit_running_does_not_force_kill_when_chrome_stays_open(tmp_path: Path) -> None:
    """경계: 정해진 시간 안에 닫히지 않으면(나가기 확인 창 등) 강제로 끄지 않고 멈춘다 — 강제 종료는 잠금을 남긴다.

    Given: 요청을 받아도 닫히지 않는 크롬, 기다림 0.3초
    When: 끄면
    Then: ChromeError(「강제로 끄지 않았습니다」), 종료 요청은 한 번뿐, 잠금은 그대로
    """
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
    """잠금 링크 「호스트 이름-프로세스 번호」에서 번호를 읽는다 — 호스트 이름에 「-」가 있어도 마지막 것 뒤.

    Given: 링크 대상 「host.local-4321」 · 「host-name-77」 · 번호 없는 「broken」
    When: 읽으면
    Then: 4321 · 77 · None
    """
    (tmp_path / chrome.PROFILE_LOCK_NAME).symlink_to(target)

    assert chrome.lock_owner(tmp_path) == expected


def test_lock_owner_without_lock_is_none(tmp_path: Path) -> None:
    """경계: 잠금이 없으면 None.

    Given: 빈 프로필 폴더
    When: 읽으면
    Then: None
    """
    assert chrome.lock_owner(tmp_path) is None
