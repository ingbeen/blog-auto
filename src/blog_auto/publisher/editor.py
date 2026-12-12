import base64
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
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
    THEME_BUTTON,
    picked_theme,
    safe_click,
    safe_click_text,
    safe_confirm_theme,
    safe_open_publish_layer,
    safe_open_theme_list,
    safe_select_image,
    safe_select_quote,
    safe_select_sticker,
    safe_set_quote_bubble,
    safe_toggle_ai_mark,
    theme_list_open,
    theme_popup,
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
from blog_auto.style_packs import StickerChoice
from blog_auto.text import one_line

TYPE_DELAY_MS = 40
POLL_SECONDS = 0.25
UPLOAD_TIMEOUT_SECONDS = 60
STEP_TIMEOUT_SECONDS = 10
ENTER_PRESSES = 2
MATCH_TIMEOUT_SECONDS = 10
STICKER_SETTLE_SECONDS = 2
SCROLL_SETTLE_SECONDS = 0.5
SHOT_SETTLE_SECONDS = 0.5
MAX_SHOTS = 40

IMAGE_COMPONENTS = "article.se-components-wrap > .se-component.se-image"
STICKER_COMPONENTS = "article.se-components-wrap > .se-component.se-sticker"
QUOTE_COMPONENTS = "article.se-components-wrap > .se-component.se-quotation"
TEXT_PARAGRAPHS = "article.se-components-wrap > .se-component.se-text p.se-text-paragraph"
CATEGORY_BUTTON = "카테고리 목록 버튼"
THEME_READ_TIMEOUT_MS = 1000
THEME_SUFFIX = ">"
LAYER_INPUTS_JS = """([sel, label]) => {
  const tag = document.querySelector(sel);
  let box = tag ? tag.parentElement : null;
  const isLabel = b => (b.textContent || '').trim() === label;
  while (box && ![...box.querySelectorAll('button')].some(isLabel)) box = box.parentElement;
  if (!box) return null;
  return [...box.querySelectorAll('input')].filter(i => i !== tag)
    .map(i => [i.id, i.type, i.checked, i.type === 'checkbox' || i.type === 'radio' ? null : i.value]);
}"""
LAYER_TAGS_JS = """([sel, category]) => {
  const tag = document.querySelector(sel);
  if (!tag) return null;
  let box = tag.parentElement;
  const button = '[aria-label="' + category.replace(/["\\\\]/g, '\\\\$&') + '"]';
  while (box && !box.querySelector(button)) box = box.parentElement;
  if (!box) return null;
  return (box.innerText || '').split('\\n').map(line => line.trim()).filter(line => line.startsWith('#'))
    .flatMap(line => line.split('#')).map(part => part.trim()).filter(Boolean);
}"""
ALIGN_CENTER = "가운데 정렬"
SECTION = ".se-section"
ALIGN_PREFIX = "se-section-align-"
UPLOADED_IMAGE = 'img.se-image-resource[src^="https://blogfiles.pstatic.net/"]'
CAPTION_PLACEHOLDER = "사진 설명을 입력하세요."
STICKER_OPEN = "스티커 추가"
SIDEBAR_CLOSE = "팝업 닫기"
FINISHING_ACTIONS = (FillCaption, MarkAi, AlignPicture, BubbleQuote)
PACK_TAB_STRIP = ".se-panel-tab-sticker"
PACK_TAB_PREV = "이전"
PACK_TAB_NEXT = "다음"
PACK_TAB_MAX_MOVES = 10
PACK_TAB_SETTLE_SECONDS = 0.5
PACK_TAB_STILL_SECONDS = 0.2
PACK_TAB_CLICK_TIMEOUT_MS = 2000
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
LEFT_ALIGN = "Control+Alt+KeyL"
DRAFT_COUNT = re.compile(r"^임시저장된 글 보기, (\d+)개$")
SELECTED = "se-is-selected"
TEXT_COMPONENTS = ("se-text", "se-sectionTitle", "se-quotation", "se-table")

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

TEXT_PARAGRAPHS_JS = """(sel) => {
  const paragraphs = document.querySelectorAll(sel);
  const last = paragraphs[paragraphs.length - 1];
  return {count: paragraphs.length, last_blank: !!last && !last.innerText.replace(/\\u200b/g, '').trim()};
}"""
ACTIVE_ELEMENT_JS = "() => { const a = document.activeElement; return a ? a.tagName + '#' + a.id : null; }"

PASTE_MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

PASTE_FILE_JS = """([b64, name, type]) => {
  const frame = document.activeElement;
  if (!frame || frame.tagName !== 'IFRAME' || !frame.id.startsWith('input_buffer')) {
    return {error: 'active element is not the input buffer', active: frame ? frame.tagName + '#' + frame.id : null};
  }
  const doc = frame.contentDocument;
  const target = doc.activeElement || doc.body;
  const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const data = new DataTransfer();
  data.items.add(new File([bytes], name, {type}));
  const event = new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true});
  return {defaultPrevented: !target.dispatchEvent(event)};
}"""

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

