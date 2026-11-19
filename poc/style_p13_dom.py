"""P13 — 스타일 추출기의 DOM 확인 (docs/POC.md P13). 운영 코드가 아니다.

- viewer: 빈 임시 프로필(로그인 없음)로 RSS 와 글 1 ~ 2편(모바일 주소, 390px 폭)을 읽는다. 아무것도 누르지 않는다.
  블로그가 아닌 호스트(로그인 · 보안 확인 등)로 넘어가면 그 자리에서 멈춘다
- panel: 전용 프로필(내 계정)로 글쓰기 화면에 들어가 스티커 패널의 팩 탭 · 스티커 이름표 · 그림 주소를 읽는다.
  「스티커 추가」 · 팩 탭 · 「팝업 닫기」만 safe_click 으로 누른다. 글은 쓰지 않는다.
  닫은 뒤 새 탭으로 다시 들어가 이어쓰기 팝업이 뜨는지 본다 (뜨면 누르지 않고 알린다)
결과는 poc/out/p13-<시각>-* (git 제외 — 남의 글 원문이 들어간다).

실행: uv run python poc/style_p13_dom.py viewer [--blog-id smy375] [--count 2]
      uv run python poc/style_p13_dom.py panel
"""

import argparse
import random
import re
import shutil
import tempfile
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from editor_common import Recorder, pause
from playwright.sync_api import Page, Playwright, ViewportSize, sync_playwright

from blog_auto.browser import chrome
from blog_auto.config import BrowserConfig, Settings, load_settings
from blog_auto.publisher.editor import SIDEBAR_CLOSE, STICKER_OPEN
from blog_auto.publisher.guard import safe_click
from blog_auto.publisher.session import Entry, open_editor

RSS_URL = "https://rss.blog.naver.com/{blog_id}.xml"
MOBILE_POST_URL = "https://m.blog.naver.com/{blog_id}/{log_no}"
READ_HOSTS = frozenset({"rss.blog.naver.com", "m.blog.naver.com", "blog.naver.com"})
MOBILE_VIEWPORT: ViewportSize = {"width": 390, "height": 844}
# 글 사이 사람 속도 대기 — 운영 값은 2단계에서 설정으로 정한다
VISIT_WAIT_SECONDS = (10, 30)
SETTLE_SECONDS = 4
HTML_EXCERPT_CHARS = 4000
PANEL_TIMEOUT_SECONDS = 10
PACK_LABEL = re.compile(r"^[A-Za-z0-9_]+$")
ITEM_LABEL = re.compile(r"^[A-Za-z0-9_]+-\d+$")

_rng = random.Random()

