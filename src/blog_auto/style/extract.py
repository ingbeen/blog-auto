"""스타일 추출 — 남의 블로그 글을 읽기만 해서 본문을 블록 순서대로 샘플로 남긴다 (DESIGN §7.7, docs/POC.md P13).

아무것도 누르지 않는다. 블로그가 아닌 화면(로그인 · 보안 확인 등)으로 넘어가면 남은 글을 읽지 않고 멈춘다.
브라우저 쪽은 주입 가능한 읽개(`PostReader`)다 — 실제는 임시 프로필 크롬, 테스트는 가짜.
"""

import json
import re
import shutil
import tempfile
import time
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Page, ViewportSize, sync_playwright

from blog_auto.browser import chrome
from blog_auto.config import Settings
from blog_auto.runlog import RunLog
from blog_auto.style.sample import (
    ComponentType,
    FontFacts,
    Sample,
    SampleComponent,
    SampleLine,
    StickerRef,
    sample_file,
    write_sample,
)

RSS_URL = "https://rss.blog.naver.com/{blog_id}.xml"
MOBILE_POST_URL = "https://m.blog.naver.com/{blog_id}/{log_no}"
POST_HOSTS = frozenset({"blog.naver.com", "m.blog.naver.com"})
READ_HOSTS = POST_HOSTS | {"rss.blog.naver.com"}
POST_VIEW_PATHS = frozenset({"/PostView.naver", "/PostView.nhn"})
BLOG_ID = re.compile(r"^[A-Za-z0-9_-]+$")
LOG_NO = re.compile(r"^\d+$")
PACK_CODE = re.compile(r"^[A-Za-z0-9_]+$")
# 화면에 보이지 않는 글자 — 빈 줄은 \u200b 하나만 든 문단이다 (P13)
INVISIBLE = re.compile("[\u200b\ufeff]")
ALIGN_PREFIX = "se-text-paragraph-align-"
# 모바일 화면 — 미리보기 모바일 폭(templates/preview.html)과 같은 390px 에서 줄 접힘을 잰다 (D37)
MOBILE_VIEWPORT: ViewportSize = {"width": 390, "height": 844}
# load 뒤 늦게 그려지는 본문 · 글꼴을 기다림 (P13 은 4초)
SETTLE_SECONDS = 3

# 클래스 → 종류. 앞의 여덟은 글 화면에서 봤고(P13 · smy375 30편),
# 소제목 · 구분선 · 표 · 링크 카드는 에디터 클래스(docs/EDITOR_NOTES.md 4절) — 글 화면에서는 아직 못 봄
COMPONENT_TYPES: Mapping[str, ComponentType] = {
    "se-text": "text",
    "se-quotation": "quote",
    "se-image": "image",
    "se-imageStrip": "image_strip",
    "se-imageGroup": "image_group",
    "se-sticker": "sticker",
    "se-placesMap": "map",
    "se-video": "video",
    "se-sectionTitle": "heading",
    "se-horizontalLine": "divider",
    "se-table": "table",
    "se-oglink": "link",
}

