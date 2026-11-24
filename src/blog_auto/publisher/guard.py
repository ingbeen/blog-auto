"""클릭 가드 — 브라우저의 모든 클릭은 `safe_click` · `safe_click_text` 를 지난다 (DESIGN §7.6)."""

import json
import re
import time
from typing import Literal

from playwright.sync_api import Frame, Locator, Page

from blog_auto.config import PublisherConfig
from blog_auto.text import one_line

ClickRole = Literal["button", "link", "menuitem", "option"]
Scope = Page | Frame | Locator
INTERACTIVE_SELECTOR = "button, a, [role=button], [role=link], [role=menuitem], [role=option], [role=tab]"

# 이미지 컴포넌트 안 — docs/POC.md P12
AI_MARK = ".se-set-ai-mark-button"
AI_MARK_TEXT = ".se-set-ai-mark-button-text"
AI_MARK_TOGGLE = "button.se-set-ai-mark-button-toggle"
AI_MARK_LABEL = "AI 활용 설정"
IMAGE_RESOURCE = "img.se-image-resource"
# 스티커 컴포넌트 안 그림 — 에디터에서는 링크 · 버튼 밖이다 (poc/out P12 에디터 원문)
STICKER_IMAGE = "img.se-sticker-image"
# 인용구 — 커서가 인용구 안이면 모양 도구막대에 「인용구 1 ~ 6」. 문서 도구막대의 같은 이름표는 새 인용구 넣기 (P19)
QUOTE_TEXT = ".se-quote .se-text-paragraph"
BUBBLE_LABEL = "인용구 3"
BUBBLE_GROUP = "propertyToolbar"
BUBBLE_VALUE = "quotation_bubble"
# 발행 창 — 머리줄 「발행」과 창은 형제, 최종 「발행」은 창 안 (docs/POC.md P19)
PUBLISH_LABEL = "발행"
TAG_INPUT = "#tag-input"
PUBLISH_LAYER_TIMEOUT_SECONDS = 10
PUBLISH_LAYER_SETTLE_SECONDS = 0.5
POLL_SECONDS = 0.25
# 태그 칸에서 위로 올라가며 처음으로 「발행」 버튼까지 품는 묶음 = 창 본체. 누를 버튼이 그 안이면 최종 발행
IN_PUBLISH_LAYER_JS = """(el, [tagSelector, label]) => {
  const tag = document.querySelector(tagSelector);
  if (!tag) return false;
  for (let box = tag.parentElement; box; box = box.parentElement) {
    const has = [...box.querySelectorAll('button')].some(b => (b.textContent || '').trim() === label);
    if (has) return box.contains(el);
  }
  return false;
}"""


class PublishGuardError(Exception):
    """누르지 않았음 — 대상이 1개가 아니거나, 금지 패턴(발행 · 삭제 등)에 걸리거나, 무엇인지 읽지 못함.

    실패 갈래는 auth (DESIGN §9).
    """


def safe_click(
    scope: Scope, label: str, rules: PublisherConfig, *, role: ClickRole = "button", timeout_ms: float | None = None
) -> None:
    """timeout_ms: 눌릴 수 있게 될 때까지 기다리는 시간(없으면 Playwright 기본값). 넘으면 누르지 않고 TimeoutError."""
    # 숨은 요소는 세지 않음 — get_by_role 기본값
    targets = scope.get_by_role(role, name=label, exact=True)
    _click_only_one(targets, f"이름표 「{label}」인 {role}", rules, timeout_ms=timeout_ms)


def safe_click_text(scope: Scope, text: str, rules: PublisherConfig) -> None:
    """버튼이 아닌 글 영역(에디터 제목 · 본문)을 눌러 커서를 둔다. 버튼 · 링크 안의 텍스트면 누르지 않는다."""
    _click_only_one(scope.get_by_text(text, exact=True), f"텍스트 「{text}」", rules, text_only=True)