BODY_FONTS_JS = """() => {
  const groups = new Map();
  const selector = 'article.se-components-wrap > .se-component.se-text p.se-text-paragraph';
  for (const p of document.querySelectorAll(selector)) {
    if (!p.innerText.replace(/\\u200b/g, '').trim()) continue;
    const node = p.querySelector('span') || p;
    const style = getComputedStyle(node);
    const classes = [...new Set([...p.classList, ...node.classList])].filter(n => !n.startsWith('se-text-paragraph'));
    const entry = {
      font_family: style.fontFamily,
      font_size: style.fontSize,
      line_height: style.lineHeight,
      classes: classes.sort().join(' '),
    };
    const key = JSON.stringify(entry);
    const found = groups.get(key);
    if (found) { found.paragraphs += 1; } else { groups.set(key, {...entry, paragraphs: 1}); }
  }
  return [...groups.values()];
}"""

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
    pass


class Editor:
    def __init__(self, page: Page, rules: PublisherConfig, pause: Callable[[], None]) -> None:
        self._page = page
        self._rules = rules
        self._pause = pause

    def check_stickers(self, choices: Mapping[int, StickerChoice]) -> set[int]:
        if not choices:
            return set()
        missing: set[int] = set()
        self._click(STICKER_OPEN)
        for pack in dict.fromkeys(choice.pack for choice in choices.values()):
            blocks = [block for block, choice in choices.items() if choice.pack == pack]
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
        finishing = False
        for action in plan.actions:
            if not finishing and isinstance(action, FINISHING_ACTIONS):
                finishing = True
                self._close_sidebar()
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

    def fill_publish_layer(self, category: str, tags: Sequence[str], theme: str | None) -> "PublishLayerResult":
        self._pause()
        safe_open_publish_layer(self._page, self._rules)
        found = self._layer_category()
        if found != category:
            self._close_layer()
            raise EditorError(
                f"발행 창의 카테고리가 「{found}」입니다 — 설정의 「{category}」와 달라 저장하지 않습니다"
            )
        if theme is not None and self._layer_theme() != theme:
            self._set_theme(theme)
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
        theme_found = self._layer_theme()
        self._close_layer()
        return PublishLayerResult(category=found, tags=wanted, theme=theme_found)

    def _set_theme(self, theme: str) -> None:
        before = self._layer_inputs()
        self._pause()
        safe_open_theme_list(self._page, self._rules)
        self._wait(lambda: theme_list_open(self._page), STEP_TIMEOUT_SECONDS, "「주제 설정」 창")
        self._pause()
        safe_click(theme_popup(self._page), theme, self._rules)
        self._wait(lambda: picked_theme(self._page) == theme, STEP_TIMEOUT_SECONDS, f"글 주제 「{theme}」 고르기")
        self._pause()
        safe_confirm_theme(self._page, theme, self._rules)
        self._wait(
            lambda: not theme_list_open(self._page) and self._page.locator(TAG_INPUT).filter(visible=True).count() == 1,
            STEP_TIMEOUT_SECONDS,
            "「주제 설정」 창 닫힘",
        )
        found = self._layer_theme()
        after = self._layer_inputs()
        if found != theme or after != before:
            self._close_layer()
            raise EditorError(
                f"글 주제를 바꾼 뒤 발행 창이 다릅니다 — 글 주제 「{found}」(넣으려던 「{theme}」),"
                f" 다른 설정 {'그대로' if after == before else '바뀜'} — 저장하지 않습니다"
            )

    def _layer_inputs(self) -> list[Any]:
        inputs = self._page.evaluate(LAYER_INPUTS_JS, [TAG_INPUT, PUBLISH_LABEL])
        if inputs is None:
            raise EditorError("발행 창의 설정 칸을 찾지 못해 글 주제를 바꾸지 않았습니다")
        return inputs

    def _layer_theme(self) -> str | None:
        box = self._page.locator(f'[aria-label="{THEME_BUTTON}"]').filter(visible=True)
        if box.count() != 1:
            return None
        try:
            text = one_line(box.inner_text(timeout=THEME_READ_TIMEOUT_MS))
        except PlaywrightError:
            return None
        return text.removesuffix(THEME_SUFFIX).rstrip()

    def _layer_category(self) -> str:
        button = self._page.get_by_role("button", name=CATEGORY_BUTTON, exact=True)
        if button.count() != 1:
            raise EditorError(f"발행 창의 「{CATEGORY_BUTTON}」이 {button.count()}개라 카테고리를 읽지 못했습니다")
        return one_line(button.inner_text())

    def _layer_tags(self) -> list[str]:
        tags = self._page.evaluate(LAYER_TAGS_JS, [TAG_INPUT, CATEGORY_BUTTON])
        if tags is None:
            raise EditorError("발행 창에서 태그 칸을 찾지 못했습니다")
        return [str(tag) for tag in tags]

    def _close_layer(self) -> None:
        self._pause()
        self._page.keyboard.press("Escape")
        if not self._appears(lambda: publish_layer_closed(self._page), STEP_TIMEOUT_SECONDS):
            raise EditorError("발행 창이 Escape 로 닫히지 않아 저장하지 않습니다")

    def _bubble_quote(self, action: BubbleQuote) -> None:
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
        media_type = paste_type(path)
        check_paste(self._page.evaluate(PASTE_FILE_JS, [payload, path.name, media_type]), f"이미지 {key}")
        pasted = self._page.locator(IMAGE_COMPONENTS).nth(before).locator(UPLOADED_IMAGE)
        self._wait(
            lambda: self._count(IMAGE) == before + 1 and pasted.count() == 1,
            UPLOAD_TIMEOUT_SECONDS,
            f"이미지 {key} 업로드",
        )

    def _paste_group(self, action: PasteHtml) -> None:
        if action.enter_before:
            self._new_paragraph()
        if action.left_first:
            self._press(LEFT_ALIGN)
        self._ensure_typing_target()
        self._pause()
        check_paste(self._page.evaluate(PASTE_JS, [action.html, action.text]), "붙여넣기")
        if action.heading_last:
            self._make_heading()

    def _type_heading(self, action: TypeHeading) -> None:
        if action.enter_before:
            self._new_paragraph()
        if action.left_first:
            self._press(LEFT_ALIGN)
        if action.blank_before:
            self._new_paragraph()
        self._type(action.text)
        self._make_heading()

    def _new_paragraph(self) -> None:
        for _ in range(ENTER_PRESSES):
            self._ensure_typing_target()
            self._pause()
            before = self._text_paragraphs()["count"]
            self._page.keyboard.press("Enter")
            if self._appears(lambda before=before: self._entered(before), STEP_TIMEOUT_SECONDS):
                return
        active = self._page.evaluate(ACTIVE_ELEMENT_JS)
        raise EditorError(
            f"Enter 를 {ENTER_PRESSES}번 눌렀지만 에디터 끝에 새 빈 문단이 생기지 않았습니다 (포커스: {active})"
        )

    def _entered(self, before: int) -> bool:
        state = self._text_paragraphs()
        return state["count"] > before and state["last_blank"]

    def _text_paragraphs(self) -> dict[str, Any]:
        return self._page.evaluate(TEXT_PARAGRAPHS_JS, TEXT_PARAGRAPHS)

    def _make_heading(self) -> None:
        before = self._count(SECTION_TITLE)
        self._click(HEADING_MENU)
        self._wait(lambda: self._buttons(HEADING_ITEM) == 1, STEP_TIMEOUT_SECONDS, "「소제목」 선택지")
        self._click(HEADING_ITEM)
        self._wait(lambda: self._count(SECTION_TITLE) == before + 1, STEP_TIMEOUT_SECONDS, "소제목 적용")

    def _insert_sticker(self, choice: StickerChoice) -> None:
        before = self._count(STICKER)
        if self._buttons(choice.pack) == 0:
            self._click(STICKER_OPEN)
            self._wait(lambda: self._buttons(choice.pack) == 1, STEP_TIMEOUT_SECONDS, "스티커 패널")
        self.click_pack(choice.pack)
        self._wait(lambda: self._buttons(choice.item) == 1, STEP_TIMEOUT_SECONDS, f"스티커 {choice.item}")
        self._click(choice.item)
        self._wait(lambda: self._count(STICKER) == before + 1, STEP_TIMEOUT_SECONDS, f"스티커 {choice.item} 넣기")
        time.sleep(STICKER_SETTLE_SECONDS)

    def _fill_caption(self, action: FillCaption) -> None:
        image = self._image(action.image)
        _scroll_to_center(image)
        self._pause()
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
        _scroll_to_center(image)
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
        deadline = time.monotonic() + STEP_TIMEOUT_SECONDS
        last = read()
        while time.monotonic() < deadline:
            time.sleep(PACK_TAB_STILL_SECONDS)
            current = read()
            if current == last:
                return current
            last = current
        raise EditorError(f"스티커 패널이 {STEP_TIMEOUT_SECONDS:g}초 안에 멈추지 않았습니다")

    def _click(self, label: str) -> None:
        self._pause()
        safe_click(self._page, label, self._rules)

    def _close_sidebar(self) -> None:
        if self._buttons(SIDEBAR_CLOSE) == 1:
            self._click(SIDEBAR_CLOSE)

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
        on_control = self._page.evaluate(
            f"() => document.activeElement?.closest({json.dumps(INTERACTIVE_SELECTOR)}) != null"
        )
        if on_control:
            raise EditorError("포커스가 버튼 · 링크에 있어 키 입력을 멈춥니다")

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
        if not self._appears(ready, timeout):
            raise EditorError(f"{what} — {timeout:g}초 안에 되지 않았습니다")