# 본문 컴포넌트를 순서대로 — 정규화는 파이썬 쪽(component_from_raw)에서 한다
EXTRACT_JS = """
() => {
  const containers = document.querySelectorAll(".se-main-container");
  const titles = document.querySelectorAll(".se-title-text");
  const result = {
    containerCount: containers.length,
    title: titles.length === 1 ? titles[0].innerText : null,
    font: null,
    components: [],
    otherChildren: 0,
  };
  if (containers.length !== 1) return result;
  const root = containers[0];
  const visualLines = (el) => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const tops = Array.from(range.getClientRects()).filter((r) => r.width > 0).map((r) => r.top).sort((a, b) => a - b);
    let lines = 0;
    let last = null;
    for (const top of tops) {
      if (last === null || top - last > 4) { lines++; last = top; }
    }
    return lines;
  };
  const lineOf = (p) => ({
    text: p.innerText,
    classes: p.className,
    inlineImage: p.querySelector("img") !== null,
    visualLines: visualLines(p),
  });
  for (const el of Array.from(root.children)) {
    if (!el.classList.contains("se-component")) { result.otherChildren++; continue; }
    const isTable = el.classList.contains("se-table");
    const caption = el.querySelector(".se-caption");
    const sticker = el.querySelector("a.__se_sticker_link");
    result.components.push({
      classes: el.className,
      lines: isTable ? [] : Array.from(el.querySelectorAll("p.se-text-paragraph"))
        .filter((p) => !p.closest(".se-caption")).map(lineOf),
      cells: isTable ? Array.from(el.querySelectorAll("th, td")).map((c) => c.innerText) : [],
      caption: caption ? caption.innerText : null,
      stickerData: sticker ? sticker.getAttribute("data-linkdata") : null,
      links: Array.from(el.querySelectorAll("a[href]"))
        .map((a) => a.getAttribute("href")).filter((h) => h && h !== "#"),
    });
  }
  const sample = Array.from(root.querySelectorAll(".se-text p.se-text-paragraph"))
    .find((p) => p.innerText.replace(/[\\u200b\\ufeff]/g, "").trim() !== "");
  if (sample) {
    const style = getComputedStyle(sample.querySelector("span") || sample);
    result.font = { fontSize: style.fontSize, lineHeight: style.lineHeight, paragraphWidth: sample.clientWidth };
  }
  return result;
}
"""


class ExtractStop(Exception):
    """블로그가 아닌 화면으로 넘어감 — 남은 글을 읽지 않는다. 메시지를 사용자에게 그대로 보여 준다."""


@dataclass(frozen=True)
class PostRef:
    blog_id: str
    log_no: str
    published_at: str | None = None
    category: str | None = None

    @property
    def url(self) -> str:
        # 모바일 주소 — 독자가 보는 390px 화면의 줄 접힘을 잰다 (P13)
        return MOBILE_POST_URL.format(blog_id=self.blog_id, log_no=self.log_no)


def is_read_host(url: str) -> bool:
    return urlparse(url).hostname in READ_HOSTS


def parse_post_url(url: str) -> PostRef:
    """블로그 글 주소 → 블로그 ID · 글번호. PC · 모바일 · PostView 꼴을 받는다."""
    parsed = urlparse(url.strip())
    if parsed.hostname not in POST_HOSTS:
        raise ValueError(f"네이버 블로그 글 주소가 아닙니다: {url} → https://blog.naver.com/<블로그 ID>/<글번호> 꼴로")
    if parsed.path in POST_VIEW_PATHS:
        query = parse_qs(parsed.query)
        blog_id, log_no = query.get("blogId", [""])[0], query.get("logNo", [""])[0]
    else:
        segments = [segment for segment in parsed.path.split("/") if segment]
        blog_id, log_no = (segments[0], segments[1]) if len(segments) == 2 else ("", "")
    if not BLOG_ID.match(blog_id) or not LOG_NO.match(log_no):
        raise ValueError(f"주소에서 블로그 ID · 글번호를 읽지 못했습니다: {url}")
    return PostRef(blog_id=blog_id, log_no=log_no)


