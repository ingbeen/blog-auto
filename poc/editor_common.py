"""PoC 공용 (03 단계 P5 ~ P8) — 설정 · 실행 시각이 붙은 결과 저장 · 사람 속도 대기. 운영 코드가 아니다."""

import json
import random
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import BrowserContext, Page, Playwright

from blog_auto.browser import chrome
from blog_auto.config import REPO_ROOT, Settings

OUT_DIR = REPO_ROOT / "poc" / "out"
NAVER_BLOG = "https://blog.naver.com"
# 로그인 안 된 프로필로 글쓰기 주소에 가면 이 호스트의 로그인 화면으로 넘어감 (P8)
LOGIN_HOST = "nid.naver.com"

_rng = random.Random()


def run_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


class Recorder:
    """poc/out/<항목>-<실행 시각>-<이름> — 다시 돌려도 앞 결과가 남게 (02 P1 에서 재실행이 원문을 덮어씀)."""

    def __init__(self, item: str) -> None:
        self.prefix = f"{item}-{run_stamp()}"

    def path(self, name: str) -> Path:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        return OUT_DIR / f"{self.prefix}-{name}"

    def save_text(self, name: str, text: str) -> Path:
        path = self.path(name)
        path.write_text(text, encoding="utf-8")
        return path

    def save_json(self, name: str, value: Any) -> Path:
        return self.save_text(name, json.dumps(value, ensure_ascii=False, indent=2) + "\n")

    def screenshot(self, page: Page, name: str, *, full_page: bool = False) -> Path:
        path = self.path(name)
        page.screenshot(path=path, full_page=full_page)
        return path


def pause(settings: Settings) -> None:
    delay_ms = _rng.randint(settings.browser.delay_ms_min, settings.browser.delay_ms_max)
    time.sleep(delay_ms / 1000)


def blog_home(settings: Settings) -> str:
    return f"{NAVER_BLOG}/{settings.blog.blog_id}"


def editor_url(settings: Settings) -> str:
    # 블로그 홈의 「글쓰기」 링크는 `{홈}/postwrite?categoryNo=<보던 카테고리>` — 카테고리 없이 들어간다 (P8)
    return f"{blog_home(settings)}/postwrite"


def attach_editor(playwright: Playwright, settings: Settings) -> Page:
    """세션 크롬에 붙어 에디터 탭을 돌려준다 — 없으면 새 탭으로 연다. 연결은 playwright 가 끝날 때 끊긴다."""
    browser = chrome.connect(playwright, settings.browser)
    context = browser.contexts[0]
    for page in context.pages:
        if "/postwrite" in page.url:
            return page
    page = context.new_page()
    pause(settings)
    page.goto(editor_url(settings), wait_until="load")
    if urlparse(page.url).hostname == LOGIN_HOST:
        raise SystemExit(f"로그인 화면으로 넘어갔습니다({page.url}) — 멈춥니다. docs/SETUP.md §5 로 다시 로그인하세요")
    return page


def read_chrome_version(context: BrowserContext) -> str:
    # chrome://version 의 명령줄 · 프로필 경로 — 자동화 옵션이 붙었는지 본다
    page = context.new_page()
    try:
        page.goto("chrome://version")
        return page.locator("body").inner_text()
    finally:
        page.close()