# 글 화면의 본문 구조 — 컴포넌트 종류 · 종류마다 첫 예시 HTML · 스티커 속성 · 문단 줄 · 글꼴
VIEWER_JS = """
([excerptChars]) => {
  const count = (selector) => document.querySelectorAll(selector).length;
  const result = {
    href: location.href,
    title: document.title,
    userAgent: navigator.userAgent,
    innerWidth: window.innerWidth,
    devicePixelRatio: window.devicePixelRatio,
    containers: {
      "se-main-container": count(".se-main-container"),
      "#postViewArea": count("#postViewArea"),
      ".se_component_wrap": count(".se_component_wrap"),
      ".se-title-text": count(".se-title-text"),
    },
  };
  const titleText = document.querySelector(".se-title-text");
  result.postTitle = titleText ? titleText.innerText : null;
  const root = document.querySelector(".se-main-container");
  if (!root) return result;
  result.rootWidth = root.clientWidth;

  const typeOf = (el) => Array.from(el.classList).filter((c) => /^se-[A-Za-z]+$/.test(c) && c !== "se-component");
  const components = Array.from(root.querySelectorAll(".se-component"));
  const examples = {};
  result.components = components.map((el) => {
    const types = typeOf(el);
    const key = types.join(" ") || "(none)";
    if (!(key in examples)) examples[key] = el.outerHTML.slice(0, excerptChars);
    return {
      classes: Array.from(el.classList).join(" "),
      directChild: el.parentElement === root,
      depth: (() => {
        let d = 0;
        for (let p = el.parentElement; p && p !== root; p = p.parentElement) d++;
        return d;
      })(),
      textLength: el.innerText.length,
      paragraphs: el.querySelectorAll("p.se-text-paragraph").length,
    };
  });
  result.examples = examples;

  const attrs = (el) => Object.fromEntries(Array.from(el.attributes).map((a) => [a.name, a.value]));
  result.stickers = Array.from(root.querySelectorAll("[class*=sticker]"))
    .slice(0, 12)
    .map((el) => ({ tag: el.tagName, attrs: attrs(el) }));

  const visualLines = (el) => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const tops = Array.from(range.getClientRects()).filter((r) => r.width > 0).map((r) => r.top).sort((a, b) => a - b);
    let lines = 0;
    let last = null;
    for (const top of tops) { if (last === null || top - last > 4) { lines++; last = top; } }
    return lines;
  };
  const paragraphs = Array.from(root.querySelectorAll(".se-text p.se-text-paragraph"));
  result.paragraphs = paragraphs.map((p) => ({
    text: p.innerText,
    empty: p.innerText.trim() === "",
    align: Array.from(p.classList).find((c) => c.startsWith("se-text-paragraph-align")) || null,
    visualLines: visualLines(p),
    height: Math.round(p.getBoundingClientRect().height),
  }));
  const sample = paragraphs.find((p) => p.innerText.trim() !== "");
  if (sample) {
    const target = sample.querySelector("span") || sample;
    const style = getComputedStyle(target);
    result.font = {
      element: target.tagName + "." + Array.from(target.classList).join("."),
      fontSize: style.fontSize,
      lineHeight: style.lineHeight,
      fontFamily: style.fontFamily,
      letterSpacing: style.letterSpacing,
      wordBreak: style.wordBreak,
      paragraphWidth: sample.clientWidth,
    };
  }
  return result;
}
"""


def _host_or_stop(page: Page, what: str) -> None:
    host = urlparse(page.url).hostname
    if host not in READ_HOSTS:
        raise SystemExit(f"{what}: 블로그가 아닌 화면({page.url})으로 넘어갔습니다 — 아무것도 누르지 않고 멈춥니다")


def _human_wait() -> None:
    time.sleep(_rng.uniform(*VISIT_WAIT_SECONDS))


def _read_rss(page: Page, blog_id: str, recorder: Recorder) -> dict[str, Any]:
    url = RSS_URL.format(blog_id=blog_id)
    response = page.goto(url, wait_until="load")
    _host_or_stop(page, "RSS")
    body = response.text() if response is not None else ""
    recorder.save_text("rss.xml", body)
    items: list[dict[str, str | None]] = []
    try:
        channel = ElementTree.fromstring(body).find("channel")
        for item in [] if channel is None else channel.findall("item"):
            items.append(
                {
                    "title": item.findtext("title"),
                    "link": item.findtext("link"),
                    "pubDate": item.findtext("pubDate"),
                    "category": item.findtext("category"),
                }
            )
    except ElementTree.ParseError as exc:
        return {"url": url, "status": response.status if response else None, "final": page.url, "error": str(exc)}
    return {
        "url": url,
        "status": response.status if response else None,
        "final": page.url,
        "content_type": response.headers.get("content-type") if response else None,
        "item_count": len(items),
        "items": items,
    }


def _log_no(link: str | None) -> str | None:
    if link is None:
        return None
    segments = [segment for segment in urlparse(link).path.split("/") if segment]
    return segments[-1] if segments and segments[-1].isdigit() else None


