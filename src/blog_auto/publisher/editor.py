"""에디터 실행기 — 동작 계획(`publisher.plan`)을 브라우저에서 수행하고, 저장 전 대조할 화면을 읽는다 (DESIGN §7.6).

모든 클릭은 가드(`publisher.guard`)를 지난다. 크롬 창을 앞으로 가져오지 않는다 — 사람이 다른 앱에 치던 글자가
에디터로 들어간다 (P6). 입력 방식 · 이름표 · 셀렉터의 근거는 docs/EDITOR_NOTES.md.
"""

import base64
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from blog_auto.config import PublisherConfig
from blog_auto.fileio import write_bytes_atomic
from blog_auto.publisher.guard import (
    AI_MARK_TOGGLE,
    BUBBLE_LABEL,
    INTERACTIVE_SELECTOR,
    PUBLISH_LABEL,
    TAG_INPUT,
    safe_click,
    safe_click_text,
    safe_open_publish_layer,
    safe_select_image,
    safe_select_quote,
    safe_select_sticker,
    safe_set_quote_bubble,
    safe_toggle_ai_mark,
)
from blog_auto.publisher.plan import (
    COUNTED_COMPONENTS,
    IMAGE,
    PICTURE_ALIGN,
    QUOTATION,
    QUOTE_LAYOUTS,
    SECTION_TITLE,
    STICKER,
    AlignPicture,
    BubbleQuote,
    EditorPlan,
    Expected,
    FillCaption,
    FocusBody,
    InsertSticker,
    MarkAi,
    PasteHtml,
    PasteImage,
    TypeHeading,
    TypeTitle,
)
from blog_auto.publisher.session import BODY_PLACEHOLDER, TITLE_PLACEHOLDER
from blog_auto.writer.drafting import StickerChoice

TYPE_DELAY_MS = 40
POLL_SECONDS = 0.25
UPLOAD_TIMEOUT_SECONDS = 60
STEP_TIMEOUT_SECONDS = 10
MATCH_TIMEOUT_SECONDS = 10
STICKER_SETTLE_SECONDS = 2
SCROLL_SETTLE_SECONDS = 0.5
SHOT_SETTLE_SECONDS = 0.5
MAX_SHOTS = 40

IMAGE_COMPONENTS = "article.se-components-wrap > .se-component.se-image"
STICKER_COMPONENTS = "article.se-components-wrap > .se-component.se-sticker"
QUOTE_COMPONENTS = "article.se-components-wrap > .se-component.se-quotation"
# 발행 창 (D137 · P19) — 카테고리 버튼의 글자가 지금 카테고리, 붙은 태그는 「#태그」 글자로 이어져 보인다
CATEGORY_BUTTON = "카테고리 목록 버튼"
LAYER_TAGS_JS = """(sel) => {
  const tag = document.querySelector(sel);
  if (!tag) return null;
  let box = tag.parentElement;
  while (box && !box.querySelector('[aria-label="카테고리 목록 버튼"]')) box = box.parentElement;
  if (!box) return null;
  return (box.innerText || '').split('\\n').map(line => line.trim()).filter(line => line.startsWith('#'))
    .flatMap(line => line.split('#')).map(part => part.trim()).filter(Boolean);
}"""
# 그림을 고르면 뜨는 도구 막대의 정렬 — 고른 동안 정확히 1개 (P12)
ALIGN_CENTER = "가운데 정렬"
SECTION = ".se-section"
ALIGN_PREFIX = "se-section-align-"
# 올라간 그림 — 업로드가 끝나면 이 주소가 된다 (P6)
UPLOADED_IMAGE = 'img.se-image-resource[src^="https://blogfiles.pstatic.net/"]'
CAPTION_PLACEHOLDER = "사진 설명을 입력하세요."
STICKER_OPEN = "스티커 추가"
# 스티커 패널 · 라이브러리 사이드바의 닫기 — 둘이 같은 이름표다 (P12)
SIDEBAR_CLOSE = "팝업 닫기"
# 팩 탭 줄 — 패널 폭보다 탭이 많아 「이전」 · 「다음」으로 넘기는 줄. 줄 밖으로 밀린 탭은 다른 요소에 가려
# 눌리지 않는다 ([실측] 2026-11-19, docs/POC.md P13)
PACK_TAB_STRIP = ".se-panel-tab-sticker"
PACK_TAB_PREV = "이전"
PACK_TAB_NEXT = "다음"
PACK_TAB_MAX_MOVES = 10
PACK_TAB_SETTLE_SECONDS = 0.5
PACK_TAB_STILL_SECONDS = 0.2
# 화살표 · 탭이 눌릴 수 있게 되기를 기다리는 시간 — 넘어가 꺼진 화살표에서 Playwright 기본 30초를 기다리지 않게
PACK_TAB_CLICK_TIMEOUT_MS = 2000
# 탭 · 화살표는 이름표(숨은 글자)로 찾는다 — 셋의 위치와 화살표가 꺼졌는지를 같은 순간에
PACK_GEOMETRY_JS = """(strip, [pack, prevLabel, nextLabel]) => {
  const find = (name) => [...strip.querySelectorAll('button')].filter((b) => b.textContent.trim() === name);
  const [tabs, prevs, nexts] = [find(pack), find(prevLabel), find(nextLabel)];
  if (tabs.length !== 1 || prevs.length !== 1 || nexts.length !== 1) return null;
  const tab = tabs[0].getBoundingClientRect();
  return {
    center: tab.left + tab.width / 2,
    left: prevs[0].getBoundingClientRect().right,
    right: nexts[0].getBoundingClientRect().left,
    prevDisabled: prevs[0].disabled,
    nextDisabled: nexts[0].disabled,
  };
}"""
HEADING_MENU = "문단 서식 변경"
HEADING_ITEM = "소제목"
# 에디터 도움말 「스마트에디터 단축키」의 왼쪽 정렬 (P6)
LEFT_ALIGN = "Control+Alt+KeyL"
DRAFT_COUNT = re.compile(r"^임시저장된 글 보기, (\d+)개$")
SELECTED = "se-is-selected"
TEXT_COMPONENTS = ("se-text", "se-sectionTitle", "se-quotation", "se-table")