def read_url_file(path: Path) -> list[PostRef]:
    """한 줄에 주소 하나 — 빈 줄 · `#` 로 시작하는 줄은 건너뛰고, 같은 글은 한 번만."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"주소 파일을 읽지 못했습니다: {path} — {exc}") from exc
    refs: dict[tuple[str, str], PostRef] = {}
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            ref = parse_post_url(line)
            refs.setdefault((ref.blog_id, ref.log_no), ref)
    if not refs:
        raise ValueError(f"주소 파일에 글 주소가 없습니다: {path}")
    return list(refs.values())


def parse_rss(text: str, blog_id: str) -> list[PostRef]:
    """RSS 항목을 실린 순서(최근 글부터)대로. 그 블로그의 글 주소가 아닌 항목은 버린다."""
    try:
        channel = ElementTree.fromstring(text).find("channel")
    except ElementTree.ParseError as exc:
        raise ValueError(f"RSS 를 XML 로 읽지 못했습니다 — {exc}") from exc
    refs: list[PostRef] = []
    for item in [] if channel is None else channel.findall("item"):
        try:
            ref = parse_post_url(item.findtext("link") or "")
        except ValueError:
            continue
        if ref.blog_id == blog_id:
            refs.append(PostRef(blog_id, ref.log_no, item.findtext("pubDate"), item.findtext("category")))
    return refs


def component_from_raw(raw: Mapping[str, Any]) -> SampleComponent:
    classes = str(raw.get("classes") or "")
    kind = _component_type(classes)
    lines = [line for line in (_line(item) for item in raw.get("lines") or []) if line is not None]
    lines += [SampleLine(text=_clean(str(cell)), align=None, visual_lines=0) for cell in raw.get("cells") or []]
    caption = raw.get("caption")
    return SampleComponent(
        type=kind,
        classes=classes,
        lines=lines,
        caption=None if caption is None else _clean(str(caption)) or None,
        sticker=_sticker(raw.get("stickerData")) if kind == "sticker" else None,
        links=[str(link) for link in raw.get("links") or []],
    )


def _component_type(classes: str) -> ComponentType:
    for name in classes.split():
        if name in COMPONENT_TYPES:
            return COMPONENT_TYPES[name]
    return "other"


def _clean(text: str) -> str:
    return INVISIBLE.sub("", text).strip()


def _line(raw: Mapping[str, Any]) -> SampleLine | None:
    text = _clean(str(raw.get("text") or ""))
    # 그림만 든 줄(협찬 표시 등)은 글자 줄도 빈 줄도 아니다
    if not text and raw.get("inlineImage"):
        return None
    classes = str(raw.get("classes") or "").split()
    align = next((name.removeprefix(ALIGN_PREFIX) for name in classes if name.startswith(ALIGN_PREFIX)), "")
    return SampleLine(text=text, align=align or None, visual_lines=int(raw.get("visualLines") or 0) if text else 0)


def _sticker(data: Any) -> StickerRef | None:
    try:
        parsed = json.loads(data) if isinstance(data, str) else None
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    pack, seq = str(parsed.get("packCode") or ""), str(parsed.get("seq") or "")
    if not PACK_CODE.match(pack) or not seq.isdigit():
        return None
    return StickerRef(pack=pack, seq=int(seq))


@dataclass(frozen=True)
class RawPost:
    final_url: str
    data: Mapping[str, Any]  # EXTRACT_JS 결과
    container_html: str  # 본문 원문 — 본문이 1개가 아니면 ""


def build_sample(ref: PostRef, raw: RawPost, *, extracted_at: str, viewport_width: int) -> Sample:
    font = raw.data.get("font")
    return Sample(
        blog_id=ref.blog_id,
        log_no=ref.log_no,
        url=raw.final_url,
        title=raw.data.get("title"),
        published_at=ref.published_at,
        category=ref.category,
        extracted_at=extracted_at,
        viewport_width=viewport_width,
        font=None
        if not isinstance(font, dict)
        else FontFacts(
            font_size=str(font.get("fontSize")),
            line_height=str(font.get("lineHeight")),
            paragraph_width=int(font.get("paragraphWidth") or 0),
        ),
        components=[component_from_raw(component) for component in raw.data.get("components") or []],
    )


class PostReader(Protocol):
    """브라우저 쪽 — 실제는 임시 프로필 크롬, 테스트는 가짜. 블로그가 아닌 화면이면 ExtractStop."""

    viewport_width: int

    def rss(self, blog_id: str) -> str: ...

    def read(self, ref: PostRef) -> RawPost: ...

    def screenshot(self, path: Path) -> None: ...


@dataclass
class ExtractReport:
    saved: list[str] = field(default_factory=list)
    existing: list[str] = field(default_factory=list)  # 이미 샘플이 있어 다시 방문하지 않은 글
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (글번호, 사유)
    stopped: str | None = None  # 멈춘 까닭 — 남은 글은 읽지 않았다


def extract_posts(
    reader: PostReader,
    refs: Sequence[PostRef],
    directory: Path,
    *,
    run_log: RunLog,
    wait: Callable[[], None],
    screenshot: bool,
    extracted_at: Callable[[], str],
) -> ExtractReport:
    report = ExtractReport()
    visited = False
    for ref in refs:
        if sample_file(directory, ref.log_no).exists():
            report.existing.append(ref.log_no)
            continue
        if visited:
            wait()  # 글 사이 사람 속도 — 첫 글 앞에는 기다리지 않는다
        visited = True
        try:
            raw = reader.read(ref)
        except ExtractStop as exc:
            report.stopped = str(exc)
            run_log.event("extract", "stopped", log_no=ref.log_no, reason=report.stopped)
            reader.screenshot(run_log.run_dir / "last-screen.png")
            break
        count = raw.data.get("containerCount")
        if count != 1:
            reason = f"스마트에디터 ONE 본문이 {count}개 — 옛 에디터 · 비공개 · 지운 글일 수 있음"
            report.skipped.append((ref.log_no, reason))
            run_log.event("extract", "skipped", log_no=ref.log_no, url=raw.final_url, reason=reason)
            continue
        sample = build_sample(ref, raw, extracted_at=extracted_at(), viewport_width=reader.viewport_width)
        write_sample(directory, sample, raw.container_html)
        if screenshot:
            reader.screenshot(directory / f"{ref.log_no}.png")
        report.saved.append(ref.log_no)
        others = [component.classes for component in sample.components if component.type == "other"]
        run_log.event("extract", "saved", log_no=ref.log_no, components=len(sample.components), other=others)
    return report


class ChromeReader:
    """임시 프로필 크롬의 탭 하나 — 이동 · 읽기 · 스크린샷만 한다. 아무것도 누르지 않는다."""

    viewport_width = MOBILE_VIEWPORT["width"]

    def __init__(self, page: Page) -> None:
        self._page = page

    def rss(self, blog_id: str) -> str:
        response = self._page.goto(RSS_URL.format(blog_id=blog_id), wait_until="load")
        self._require_blog_host("RSS")
        if response is None or not response.ok:
            status = None if response is None else response.status
            raise ExtractStop(f"RSS 를 받지 못했습니다 (상태 {status}) → 블로그 ID 「{blog_id}」가 맞는지 확인하세요")
        return response.text()

    def read(self, ref: PostRef) -> RawPost:
        self._page.goto(ref.url, wait_until="load")
        self._require_blog_host(f"글 {ref.log_no}")
        time.sleep(SETTLE_SECONDS)
        self._page.evaluate("document.fonts.ready.then(() => true)")
        data: dict[str, Any] = self._page.evaluate(EXTRACT_JS)
        html = ""
        if data.get("containerCount") == 1:
            html = self._page.locator(".se-main-container").evaluate("el => el.outerHTML")
        return RawPost(final_url=self._page.url, data=data, container_html=html)

    def screenshot(self, path: Path) -> None:
        self._page.screenshot(path=path, full_page=True)

    def _require_blog_host(self, what: str) -> None:
        if not is_read_host(self._page.url):
            raise ExtractStop(
                f"{what}: 블로그가 아닌 화면({self._page.url})으로 넘어가 멈췄습니다 — "
                "로그인 · 보안 확인일 수 있습니다. 아무것도 누르지 않았습니다"
            )


@contextmanager
def chrome_reader(settings: Settings) -> Iterator[ChromeReader]:
    """빈 임시 프로필(로그인 없음)로 크롬을 띄운다 — 남의 글 읽기를 내 계정과 떼어 놓는다. 끝나면 프로필을 지운다."""
    temp_profile = Path(tempfile.mkdtemp(prefix="blog-auto-style-"))
    config = settings.browser.model_copy(update={"profile_dir": temp_profile})
    try:
        with sync_playwright() as playwright, chrome.chrome_session(playwright, config) as browser:
            page = browser.contexts[0].new_page()
            page.set_viewport_size(MOBILE_VIEWPORT)
            yield ChromeReader(page)
    finally:
        shutil.rmtree(temp_profile, ignore_errors=True)
