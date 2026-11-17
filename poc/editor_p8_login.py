"""P8 — 로그인 유지 · 로그인 화면 판별 (docs/POC.md P8). 아무것도 누르지 않는다.

- run1 · run2: 전용 프로필로 띄움 → 블로그 홈의 「글쓰기」 링크 주소를 읽음 → 그 주소로 이동 → 닫음.
  두 번 반복해 재시작 후 유지를 본다
- logged-out: 새 임시 프로필(로그인 안 됨)로 같은 글쓰기 주소에 가서 어디로 넘어가는지.
  전용 프로필의 로그인은 건드리지 않음
쿠키는 이름 · 도메인 · 만료만 남긴다 (값은 남기지 않음). 결과는 poc/out/p8-<시각>-*.

실행: uv run python poc/editor_p8_login.py
"""

import shutil
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from editor_common import Recorder, blog_home, pause
from playwright.sync_api import BrowserContext, Page, Playwright, sync_playwright

from blog_auto.browser import chrome
from blog_auto.config import BrowserConfig, Settings, load_settings

SETTLE_SECONDS = 4
COOKIE_URLS = ["https://naver.com", "https://blog.naver.com", "https://nid.naver.com"]


def _cookie_facts(context: BrowserContext) -> list[dict[str, Any]]:
    return [
        {"name": cookie.get("name"), "domain": cookie.get("domain"), "expires": cookie.get("expires")}
        for cookie in context.cookies(COOKIE_URLS)
    ]


def _write_links(page: Page) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for frame in page.frames:
        links = frame.get_by_role("link").filter(has_text="글쓰기")
        for index in range(links.count()):
            link = links.nth(index)
            href = link.get_attribute("href")
            found.append(
                {
                    "frame": frame.url,
                    "text": " ".join(link.inner_text().split()),
                    "href": href,
                    "absolute": urljoin(frame.url, href) if href else None,
                    "target": link.get_attribute("target"),
                    "onclick": link.get_attribute("onclick"),
                }
            )
    return found


def _visit(page: Page, url: str, settings: Settings) -> dict[str, Any]:
    pause(settings)
    response = page.goto(url, wait_until="load")
    time.sleep(SETTLE_SECONDS)
    return {
        "requested": url,
        "status": response.status if response else None,
        "final": page.url,
        "title": page.title(),
        "frames": [frame.url for frame in page.frames],
    }


def _logged_in_run(playwright: Playwright, settings: Settings, recorder: Recorder, name: str) -> dict[str, Any]:
    with chrome.chrome_session(playwright, settings.browser) as browser:
        context = browser.contexts[0]
        page = context.new_page()
        home = _visit(page, blog_home(settings), settings)
        links = _write_links(page)
        recorder.screenshot(page, f"{name}-blog.png")
        result: dict[str, Any] = {"home": home, "write_links": links, "cookies": _cookie_facts(context)}
        write_url = next((link["absolute"] for link in links if link["absolute"]), None)
        if write_url is not None:
            result["write"] = _visit(page, write_url, settings)
            recorder.screenshot(page, f"{name}-write.png")
        return result


def _logged_out_run(playwright: Playwright, settings: Settings, recorder: Recorder, write_url: str) -> dict[str, Any]:
    temp_profile = Path(tempfile.mkdtemp(prefix="blog-auto-p8-"))
    config: BrowserConfig = settings.browser.model_copy(update={"profile_dir": temp_profile})
    try:
        with chrome.chrome_session(playwright, config) as browser:
            context = browser.contexts[0]
            page = context.new_page()
            result = {"write": _visit(page, write_url, settings), "cookies": _cookie_facts(context)}
            recorder.screenshot(page, "logged-out-write.png")
            recorder.save_text("logged-out-write.html", page.content())
            return result
    finally:
        shutil.rmtree(temp_profile, ignore_errors=True)


def main() -> None:
    settings = load_settings()
    recorder = Recorder("p8")
    with sync_playwright() as playwright:
        runs = {name: _logged_in_run(playwright, settings, recorder, name) for name in ("run1", "run2")}
        write_url = runs["run1"].get("write", {}).get("requested")
        if write_url is not None:
            runs["logged-out"] = _logged_out_run(playwright, settings, recorder, write_url)
    path = recorder.save_json("summary.json", runs)
    for name, run in runs.items():
        write = run.get("write", {})
        print(f"{name}: write final={write.get('final')} title={write.get('title')!r}")
    print(f"요약: {path}")


if __name__ == "__main__":
    main()