# 에디터는 숨은 입력 iframe 으로 입력을 받는다 → 그 문서에 붙여넣기 이벤트를 보낸다. 시스템 클립보드는 쓰지 않는다 (P6)
PASTE_JS = """([html, text]) => {
  const frame = document.activeElement;
  if (!frame || frame.tagName !== 'IFRAME' || !frame.id.startsWith('input_buffer')) {
    return {error: 'active element is not the input buffer', active: frame ? frame.tagName + '#' + frame.id : null};
  }
  const doc = frame.contentDocument;
  const target = doc.activeElement || doc.body;
  const data = new DataTransfer();
  data.setData('text/html', html);
  data.setData('text/plain', text);
  const event = new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true});
  return {defaultPrevented: !target.dispatchEvent(event)};
}"""

PASTE_FILE_JS = """([b64, name]) => {
  const frame = document.activeElement;
  if (!frame || frame.tagName !== 'IFRAME' || !frame.id.startsWith('input_buffer')) {
    return {error: 'active element is not the input buffer', active: frame ? frame.tagName + '#' + frame.id : null};
  }
  const doc = frame.contentDocument;
  const target = doc.activeElement || doc.body;
  const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const data = new DataTransfer();
  data.items.add(new File([bytes], name, {type: 'image/png'}));
  const event = new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true});
  return {defaultPrevented: !target.dispatchEvent(event)};
}"""

# 컴포넌트마다 종류 · 글자 · 빈 문단 · 이미지 상태. AI 켜짐은 토글 버튼의 클래스 — 묶음 div 의 것은 선택된 컴포넌트에도
# 붙는다. 빈 사진 설명 칸은 자리표시 글자가 DOM 에 있어 se-is-empty 로 가른다 (P12). 인용구의 빈 출처 칸도
# 같다 — 말풍선이면 칸이 켜져 innerText 에 자리표시 글자가 들어감 (P20)
SNAPSHOT_JS = """() => [...document.querySelectorAll('article.se-components-wrap > .se-component')].map(c => {
  const kind = [...c.classList].find(n => n.startsWith('se-') && n !== 'se-component' && !n.startsWith('se-l-')) || '';
  const paragraphs = kind === 'se-text' ? [...c.querySelectorAll('p.se-text-paragraph')].map(p => p.innerText) : [];
  const section = c.querySelector('.se-section');
  const alignClass = section ? [...section.classList].find(n => n.startsWith('se-section-align-')) : null;
  const align = alignClass ? alignClass.slice('se-section-align-'.length) : null;
  const layoutClass = [...c.classList].find(n => n.startsWith('se-l-'));
  const layout = layoutClass ? layoutClass.slice('se-l-'.length) : null;
  let image = null;
  if (kind === 'se-image') {
    const caption = c.querySelector('.se-caption:not(.se-is-empty) .se-text-paragraph');
    image = {
      caption: caption ? caption.textContent : '',
      ai: c.querySelector('button.se-set-ai-mark-button-toggle.se-is-selected') !== null,
      representative: c.querySelector('.se-set-rep-image-button.se-is-selected') !== null,
    };
  }
  const text = kind === 'se-quotation'
    ? [...c.querySelectorAll('.se-quote, .se-cite:not(.se-is-empty)')].map(m => m.innerText).join('\\n')
    : c.innerText;
  return {kind, text, paragraphs, image, align, layout};
})"""

