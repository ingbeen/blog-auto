"""PoC 크롬 세션 — 실험하는 동안 전용 크롬을 한 번 띄워 두고, 짧은 스크립트가 붙었다 떨어진다 (P6 · P7).

  start   디버깅 포트로 전용 크롬을 띄우고 바로 돌아온다 (크롬은 계속 떠 있음)
  stop    붙어서 Browser.close 로 닫고, 포트 · 프로필 잠금이 풀렸는지 확인한다
  status  포트 · 프로필 잠금 상태

포트가 열린 동안 같은 PC 의 다른 프로세스가 로그인된 브라우저를 조종할 수 있다 — 실험이 끝나면 반드시 stop.

실행: uv run python poc/editor_session.py start|stop|status
"""

import sys

from playwright.sync_api import sync_playwright

from blog_auto.browser import chrome
from blog_auto.config import load_settings


def main(command: str) -> None:
    config = load_settings().browser
    if command == "start":
        process = chrome.launch(config)
        print(f"전용 크롬을 띄웠습니다 — pid {process.pid}, {chrome.debugger_endpoint(config)}")
    elif command == "stop":
        if not chrome.port_in_use(config.debug_port):
            print(f"포트 {config.debug_port} 가 닫혀 있습니다 — 닫을 크롬이 없습니다")
            return
        with sync_playwright() as playwright:
            chrome.close(chrome.connect(playwright, config), config)
        print(f"닫았습니다 — 포트 {config.debug_port} 닫힘, 프로필 잠금 없음")
    elif command == "status":
        print(f"포트 {config.debug_port} 열림: {chrome.port_in_use(config.debug_port)}")
        print(f"프로필 잠금: {chrome.profile_in_use(config.profile_dir)}")
    else:
        sys.exit("start | stop | status 중 하나를 주세요")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
