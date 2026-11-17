"""P5 — 전용 크롬 + CDP 와 Playwright 기본 launch() 의 자동화 흔적 비교 (docs/POC.md P5).

- CDP: 전용 프로필(로그인됨)을 자동화 옵션 없이 띄워 붙고, 내 블로그 홈에서 잰다
- launch(): 시스템 크롬 + Playwright 가 만드는 새 임시 프로필, about:blank 에서 잰다
  (navigator.webdriver 는 페이지와 무관 — 자동화 표시가 붙은 브라우저로 네이버에 들어가지 않게)
- 자동화 표시줄은 페이지 밖의 크롬 화면이라 스크린샷에 안 찍힘 → 두 창을 띄운 채 기다리는 동안 사람이 눈으로 확인.
  보조 지표로 창 바깥 높이 − 안쪽 높이(표시줄이 있으면 그만큼 큼)를 남긴다
결과는 poc/out/p5-<시각>-*. 두 창은 STOP_FILE 이 생기거나 HOLD_SECONDS 가 지나면 닫힌다.

실행: uv run python poc/editor_p5_cdp.py
"""

import subprocess
import time
from typing import Any

from editor_common import OUT_DIR, Recorder, blog_home, pause, read_chrome_version
from playwright.sync_api import Page, sync_playwright

from blog_auto.browser import chrome
from blog_auto.config import load_settings

HOLD_SECONDS = 600
STOP_FILE = OUT_DIR / "p5.stop"

MEASURE_JS = """() => ({
  webdriver: navigator.webdriver,
  userAgent: navigator.userAgent,
  outerHeight: window.outerHeight,
  innerHeight: window.innerHeight,
})"""


def _measure(page: Page) -> dict[str, Any]:
    measured: dict[str, Any] = page.evaluate(MEASURE_JS)
    measured["chromeUiHeight"] = measured["outerHeight"] - measured["innerHeight"]
    return measured


def _listening(port: int) -> str:
    completed = subprocess.run(
        ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True, check=False
    )
    return completed.stdout


def _hold() -> None:
    STOP_FILE.unlink(missing_ok=True)
    print(f"두 창을 띄워 둡니다 — {STOP_FILE} 가 생기거나 {HOLD_SECONDS}초가 지나면 닫습니다", flush=True)
    deadline = time.monotonic() + HOLD_SECONDS
    while time.monotonic() < deadline and not STOP_FILE.exists():
        time.sleep(1)
    STOP_FILE.unlink(missing_ok=True)


def main() -> None:
    settings = load_settings()
    recorder = Recorder("p5")
    with sync_playwright() as playwright, chrome.chrome_session(playwright, settings.browser) as cdp_browser:
        cdp_context = cdp_browser.contexts[0]
        cdp_version = read_chrome_version(cdp_context)
        cdp_page = cdp_context.new_page()
        pause(settings)
        cdp_page.goto(blog_home(settings), wait_until="domcontentloaded")
        pause(settings)
        cdp = _measure(cdp_page) | {"url": cdp_page.url, "listening": _listening(settings.browser.debug_port)}
        recorder.screenshot(cdp_page, "cdp-blog.png")

        launched = playwright.chromium.launch(channel="chrome", headless=False)
        try:
            launch_context = launched.new_context(no_viewport=True)
            launch_version = read_chrome_version(launch_context)
            launch_page = launch_context.new_page()
            launch_page.goto("about:blank")
            launch = _measure(launch_page)

            recorder.save_text("cdp-chrome-version.txt", cdp_version)
            recorder.save_text("launch-chrome-version.txt", launch_version)
            summary = recorder.save_json("summary.json", {"cdp": cdp, "launch": launch})
            print(f"CDP    webdriver={cdp['webdriver']!r} chromeUiHeight={cdp['chromeUiHeight']}")
            print(f"launch webdriver={launch['webdriver']!r} chromeUiHeight={launch['chromeUiHeight']}")
            print(f"요약: {summary}", flush=True)
            cdp_page.bring_to_front()
            _hold()
        finally:
            launched.close()


if __name__ == "__main__":
    main()