def safe_open_publish_layer(
    page: Page, rules: PublisherConfig, *, timeout_seconds: float = PUBLISH_LAYER_TIMEOUT_SECONDS
) -> None:
    """태그를 넣으려고 머리줄 「발행」으로 발행 창을 «여는» 것 하나만 — 금지 패턴 「발행」의 유일한 예외 (D137).

    창이 닫혀 있고(태그 칸이 안 보임), 보이는 「발행」 버튼이 정확히 1개이고, 그 버튼이 창 본체 밖일 때만 누른다.
    누른 뒤 태그 칸이 보이고 「발행」이 2개(머리줄 · 창 안 최종)가 되지 않으면 PublishGuardError.
    창 안은 누르지 않는다.
    """
    if page.locator(TAG_INPUT).filter(visible=True).count() > 0:
        raise PublishGuardError(
            "발행 창이 이미 열려 있어 「발행」을 누르지 않았습니다 — 창 안의 「발행」은 최종 발행입니다"
        )
    buttons = page.get_by_role("button", name=PUBLISH_LABEL, exact=True)
    _require_one(buttons, f"이름표 「{PUBLISH_LABEL}」인 button")
    if buttons.evaluate(IN_PUBLISH_LAYER_JS, [TAG_INPUT, PUBLISH_LABEL]):
        raise PublishGuardError("보이는 「발행」이 발행 창 안의 최종 버튼이라 누르지 않았습니다")
    buttons.click()
    if not _publish_layer_settled(page, buttons, timeout_seconds):
        raise PublishGuardError(
            "머리줄 「발행」을 눌렀지만 발행 창이 예상한 모양(태그 칸 · 「발행」 2개)으로 열리지 않았습니다"
            " — 무엇이 열렸는지 몰라 멈춥니다"
        )


def _publish_layer_open(page: Page, buttons: Locator) -> bool:
    return page.locator(TAG_INPUT).filter(visible=True).count() == 1 and buttons.count() == 2


