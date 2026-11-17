"""P6 — 떠 있는 세션 크롬(editor_session.py start)에 붙어 에디터 화면을 읽기만 한다. 누르지 않는다.

- 에디터 탭이 없으면 새 탭에서 글쓰기 주소(`{블로그 홈}/postwrite`, 카테고리 없이)로 들어간다
- 접근성 트리(aria snapshot) · HTML · 스크린샷을 poc/out/p6-<시각>-inspect-* 로 남긴다
끝나면 연결만 끊는다 — 크롬은 그대로 (닫기는 editor_session.py stop).

실행: uv run python poc/editor_p6_inspect.py
"""

import time

from editor_common import Recorder, attach_editor
from playwright.sync_api import sync_playwright

from blog_auto.config import load_settings

SETTLE_SECONDS = 3


def main() -> None:
    settings = load_settings()
    recorder = Recorder("p6")
    with sync_playwright() as playwright:
        page = attach_editor(playwright, settings)
        time.sleep(SETTLE_SECONDS)
        recorder.save_text("inspect-aria.yaml", page.locator("body").aria_snapshot())
        recorder.save_text("inspect.html", page.content())
        shot = recorder.screenshot(page, "inspect.png")
        print(f"url={page.url} title={page.title()!r}")
        print(f"저장: {shot}")


if __name__ == "__main__":
    main()