def _read_post(page: Page, blog_id: str, log_no: str, recorder: Recorder) -> dict[str, Any]:
    url = MOBILE_POST_URL.format(blog_id=blog_id, log_no=log_no)
    response = page.goto(url, wait_until="load")
    _host_or_stop(page, f"글 {log_no}")
    time.sleep(SETTLE_SECONDS)
    facts: dict[str, Any] = page.evaluate(VIEWER_JS, [HTML_EXCERPT_CHARS])
    facts["requested"] = url
    facts["status"] = response.status if response else None
    recorder.screenshot(page, f"post-{log_no}.png", full_page=True)
    root = page.locator(".se-main-container")
    if root.count() == 1:
        recorder.save_text(f"post-{log_no}-container.html", root.evaluate("el => el.outerHTML"))
    recorder.save_text(f"post-{log_no}-page.html", page.content())
    recorder.save_json(f"post-{log_no}.json", facts)
    return facts


def viewer(playwright: Playwright, settings: Settings, recorder: Recorder, blog_id: str, count: int) -> None:
    temp_profile = Path(tempfile.mkdtemp(prefix="blog-auto-p13-"))
    config: BrowserConfig = settings.browser.model_copy(update={"profile_dir": temp_profile})
    try:
        with chrome.chrome_session(playwright, config) as browser:
            page = browser.contexts[0].new_page()
            page.set_viewport_size(MOBILE_VIEWPORT)
            rss = _read_rss(page, blog_id, recorder)
            recorder.save_json("rss.json", rss)
            print(f"RSS {rss['url']} → {rss.get('final')} · 상태 {rss.get('status')} · 항목 {rss.get('item_count')}")
            log_nos = [no for no in (_log_no(item.get("link")) for item in rss.get("items", [])) if no][:count]
            for log_no in log_nos:
                _human_wait()
                facts = _read_post(page, blog_id, log_no, recorder)
                kinds = sorted({component["classes"] for component in facts.get("components", [])})
                print(f"글 {log_no}: {facts.get('href')} · 컨테이너 {facts.get('containers')} · 컴포넌트 종류 {kinds}")
    finally:
        shutil.rmtree(temp_profile, ignore_errors=True)


def _panel_buttons(page: Page, pattern: re.Pattern[str]) -> list[str]:
    buttons = page.get_by_role("button", name=pattern)
    return [
        name
        for index in range(buttons.count())
        if (name := buttons.nth(index).get_attribute("aria-label") or buttons.nth(index).inner_text().strip())
    ]


def _wait_for(check: Any, timeout: float = PANEL_TIMEOUT_SECONDS) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.5)
    return False


def _read_pack(page: Page, pack: str, recorder: Recorder) -> dict[str, Any]:
    items = page.get_by_role("button", name=re.compile("^" + re.escape(pack) + r"-\d+$"))
    _wait_for(lambda: items.count() > 0)
    first: list[dict[str, Any]] = []
    for index in range(min(items.count(), 3)):
        item = items.nth(index)
        first.append(
            {
                "aria-label": item.get_attribute("aria-label"),
                "text": item.inner_text().strip(),
                "img_src": [img.get_attribute("src") for img in item.locator("img").all()],
                "html": item.evaluate("el => el.outerHTML")[:HTML_EXCERPT_CHARS],
            }
        )
    panel = items.first.locator("xpath=ancestor::*[contains(@class,'sticker')][1]")
    if items.count() > 0 and panel.count() == 1:
        panel.screenshot(path=recorder.path(f"panel-{pack}.png"))
    return {"item_count": items.count(), "first_items": first}