def _publish_layer_settled(page: Page, buttons: Locator, timeout_seconds: float) -> bool:
    """창 모양이 쉼을 두고 두 번 연달아 맞을 때만 — 열리는 중 잠깐 맞는 모양을 믿지 않는다."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if _publish_layer_open(page, buttons):
            time.sleep(PUBLISH_LAYER_SETTLE_SECONDS)
            if _publish_layer_open(page, buttons):
                return True
        time.sleep(POLL_SECONDS)
    return False


def safe_toggle_ai_mark(image: Locator, rules: PublisherConfig) -> None:
    """이미지 컴포넌트 하나 안의 「AI 활용 설정」 토글만 누른다 (D41).

    토글은 글자 · aria-label 이 없어 safe_click 이 「읽지 못함」으로 막는다 — 같은 묶음의 글자가 정확히
    「AI 활용 설정」이고 묶음 안 버튼이 그 토글 하나일 때만 누른다. 같은 컴포넌트의 「사진 삭제」 · 「대표」는 못 누름.
    """
    _require_one(image, "이미지 컴포넌트")
    marks = image.locator(AI_MARK)
    _require_one(marks, "「AI 활용 설정」 묶음")
    texts = marks.locator(AI_MARK_TEXT)
    _require_one(texts, "「AI 활용 설정」 글자")
    # 글자는 평소 화면에 숨어 있어 innerText 가 빈 문자열이다 — DOM 글자로 읽는다
    label = " ".join((texts.text_content() or "").split())
    if label != AI_MARK_LABEL:
        raise PublishGuardError(f"묶음의 글자가 「{AI_MARK_LABEL}」이 아니라 누르지 않았습니다 (읽은 글자: {label!r})")
    _require_one(marks.locator("button"), "「AI 활용 설정」 묶음 안 버튼")
    toggle = marks.locator(AI_MARK_TOGGLE)
    _require_one(toggle, "「AI 활용 설정」 토글")
    reason = blocked_reason([label, *_read_texts(toggle)], rules)
    if reason is not None:
        raise PublishGuardError(f"「AI 활용 설정」 토글을 누르지 않았습니다 — {reason}")
    toggle.click()


def safe_select_quote(component: Locator) -> None:
    """인용구 컴포넌트 하나의 첫 글자 줄을 눌러 커서를 둔다 — 모양 도구막대는 커서가 인용구 안일 때만 나타난다 (P19)."""
    _require_one(component, "인용구 컴포넌트")
    paragraphs = component.locator(QUOTE_TEXT)
    if paragraphs.count() == 0:
        raise PublishGuardError("인용구 글자 줄이 없어 누르지 않았습니다")
    first = paragraphs.first
    if first.evaluate(f"el => el.closest({json.dumps(INTERACTIVE_SELECTOR)}) !== null"):
        raise PublishGuardError("인용구 글자가 버튼 · 링크 안에 있어 누르지 않았습니다")
    first.click()


def safe_set_quote_bubble(page: Page, rules: PublisherConfig) -> None:
    """커서가 있는 인용구를 모양 도구막대의 「인용구 3」(말풍선)으로 바꾼다 (P19).

    같은 이름표가 문서 도구막대에도 있다(새 인용구 넣기) — data-group · data-value 가 모양 도구막대의 말풍선일 때만
    누른다.
    """
    buttons = page.get_by_role("button", name=BUBBLE_LABEL, exact=True)
    _require_one(buttons, f"이름표 「{BUBBLE_LABEL}」인 button")
    group, value = buttons.get_attribute("data-group"), buttons.get_attribute("data-value")
    if group != BUBBLE_GROUP:
        raise PublishGuardError(
            f"「{BUBBLE_LABEL}」이 모양 도구막대({BUBBLE_GROUP})가 아니라 {group} 라 누르지 않았습니다"
        )
    if value != BUBBLE_VALUE:
        raise PublishGuardError(
            f"「{BUBBLE_LABEL}」의 모양이 말풍선({BUBBLE_VALUE})이 아니라 {value} 라 누르지 않았습니다"
        )
    reason = blocked_reason(_read_texts(buttons), rules)
    if reason is not None:
        raise PublishGuardError(f"「{BUBBLE_LABEL}」을 누르지 않았습니다 — {reason}")
    buttons.click()


def safe_select_image(image: Locator) -> None:
    """이미지 컴포넌트 하나의 그림을 눌러 선택한다 — 비어 있는 사진 설명 칸 · 정렬 도구 막대는 선택해야 나타난다 (D101).

    그림이 버튼 · 링크 안이면 누르지 않는다. 그림 가운데를 다른 요소가 가리면 Playwright 가 누르지 않고 기다리다 실패.
    """
    _select_picture(image, IMAGE_RESOURCE, "이미지")


def safe_select_sticker(sticker: Locator) -> None:
    """스티커 컴포넌트 하나의 그림을 눌러 선택한다 — 정렬 도구 막대는 선택해야 나타난다 (D57)."""
    _select_picture(sticker, STICKER_IMAGE, "스티커")


def _select_picture(component: Locator, picture_selector: str, what: str) -> None:
    _require_one(component, f"{what} 컴포넌트")
    pictures = component.locator(picture_selector)
    _require_one(pictures, f"{what} 컴포넌트 안 그림")
    if pictures.evaluate(f"el => el.closest({json.dumps(INTERACTIVE_SELECTOR)}) !== null"):
        raise PublishGuardError(f"{what} 그림이 버튼 · 링크 안에 있어 누르지 않았습니다")
    pictures.click()


def _require_one(targets: Locator, what: str) -> None:
    count = targets.count()
    if count != 1:
        raise PublishGuardError(f"{what} 이 {count}개라 누르지 않았습니다 — 정확히 1개일 때만 누릅니다")


def _click_only_one(
    targets: Locator, what: str, rules: PublisherConfig, *, text_only: bool = False, timeout_ms: float | None = None
) -> None:
    _require_one(targets, what)
    # 텍스트로 찾은 대상이 버튼 안이면 이름표 검사를 건너뛰는 길이 됨 → 버튼은 safe_click 으로만
    if text_only and targets.evaluate(f"el => el.closest({json.dumps(INTERACTIVE_SELECTOR)}) !== null"):
        raise PublishGuardError(
            f"{what} 은 버튼 · 링크 안에 있어 누르지 않았습니다 — safe_click 으로 이름표를 지정하세요"
        )
    reason = blocked_reason(_read_texts(targets), rules)
    if reason is not None:
        raise PublishGuardError(f"{what} 을 누르지 않았습니다 — {reason}")
    targets.click(timeout=timeout_ms)


def blocked_reason(texts: list[str], rules: PublisherConfig) -> str | None:
    # 이름표는 aria-labelledby · 이미지 alt 로도 붙음 → 그 셋을 못 읽으면 무엇인지 모르는 것
    if not texts:
        return "보이는 텍스트 · aria-label · title 을 읽지 못했습니다"
    forbidden = re.compile(rules.forbidden_click_pattern)
    hits = [text for text in texts if text not in rules.allowed_click_texts and forbidden.search(text)]
    if hits:
        return f"금지 패턴에 걸립니다: {hits}"
    return None


def _read_texts(target: Locator) -> list[str]:
    values = [target.inner_text(), target.get_attribute("aria-label"), target.get_attribute("title")]
    normalized = (one_line(value) for value in values if value is not None)
    return [text for text in normalized if text]
