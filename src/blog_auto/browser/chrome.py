"""전용 크롬 — 띄우기 · CDP 연결 · 닫기 (DESIGN §7.6). publisher · style 이 같이 쓴다."""

import os
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
from playwright.sync_api import Browser, Playwright
from playwright.sync_api import Error as PlaywrightError

from blog_auto.config import BrowserConfig

DEBUG_HOST = "127.0.0.1"
STARTUP_TIMEOUT_SECONDS = 20
SHUTDOWN_TIMEOUT_SECONDS = 20
POLL_INTERVAL_SECONDS = 0.25
# 크롬이 프로필을 쓰는 동안 두는 잠금 (macOS 에서는 대상이 없는 심볼릭 링크)
PROFILE_LOCK_NAME = "SingletonLock"


class ChromeError(Exception):
    """전용 크롬을 띄우거나 닫지 못함 — 메시지를 사용자에게 그대로 보여 준다."""


def chrome_command(config: BrowserConfig, *, debug_port: int | None) -> list[str]:
    # 자동화 옵션(--enable-automation 등)은 붙이지 않음 — 자동화 표시줄 · navigator.webdriver 가 남음 (D60)
    command = [str(config.chrome_path), f"--user-data-dir={config.profile_dir}", "--no-first-run"]
    if debug_port is not None:
        command.append(f"--remote-debugging-port={debug_port}")
    return command


def debugger_endpoint(config: BrowserConfig) -> str:
    return f"http://{DEBUG_HOST}:{config.debug_port}"


def open_for_login(config: BrowserConfig) -> None:
    # 사람이 로그인하는 창 — 디버깅 포트를 열지 않음
    _spawn(chrome_command(config, debug_port=None))


def launch(config: BrowserConfig) -> subprocess.Popen[bytes]:
    if profile_in_use(config.profile_dir):
        raise ChromeError(
            f"전용 프로필을 쓰는 크롬이 이미 열려 있습니다: {config.profile_dir}\n"
            "→ 그 크롬 창을 모두 닫은 뒤 다시 실행하세요. "
            f"열린 창이 없는데도 이 메시지가 나오면 이전 크롬이 비정상 종료된 것이니 {PROFILE_LOCK_NAME} 를 확인하세요"
        )
    # 남이 연 포트에 붙으면 엉뚱한 브라우저(평소 쓰는 크롬일 수도)를 조종하게 됨
    if port_in_use(config.debug_port):
        raise ChromeError(
            f"디버깅 포트 {config.debug_port} 를 다른 프로그램이 쓰고 있습니다\n"
            f"→ lsof -nP -iTCP:{config.debug_port} -sTCP:LISTEN 로 확인하고 닫거나, "
            "config.toml 의 [browser] debug_port 를 바꾸세요"
        )
    process = _spawn(chrome_command(config, debug_port=config.debug_port))
    _wait_for_debugger(process, config)
    return process


def connect(playwright: Playwright, config: BrowserConfig) -> Browser:
    return playwright.chromium.connect_over_cdp(debugger_endpoint(config))


def close(browser: Browser, config: BrowserConfig) -> None:
    # browser.close() 는 CDP 연결이면 연결만 끊고 크롬은 남김 (Playwright 문서 class-browser) → Browser.close 로 종료
    try:
        browser.new_browser_cdp_session().send("Browser.close")
    except PlaywrightError:
        pass  # 크롬이 닫히며 연결이 먼저 끊길 수 있음 — 닫혔는지는 아래에서 포트 · 잠금으로 확인
    _wait_until_closed(config)


@contextmanager
def chrome_session(playwright: Playwright, config: BrowserConfig) -> Iterator[Browser]:
    process = launch(config)
    try:
        browser = connect(playwright, config)
    except BaseException:
        _terminate(process)
        raise
    try:
        yield browser
    finally:
        close(browser, config)


def profile_in_use(profile_dir: Path) -> bool:
    # lexists — 잠금은 대상이 없는 링크라 exists() 로는 안 보임
    return os.path.lexists(profile_dir / PROFILE_LOCK_NAME)


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(POLL_INTERVAL_SECONDS)
        return probe.connect_ex((DEBUG_HOST, port)) == 0


def _spawn(command: list[str]) -> subprocess.Popen[bytes]:
    try:
        # 새 세션 — 이 명령을 띄운 터미널이 닫혀도 크롬이 같이 죽지 않게
        return subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        raise ChromeError(
            f"크롬을 실행하지 못했습니다: {command[0]}\n→ config.toml 의 [browser] chrome_path 를 확인하세요 ({exc})"
        ) from exc


def _wait_for_debugger(process: subprocess.Popen[bytes], config: BrowserConfig) -> None:
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ChromeError(
                f"크롬이 디버깅 포트를 열기 전에 끝났습니다 (종료 코드 {process.returncode})\n"
                "→ 같은 프로필의 크롬이 이미 떠 있으면 새 실행은 그 창에 넘기고 끝납니다. "
                "크롬 창을 모두 닫고 다시 실행하세요"
            )
        try:
            if httpx.get(f"{debugger_endpoint(config)}/json/version", timeout=1.0).is_success:
                return
        except httpx.TransportError:
            pass  # 아직 포트가 안 열림
        time.sleep(POLL_INTERVAL_SECONDS)
    _terminate(process)
    raise ChromeError(
        f"크롬이 {STARTUP_TIMEOUT_SECONDS}초 안에 디버깅 포트 {config.debug_port} 를 열지 않아 종료했습니다\n"
        "→ 크롬을 직접 열어 프로필 · 업데이트 안내 창이 막고 있지 않은지 확인하세요"
    )


def _wait_until_closed(config: BrowserConfig) -> None:
    deadline = time.monotonic() + SHUTDOWN_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if not port_in_use(config.debug_port) and not profile_in_use(config.profile_dir):
            return
        time.sleep(POLL_INTERVAL_SECONDS)
    raise ChromeError(
        f"크롬이 {SHUTDOWN_TIMEOUT_SECONDS}초 안에 닫히지 않았습니다 — "
        f"디버깅 포트 {config.debug_port} 가 열려 있을 수 있습니다\n"
        f"→ 전용 프로필 크롬 창을 직접 닫고 lsof -nP -iTCP:{config.debug_port} -sTCP:LISTEN 로 닫혔는지 확인하세요"
    )


def _terminate(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=SHUTDOWN_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