def paste_type(path: Path) -> str:
    media_type = PASTE_MEDIA_TYPES.get(path.suffix.lower())
    if media_type is None:
        raise EditorError(f"붙여넣을 수 없는 그림 형식입니다(png · jpg 만): {path.name}")
    return media_type


def check_paste(result: dict[str, Any], what: str) -> None:
    if "error" in result:
        raise EditorError(f"{what}: 붙여넣을 입력 칸을 찾지 못했습니다 — {result}")
    if not result.get("defaultPrevented"):
        raise EditorError(f"{what}: 에디터가 붙여넣기를 받지 않았습니다")


def _scroll_to_center(image: Locator) -> None:
    image.evaluate("el => el.scrollIntoView({block: 'center'})")
    time.sleep(SCROLL_SETTLE_SECONDS)


def publish_layer_closed(page: Page) -> bool:
    tag_input = page.locator(TAG_INPUT).filter(visible=True).count()
    if tag_input != 0 or theme_list_open(page):
        return False
    return page.get_by_role("button", name=PUBLISH_LABEL, exact=True).count() == 1


@dataclass(frozen=True)
class PublishLayerResult:
    category: str
    tags: tuple[str, ...]
    theme: str | None


def _selected(locator: Locator) -> bool:
    return SELECTED in (locator.get_attribute("class") or "").split()


