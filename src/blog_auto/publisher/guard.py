"""클릭 가드 — 브라우저의 모든 클릭은 `safe_click` · `safe_click_text` 를 지난다 (DESIGN §7.6)."""

import json
import re
from typing import Literal

from playwright.sync_api import Frame, Locator, Page

from blog_auto.config import PublisherConfig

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
    normalized = (" ".join(value.split()) for value in values if value is not None)
    return [text for text in normalized if text]