# 글은 페이지가 아니라 안쪽 상자에서 스크롤된다 — full_page 스크린샷에 다 안 담긴다 (P7)
SCROLLER_JS = """(step) => {
  let el = document.querySelector('article.se-components-wrap');
  while (el && !(el.scrollHeight > el.clientHeight + 10 && getComputedStyle(el).overflowY !== 'visible')) {
    el = el.parentElement;
  }
  if (!el) return null;
  if (step === -1) { el.scrollTop = el.scrollHeight; return null; }
  el.scrollTop = step * el.clientHeight * 0.9;
  return {top: el.scrollTop, height: el.scrollHeight, view: el.clientHeight};
}"""


class EditorError(Exception):
    """에디터가 기대와 다르게 움직임 — 저장하지 않고 멈춘다 (other)."""


class Editor:
    def __init__(self, page: Page, rules: PublisherConfig, pause: Callable[[], None]) -> None:
        self._page = page
        self._rules = rules
        self._pause = pause

    def check_stickers(self, choices: Mapping[int, StickerChoice]) -> set[int]:
        """글을 쓰기 전에 스티커 패널을 열어 이름표가 정확히 하나인지만 센다 — 못 찾은 블록 번호 (P12).

        패널을 닫으면 포커스가 빠지지만 제목을 누르기 전이라 상관없다.
        """
        if not choices:
            return set()
        missing: set[int] = set()
        self._click(STICKER_OPEN)
        for pack in dict.fromkeys(choice.pack for choice in choices.values()):
            blocks = [block for block, choice in choices.items() if choice.pack == pack]
            # 패널을 연 직후에는 팩 탭이 아직 없다 — 바로 세면 있는 팩도 0개 ([실측] 2026-11-19, P12 는 1초 기다림)
            if not self._appears(lambda pack=pack: self._buttons(pack) == 1, STEP_TIMEOUT_SECONDS):
                missing.update(blocks)
                continue
            self.click_pack(pack)
            items = self._page.get_by_role("button", name=re.compile("^" + re.escape(pack) + r"-\d+$"))
            self._wait(lambda items=items: items.count() > 0, STEP_TIMEOUT_SECONDS, f"스티커 팩 「{pack}」의 스티커")
            missing.update(block for block in blocks if self._buttons(choices[block].item) != 1)
        self._click(SIDEBAR_CLOSE)
        return missing

    def write(self, plan: EditorPlan, images: Mapping[str, Path], stickers: Mapping[int, StickerChoice]) -> None:
        for action in plan.actions:
            if isinstance(action, TypeTitle):
                self._click_text(TITLE_PLACEHOLDER)
                self._type(action.text)
            elif isinstance(action, FocusBody):
                self._click_text(BODY_PLACEHOLDER)
            elif isinstance(action, PasteImage):
                self._paste_image(action.key, images[action.key])
            elif isinstance(action, PasteHtml):
                self._paste_group(action)
            elif isinstance(action, TypeHeading):
                self._type_heading(action)
            elif isinstance(action, InsertSticker):
                self._insert_sticker(stickers[action.block])
            elif isinstance(action, FillCaption):
                self._fill_caption(action)
            elif isinstance(action, MarkAi):
                self._mark_ai(action)
            elif isinstance(action, AlignPicture):
                self._align_picture(action)
            elif isinstance(action, BubbleQuote):
                self._bubble_quote(action)
            else:
                raise RuntimeError(f"내부 불변조건 위반: 처리하지 않은 동작 {action!r}")

    def fill_publish_layer(self, category: str, tags: Sequence[str]) -> "PublishLayerResult":
        """발행 창을 열어 카테고리를 확인하고 태그마다 글자 + Enter, Escape 로 닫는다 — 창 안은 누르지 않는다 (D137).

        카테고리가 다르거나 · 이미 태그가 있거나 · 붙은 태그가 넣은 태그와 다르거나 · 창이 닫히지 않으면 EditorError.
        """
        self._pause()
        safe_open_publish_layer(self._page, self._rules)
        found = self._layer_category()
        if found != category:
            self._close_layer()
            raise EditorError(
                f"발행 창의 카테고리가 「{found}」입니다 — 설정의 「{category}」와 달라 저장하지 않습니다"
            )
        if self._layer_tags():
            self._close_layer()
            raise EditorError(
                f"발행 창에 이미 태그가 있습니다: {self._layer_tags()} — 넣을 태그와 섞여 저장하지 않습니다"
            )
        box = self._page.locator(TAG_INPUT).filter(visible=True)
        if box.count() != 1:
            raise EditorError(f"발행 창의 태그 칸이 {box.count()}개라 태그를 넣지 않았습니다")
        box.focus()
        for tag in tags:
            self._pause()
            self._page.keyboard.type(tag, delay=TYPE_DELAY_MS)
            self._page.keyboard.press("Enter")
        wanted = tuple(tags)
        if not self._appears(lambda: tuple(self._layer_tags()) == wanted, STEP_TIMEOUT_SECONDS):
            attached = self._layer_tags()
            self._close_layer()
            raise EditorError(f"발행 창에 붙은 태그가 다릅니다 — 넣으려던 {list(wanted)}, 발행 창 {attached}")
        self._close_layer()
        return PublishLayerResult(category=found, tags=wanted)

    def _layer_category(self) -> str:
        button = self._page.get_by_role("button", name=CATEGORY_BUTTON, exact=True)
        if button.count() != 1:
            raise EditorError(f"발행 창의 「{CATEGORY_BUTTON}」이 {button.count()}개라 카테고리를 읽지 못했습니다")
        return " ".join(button.inner_text().split())

    def _layer_tags(self) -> list[str]:
        tags = self._page.evaluate(LAYER_TAGS_JS, TAG_INPUT)
        if tags is None:
            raise EditorError("발행 창에서 태그 칸을 찾지 못했습니다")
        return [str(tag) for tag in tags]

    def _close_layer(self) -> None:
        self._pause()
        self._page.keyboard.press("Escape")
        if not self._appears(lambda: publish_layer_closed(self._page), STEP_TIMEOUT_SECONDS):
            raise EditorError("발행 창이 Escape 로 닫히지 않아 저장하지 않습니다")

    # ------------------------------------------------------------ 동작

    def _bubble_quote(self, action: BubbleQuote) -> None:
        """따옴표 인용구를 눌러 커서를 두고 모양 도구막대의 말풍선으로 바꾼다 (P19) — 컴포넌트 수 · 글자는 그대로."""
        component = self._page.locator(QUOTE_COMPONENTS).nth(action.ordinal)
        _scroll_to_center(component)
        self._pause()
        safe_select_quote(component)
        bubble = self._page.get_by_role("button", name=BUBBLE_LABEL, exact=True)
        self._wait(lambda: bubble.count() == 1, STEP_TIMEOUT_SECONDS, f"인용구 {action.ordinal}의 모양 도구막대")
        self._pause()
        safe_set_quote_bubble(self._page, self._rules)
        layout = "se-l-" + QUOTE_LAYOUTS["bubble"]
        self._wait(
            lambda: layout in (component.get_attribute("class") or "").split(),
            STEP_TIMEOUT_SECONDS,
            f"인용구 {action.ordinal}을 말풍선으로",
        )

    def _paste_image(self, key: str, path: Path) -> None:
        before = self._count(IMAGE)
        self._ensure_typing_target()
        self._pause()
        payload = base64.b64encode(path.read_bytes()).decode("ascii")
        self._check_paste(self._page.evaluate(PASTE_FILE_JS, [payload, path.name]), f"이미지 {key}")
        uploaded = self._page.locator(f"{IMAGE_COMPONENTS} {UPLOADED_IMAGE}")
        self._wait(
            lambda: self._count(IMAGE) == before + 1 and uploaded.count() == before + 1,
            UPLOAD_TIMEOUT_SECONDS,
            f"이미지 {key} 업로드",
        )

    def _paste_group(self, action: PasteHtml) -> None:
        if action.enter_before:
            self._press("Enter")
        if action.left_first:
            self._press(LEFT_ALIGN)
        self._ensure_typing_target()
        self._pause()
        self._check_paste(self._page.evaluate(PASTE_JS, [action.html, action.text]), "붙여넣기")
        if action.heading_last:
            self._make_heading()

    def _type_heading(self, action: TypeHeading) -> None:
        if action.enter_before:
            self._press("Enter")
        if action.left_first:
            self._press(LEFT_ALIGN)
        if action.blank_before:
            self._press("Enter")
        self._type(action.text)
        self._make_heading()

    def _make_heading(self) -> None:
        before = self._count(SECTION_TITLE)
        self._click(HEADING_MENU)
        self._wait(lambda: self._buttons(HEADING_ITEM) == 1, STEP_TIMEOUT_SECONDS, "「소제목」 선택지")
        self._click(HEADING_ITEM)
        self._wait(lambda: self._count(SECTION_TITLE) == before + 1, STEP_TIMEOUT_SECONDS, "소제목 적용")

    def _insert_sticker(self, choice: StickerChoice) -> None:
        before = self._count(STICKER)
        # 패널이 열렸는지는 팩 탭으로 본다 — 「팝업 닫기」는 라이브러리 사이드바에도 있다 (P12)
        if self._buttons(choice.pack) == 0:
            self._click(STICKER_OPEN)
            self._wait(lambda: self._buttons(choice.pack) == 1, STEP_TIMEOUT_SECONDS, "스티커 패널")
        self.click_pack(choice.pack)
        self._wait(lambda: self._buttons(choice.item) == 1, STEP_TIMEOUT_SECONDS, f"스티커 {choice.item}")
        self._click(choice.item)
        self._wait(lambda: self._count(STICKER) == before + 1, STEP_TIMEOUT_SECONDS, f"스티커 {choice.item} 넣기")
        # P12 는 넣은 뒤 2초 쉬고 다음 문단을 붙였다 — 시험한 그 간격 그대로
        time.sleep(STICKER_SETTLE_SECONDS)

    def _fill_caption(self, action: FillCaption) -> None:
        image = self._image(action.image)
        _scroll_to_center(image)
        self._pause()
        # 빈 사진 설명 칸은 그림을 선택해야 나타난다 (D101)
        safe_select_image(image)
        placeholder = image.get_by_text(CAPTION_PLACEHOLDER, exact=True)
        self._wait(lambda: placeholder.is_visible(), STEP_TIMEOUT_SECONDS, f"이미지 {action.image} 의 사진 설명 칸")
        self._pause()
        safe_click_text(image, CAPTION_PLACEHOLDER, self._rules)
        self._type(action.text)

    def _mark_ai(self, action: MarkAi) -> None:
        image = self._image(action.image)
        toggle = image.locator(AI_MARK_TOGGLE)
        if _selected(toggle):
            return
        # Playwright 는 숨은 요소로 스크롤하지 않는다 — 먼저 화면 가운데로
        _scroll_to_center(image)
        # 본문에 커서가 있는 동안은 가운데로 와도 숨어 있었다 — 마우스를 올리면(누르기 아님) 보인다고 본다
        # ([실측] 2026-11-19 시험 패키지 4회째, P12 시제품도 안 보이면 마우스를 올렸다)
        if not toggle.is_visible():
            image.hover()
        self._wait(lambda: toggle.is_visible(), STEP_TIMEOUT_SECONDS, f"이미지 {action.image} 의 「AI 활용 설정」 토글")
        self._pause()
        safe_toggle_ai_mark(image, self._rules)
        self._wait(lambda: _selected(toggle), STEP_TIMEOUT_SECONDS, f"이미지 {action.image} 의 「AI 활용 설정」 켜짐")

    def _align_picture(self, action: AlignPicture) -> None:
        component = self._image(action.ordinal) if action.kind == "image" else self._sticker(action.ordinal)
        what = f"{'이미지' if action.kind == 'image' else '스티커'} {action.ordinal}"
        if _align(component) == PICTURE_ALIGN:
            return
        _scroll_to_center(component)
        self._pause()
        if action.kind == "image":
            safe_select_image(component)
        else:
            safe_select_sticker(component)
        self._wait(lambda: self._buttons(ALIGN_CENTER) == 1, STEP_TIMEOUT_SECONDS, f"{what} 의 「{ALIGN_CENTER}」")
        self._click(ALIGN_CENTER)
        self._wait(lambda: _align(component) == PICTURE_ALIGN, STEP_TIMEOUT_SECONDS, f"{what} 가운데 정렬")

    def click_pack(self, pack: str) -> None:
        """팩 탭이 줄 밖(화살표 뒤)에 있으면 「이전」 · 「다음」으로 넘겨 보이게 한 뒤 누른다.

        줄은 스스로도 넘어간다 — 쉬고 난 뒤 다시 읽어 판정이 같을 때만 누르고, 누르는 사이 넘어가 눌리지 않으면
        기다리지 않고 다시 읽는다 ([실측] 2026-11-19 첫 blog run, docs/POC.md P15).
        """
        strip = self._page.locator(PACK_TAB_STRIP)
        if strip.count() != 1:
            raise EditorError(f"스티커 팩 탭 줄이 {strip.count()}개라 팩 「{pack}」을 고르지 못했습니다")
        for _ in range(PACK_TAB_MAX_MOVES):
            side = self._pack_side(strip, pack)
            self._pause()
            if self._pack_side(strip, pack) != side:
                continue
            try:
                safe_click(strip, pack if side is None else side, self._rules, timeout_ms=PACK_TAB_CLICK_TIMEOUT_MS)
            except PlaywrightTimeoutError:
                continue
            if side is None:
                return
            time.sleep(PACK_TAB_SETTLE_SECONDS)
        raise EditorError(f"스티커 팩 탭 「{pack}」을 {PACK_TAB_MAX_MOVES}번 넘겨도 누르지 못했습니다")

    def _pack_side(self, strip: Locator, pack: str) -> str | None:
        """탭 가운데(누르는 자리)가 두 화살표 사이면 None, 아니면 눌러야 할 화살표의 이름표.

        세 위치는 한 번에, 패널이 밀려 들어오거나 줄이 넘어가는 동안이 아닐 때 읽는다 — 따로 읽은 위치가 섞여
        다 보이는 탭에서 「다음」을 고른 적이 있다 ([실측] 2026-11-19 P14).
        """
        geometry = self._still(lambda: strip.evaluate(PACK_GEOMETRY_JS, [pack, PACK_TAB_PREV, PACK_TAB_NEXT]))
        if geometry is None:
            raise EditorError(f"스티커 팩 탭 「{pack}」 · 「이전」 · 「다음」이 줄에 하나씩 있지 않습니다")
        if geometry["center"] < geometry["left"]:
            side, disabled = PACK_TAB_PREV, geometry["prevDisabled"]
        elif geometry["center"] > geometry["right"]:
            side, disabled = PACK_TAB_NEXT, geometry["nextDisabled"]
        else:
            return None
        if disabled:
            raise EditorError(
                f"스티커 팩 탭 「{pack}」이 줄 밖인데 「{side}」이 꺼져 있어 넘길 수 없습니다 — {geometry}"
            )
        return side

    def _still(self, read: Callable[[], Any]) -> Any:
        """두 번 연달아 같은 값을 읽을 때까지 — 움직이는 동안의 위치로 판정하지 않게."""
        deadline = time.monotonic() + STEP_TIMEOUT_SECONDS
        last = read()
        while time.monotonic() < deadline:
            time.sleep(PACK_TAB_STILL_SECONDS)
            current = read()
            if current == last:
                return current
            last = current
        raise EditorError(f"스티커 패널이 {STEP_TIMEOUT_SECONDS:g}초 안에 멈추지 않았습니다")

    # ------------------------------------------------------------ 기본 동작

    def _click(self, label: str) -> None:
        self._pause()
        safe_click(self._page, label, self._rules)

    def _click_text(self, text: str) -> None:
        self._pause()
        safe_click_text(self._page, text, self._rules)

    def _press(self, key: str) -> None:
        self._ensure_typing_target()
        self._pause()
        self._page.keyboard.press(key)

    def _type(self, text: str) -> None:
        self._ensure_typing_target()
        self._pause()
        self._page.keyboard.type(text, delay=TYPE_DELAY_MS)

    def _ensure_typing_target(self) -> None:
        # 버튼에 포커스가 남은 채 Enter · Space 를 누르면 그 버튼이 눌린다 (P6)
        on_control = self._page.evaluate(
            f"() => document.activeElement?.closest({json.dumps(INTERACTIVE_SELECTOR)}) != null"
        )
        if on_control:
            raise EditorError("포커스가 버튼 · 링크에 있어 키 입력을 멈춥니다")

    def _check_paste(self, result: dict[str, Any], what: str) -> None:
        if "error" in result:
            raise EditorError(f"{what}: 붙여넣을 입력 칸을 찾지 못했습니다 — {result}")
        # 에디터가 받으면 기본 동작을 취소한다 — 무시하게 되면 여기서 멈춘다 (D63)
        if not result.get("defaultPrevented"):
            raise EditorError(f"{what}: 에디터가 붙여넣기를 받지 않았습니다")

    def _image(self, ordinal: int) -> Locator:
        images = self._page.locator(IMAGE_COMPONENTS)
        if images.count() <= ordinal:
            raise EditorError(f"이미지 컴포넌트가 {images.count()}개라 {ordinal}번째를 찾지 못했습니다")
        return images.nth(ordinal)

    def _sticker(self, ordinal: int) -> Locator:
        stickers = self._page.locator(STICKER_COMPONENTS)
        if stickers.count() <= ordinal:
            raise EditorError(f"스티커 컴포넌트가 {stickers.count()}개라 {ordinal}번째를 찾지 못했습니다")
        return stickers.nth(ordinal)

    def _count(self, kind: str) -> int:
        return self._page.locator(f"article.se-components-wrap > .se-component.{kind}").count()

    def _buttons(self, label: str) -> int:
        return self._page.get_by_role("button", name=label, exact=True).count()

    def _appears(self, ready: Callable[[], bool], timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while not ready():
            if time.monotonic() > deadline:
                return False
            time.sleep(POLL_SECONDS)
        return True

    def _wait(self, ready: Callable[[], bool], timeout: float, what: str) -> None:
        deadline = time.monotonic() + timeout
        while not ready():
            if time.monotonic() > deadline:
                raise EditorError(f"{what} — {timeout:g}초 안에 되지 않았습니다")
            time.sleep(POLL_SECONDS)


def _scroll_to_center(image: Locator) -> None:
    # 화면 밖 이미지의 토글은 visibility:hidden — 가장자리까지만 오는 scroll_into_view_if_needed 로는 계속 숨어 있었고
    # 화면 가운데로 오면 보였다 ([실측] 2026-11-19 진단)
    image.evaluate("el => el.scrollIntoView({block: 'center'})")
    time.sleep(SCROLL_SETTLE_SECONDS)


def publish_layer_closed(page: Page) -> bool:
    """발행 창이 닫혔는지 — 태그 칸이 안 보이고 보이는 「발행」은 머리줄 하나 (P19)."""
    tag_input = page.locator(TAG_INPUT).filter(visible=True).count()
    return tag_input == 0 and page.get_by_role("button", name=PUBLISH_LABEL, exact=True).count() == 1


@dataclass(frozen=True)
class PublishLayerResult:
    category: str
    tags: tuple[str, ...]


def _selected(locator: Locator) -> bool:
    return SELECTED in (locator.get_attribute("class") or "").split()


def _align(component: Locator) -> str | None:
    sections = component.locator(SECTION)
    if sections.count() != 1:
        return None
    classes = (sections.get_attribute("class") or "").split()
    return next((name.removeprefix(ALIGN_PREFIX) for name in classes if name.startswith(ALIGN_PREFIX)), None)


# ---------------------------------------------------------------- 저장 전 대조


@dataclass(frozen=True)
class ImageState:
    caption: str
    ai: bool
    representative: bool


@dataclass(frozen=True)
class Snapshot:
    title: str | None
    lines: tuple[str, ...]
    components: Mapping[str, int]
    blanks: int
    images: tuple[ImageState, ...]
    picture_aligns: tuple[tuple[str, str | None], ...]  # 이미지 · 스티커마다 (종류, 정렬) — 화면 순서
    quote_layouts: tuple[str | None, ...] = ()  # 인용구마다 모양 se-l-<값> — 화면 순서


def read_snapshot(page: Page) -> Snapshot:
    return snapshot_from_components(page.evaluate(SNAPSHOT_JS))


def wait_for_match(page: Page, expected: Expected, *, timeout: float = MATCH_TIMEOUT_SECONDS) -> list[str]:
    """대조가 맞을 때까지 다시 읽는다 — 마지막 붙여넣기가 늦게 그려진다 ([실측] 2026-11-19 첫 저장의 마지막 줄).

    그때까지도 다르면 그 다른 점을 돌려준다 (대조 기준은 그대로).
    """
    deadline = time.monotonic() + timeout
    differences = compare(expected, read_snapshot(page))
    while differences and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        differences = compare(expected, read_snapshot(page))
    return differences


def snapshot_from_components(components: Sequence[Mapping[str, Any]]) -> Snapshot:
    title = next((_normalize(c["text"]) for c in components if c["kind"] == "se-documentTitle"), None)
    lines = tuple(
        normalized
        for c in components
        if c["kind"] in TEXT_COMPONENTS
        for line in str(c["text"]).splitlines()
        if (normalized := _normalize(line))
    )
    blanks = sum(1 for c in components for paragraph in c["paragraphs"] if not str(paragraph).strip())
    images = tuple(
        ImageState(
            caption=_normalize(c["image"]["caption"]),
            ai=bool(c["image"]["ai"]),
            representative=bool(c["image"]["representative"]),
        )
        for c in components
        if c["kind"] == IMAGE and c["image"] is not None
    )
    counts = {kind: sum(1 for c in components if c["kind"] == kind) for kind in COUNTED_COMPONENTS}
    aligns = tuple((str(c["kind"]), c.get("align")) for c in components if c["kind"] in (IMAGE, STICKER))
    layouts = tuple(c.get("layout") for c in components if c["kind"] == QUOTATION)
    return Snapshot(
        title=title,
        lines=lines,
        components=counts,
        blanks=blanks,
        images=images,
        picture_aligns=aligns,
        quote_layouts=layouts,
    )


def compare(expected: Expected, snapshot: Snapshot) -> list[str]:
    """다른 점 — 비면 같다. 다르면 누르지 않는다 (DESIGN §7.6 클릭 가드)."""
    problems: list[str] = []
    title = _normalize(expected.title)
    if snapshot.title != title:
        problems.append(f"제목이 다릅니다 — 넣으려던 「{title}」, 에디터 「{snapshot.title}」")
    if snapshot.lines != expected.lines:
        index = next(
            (i for i, (e, a) in enumerate(zip(expected.lines, snapshot.lines, strict=False)) if e != a),
            min(len(expected.lines), len(snapshot.lines)),
        )
        wanted = expected.lines[index] if index < len(expected.lines) else "(없음)"
        found = snapshot.lines[index] if index < len(snapshot.lines) else "(없음)"
        problems.append(
            f"본문 {index + 1}번째 줄이 다릅니다 — 넣으려던 「{wanted}」, 에디터 「{found}」"
            f" (줄 수 {len(expected.lines)} · {len(snapshot.lines)})"
        )
    for kind in COUNTED_COMPONENTS:
        wanted_count, found_count = expected.components.get(kind, 0), snapshot.components.get(kind, 0)
        if wanted_count != found_count:
            problems.append(f"{kind} 수가 다릅니다 — 넣으려던 {wanted_count}개, 에디터 {found_count}개")
    if snapshot.blanks != expected.blanks:
        problems.append(f"빈 문단 수가 다릅니다 — 넣으려던 {expected.blanks}개, 에디터 {snapshot.blanks}개")
    problems += _image_problems(expected, snapshot)
    misaligned = [
        f"{kind} {position}: {align}"
        for position, (kind, align) in enumerate(snapshot.picture_aligns)
        if align != PICTURE_ALIGN
    ]
    if misaligned:
        problems.append(f"가운데 정렬이 아닌 이미지 · 스티커가 있습니다 (D57) — {misaligned}")
    if expected.quote_layouts and snapshot.quote_layouts != expected.quote_layouts:
        problems.append(
            f"인용구 모양이 다릅니다 — 넣으려던 {list(expected.quote_layouts)}, 에디터 {list(snapshot.quote_layouts)}"
        )
    return problems


def _image_problems(expected: Expected, snapshot: Snapshot) -> list[str]:
    if len(snapshot.images) != len(expected.images):
        return []  # 수가 다른 것은 se-image 수에서 이미 걸림
    problems = []
    for ordinal, (wanted, found) in enumerate(zip(expected.images, snapshot.images, strict=True)):
        if _normalize(wanted.caption) != found.caption:
            problems.append(
                f"이미지 {ordinal} 사진 설명이 다릅니다 — 넣으려던 「{wanted.caption}」, 에디터 「{found.caption}」"
            )
        if wanted.ai != found.ai:
            state = "켜져" if found.ai else "꺼져"
            problems.append(f"이미지 {ordinal} 「AI 활용 설정」이 {state} 있습니다 — 일러스트만 켭니다 (D41)")
    representatives = [ordinal for ordinal, found in enumerate(snapshot.images) if found.representative]
    if snapshot.images and representatives != [0]:
        problems.append(f"대표 이미지가 제목 카드(0)가 아닙니다 — 대표 {representatives}")
    return problems


def _normalize(text: str) -> str:
    return " ".join(str(text).split())


# ---------------------------------------------------------------- 저장 버튼 주변


def draft_count(page: Page) -> int:
    buttons = page.get_by_role("button", name=DRAFT_COUNT)
    if buttons.count() != 1:
        raise EditorError(f"「임시저장된 글 보기」 버튼이 {buttons.count()}개라 글 수를 읽지 못했습니다")
    match = DRAFT_COUNT.match(buttons.get_attribute("aria-label") or "")
    if match is None:
        raise EditorError("임시저장 글 수를 읽지 못했습니다")
    return int(match.group(1))


def capture_editor(page: Page, out_dir: Path) -> list[Path]:
    """에디터 상자를 위에서부터 나눠 찍고 맨 아래로 되돌린다 — 커서 · 내용은 건드리지 않는다."""
    paths: list[Path] = []
    step = 0
    while True:
        position = page.evaluate(SCROLLER_JS, step)
        if position is None:
            raise EditorError("에디터 스크롤 상자를 찾지 못했습니다")
        time.sleep(SHOT_SETTLE_SECONDS)
        path = out_dir / f"editor-{step:02d}.png"
        write_bytes_atomic(path, page.screenshot())
        paths.append(path)
        if position["top"] + position["view"] >= position["height"] or step + 1 >= MAX_SHOTS:
            break
        step += 1
    page.evaluate(SCROLLER_JS, -1)
    return paths