def panel(playwright: Playwright, settings: Settings, recorder: Recorder) -> None:
    rules = settings.publisher
    summary: dict[str, Any] = {}
    with chrome.chrome_session(playwright, settings.browser) as browser:
        context = browser.contexts[0]
        page, entry = open_editor(context, blog_id=settings.blog.blog_id)
        summary["entry"] = entry.value
        if entry is not Entry.READY:
            recorder.screenshot(page, "entry.png")
            recorder.save_json("panel.json", summary)
            raise SystemExit(f"글쓰기 화면이 아닙니다({entry.value}, {page.url}) — 아무것도 누르지 않고 멈춥니다")
        pause(settings)
        safe_click(page, STICKER_OPEN, rules)
        # 패널을 연 직후에는 팩 탭이 아직 없다 (08 확인)
        _wait_for(lambda: len(_panel_buttons(page, ITEM_LABEL)) > 0)
        packs = _panel_buttons(page, PACK_LABEL)
        summary["packs"] = packs
        summary["selected_items"] = _panel_buttons(page, ITEM_LABEL)[:5]
        summary["by_pack"] = {}
        for pack in packs:
            pause(settings)
            safe_click(page, pack, rules)
            summary["by_pack"][pack] = _read_pack(page, pack, recorder)
            print(f"팩 {pack}: 스티커 {summary['by_pack'][pack]['item_count']}개")
        recorder.screenshot(page, "panel-open.png")
        pause(settings)
        safe_click(page, SIDEBAR_CLOSE, rules)
        page.close()
        # 글을 쓰지 않고 닫은 탭이 이어쓰기 팝업을 남기는지
        pause(settings)
        again, again_entry = open_editor(context, blog_id=settings.blog.blog_id)
        summary["reentry"] = again_entry.value
        recorder.screenshot(again, "reentry.png")
        again.close()
    path = recorder.save_json("panel.json", summary)
    print(f"팩 {len(summary['packs'])}개 · 다시 들어간 화면 {summary['reentry']} · 요약 {path}")


TABS_JS = """
() => {
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return [Math.round(r.left), Math.round(r.top), Math.round(r.width)];
  };
  const tab = document.querySelector("button.se-tab-button");
  if (!tab) return null;
  let strip = tab.parentElement;
  for (let i = 0; i < 4 && strip && strip.parentElement; i++) strip = strip.parentElement;
  const buttons = Array.from(strip.querySelectorAll("button")).map((b) => ({
    cls: b.className, label: b.getAttribute("aria-label"), title: b.getAttribute("title"),
    text: b.innerText.trim(), blind: (b.querySelector(".se-blind") || {}).textContent || null,
    disabled: b.disabled, box: box(b),
  }));
  const panel = tab.closest("[class*=sidebar]") || strip;
  return { stripClass: strip.className, stripBox: box(strip), panelBox: box(panel), buttons,
           html: strip.outerHTML.slice(0, 6000) };
}
"""


def tabs(playwright: Playwright, settings: Settings, recorder: Recorder) -> None:
    """팩 탭 줄(넘김 줄)의 구조 — 탭 · 화살표 버튼의 이름표와 위치. 「스티커 추가」 · 「팝업 닫기」만 누른다."""
    rules = settings.publisher
    with chrome.chrome_session(playwright, settings.browser) as browser:
        page, entry = open_editor(browser.contexts[0], blog_id=settings.blog.blog_id)
        if entry is not Entry.READY:
            raise SystemExit(f"글쓰기 화면이 아닙니다({entry.value}) — 아무것도 누르지 않고 멈춥니다")
        pause(settings)
        safe_click(page, STICKER_OPEN, rules)
        _wait_for(lambda: len(_panel_buttons(page, ITEM_LABEL)) > 0)
        facts = page.evaluate(TABS_JS)
        recorder.save_json("tabs.json", facts)
        recorder.screenshot(page, "tabs.png")
        pause(settings)
        safe_click(page, SIDEBAR_CLOSE, rules)
        page.close()
    for button in (facts or {}).get("buttons", []):
        print(button)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("part", choices=["viewer", "panel", "tabs"])
    parser.add_argument("--blog-id", default="smy375")
    parser.add_argument("--count", type=int, default=2)
    args = parser.parse_args()
    settings = load_settings()
    recorder = Recorder("p13")
    with sync_playwright() as playwright:
        if args.part == "viewer":
            viewer(playwright, settings, recorder, args.blog_id, args.count)
        elif args.part == "panel":
            panel(playwright, settings, recorder)
        else:
            tabs(playwright, settings, recorder)
    print(f"결과: {recorder.path('*')}")


if __name__ == "__main__":
    main()