def _align(component: Locator) -> str | None:
    sections = component.locator(SECTION)
    if sections.count() != 1:
        return None
    classes = (sections.get_attribute("class") or "").split()
    return next((name.removeprefix(ALIGN_PREFIX) for name in classes if name.startswith(ALIGN_PREFIX)), None)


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
    picture_aligns: tuple[tuple[str, str | None], ...]
    quote_layouts: tuple[str | None, ...] = ()


def read_snapshot(page: Page) -> Snapshot:
    return snapshot_from_components(page.evaluate(SNAPSHOT_JS))


def read_body_fonts(page: Page) -> list[dict[str, Any]]:
    return page.evaluate(BODY_FONTS_JS)


def wait_for_match(page: Page, expected: Expected, *, timeout: float = MATCH_TIMEOUT_SECONDS) -> list[str]:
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
        problems.append(f"가운데 정렬이 아닌 이미지 · 스티커가 있습니다 — {misaligned}")
    if expected.quote_layouts and snapshot.quote_layouts != expected.quote_layouts:
        problems.append(
            f"인용구 모양이 다릅니다 — 넣으려던 {list(expected.quote_layouts)}, 에디터 {list(snapshot.quote_layouts)}"
        )
    return problems


def _image_problems(expected: Expected, snapshot: Snapshot) -> list[str]:
    if len(snapshot.images) != len(expected.images):
        return []
    problems = []
    for ordinal, (wanted, found) in enumerate(zip(expected.images, snapshot.images, strict=True)):
        if _normalize(wanted.caption) != found.caption:
            problems.append(
                f"이미지 {ordinal} 사진 설명이 다릅니다 — 넣으려던 「{wanted.caption}」, 에디터 「{found.caption}」"
            )
        if wanted.ai != found.ai:
            state = "켜져" if found.ai else "꺼져"
            problems.append(f"이미지 {ordinal} 「AI 활용 설정」이 {state} 있습니다 — 일러스트 · 생성 사진만 켭니다")
    representatives = [ordinal for ordinal, found in enumerate(snapshot.images) if found.representative]
    if snapshot.images and representatives != [0]:
        problems.append(f"대표 이미지가 제목 카드(0)가 아닙니다 — 대표 {representatives}")
    return problems


def _normalize(text: object) -> str:
    return one_line(str(text))


def draft_count(page: Page) -> int:
    buttons = page.get_by_role("button", name=DRAFT_COUNT)
    if buttons.count() != 1:
        raise EditorError(f"「임시저장된 글 보기」 버튼이 {buttons.count()}개라 글 수를 읽지 못했습니다")
    match = DRAFT_COUNT.match(buttons.get_attribute("aria-label") or "")
    if match is None:
        raise EditorError("임시저장 글 수를 읽지 못했습니다")
    return int(match.group(1))


def capture_editor(page: Page, out_dir: Path) -> list[Path]:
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
