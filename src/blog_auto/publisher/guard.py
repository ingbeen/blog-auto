"""클릭 가드 — 브라우저의 모든 클릭은 `safe_click` · `safe_click_text` 를 지난다 (DESIGN §7.6)."""

import json
import re
from typing import Literal

from playwright.sync_api import Frame, Locator, Page

from blog_auto.config import PublisherConfig

ClickRole = Literal["button", "link", "menuitem", "option"]
Scope = Page | Frame | Locator
INTERACTIVE_SELECTOR = "button, a, [role=button], [role=link], [role=menuitem], [role=option], [role=tab]"


class PublishGuardError(Exception):
    """누르지 않았음 — 대상이 1개가 아니거나, 금지 패턴(발행 · 삭제 등)에 걸리거나, 무엇인지 읽지 못함.

    실패 갈래는 auth (DESIGN §9).
    """


def safe_click(scope: Scope, label: str, rules: PublisherConfig, *, role: ClickRole = "button") -> None:
    # 숨은 요소는 세지 않음 — get_by_role 기본값
    _click_only_one(scope.get_by_role(role, name=label, exact=True), f"이름표 「{label}」인 {role}", rules)


def safe_click_text(scope: Scope, text: str, rules: PublisherConfig) -> None:
    """버튼이 아닌 글 영역(에디터 제목 · 본문)을 눌러 커서를 둔다. 버튼 · 링크 안의 텍스트면 누르지 않는다."""
    _click_only_one(scope.get_by_text(text, exact=True), f"텍스트 「{text}」", rules, text_only=True)


def _click_only_one(targets: Locator, what: str, rules: PublisherConfig, *, text_only: bool = False) -> None:
    count = targets.count()
    if count != 1:
        raise PublishGuardError(f"{what} 이 {count}개라 누르지 않았습니다 — 정확히 1개일 때만 누릅니다")
    # 텍스트로 찾은 대상이 버튼 안이면 이름표 검사를 건너뛰는 길이 됨 → 버튼은 safe_click 으로만
    if text_only and targets.evaluate(f"el => el.closest({json.dumps(INTERACTIVE_SELECTOR)}) !== null"):
        raise PublishGuardError(
            f"{what} 은 버튼 · 링크 안에 있어 누르지 않았습니다 — safe_click 으로 이름표를 지정하세요"
        )
    reason = blocked_reason(_read_texts(targets), rules)
    if reason is not None:
        raise PublishGuardError(f"{what} 을 누르지 않았습니다 — {reason}")
    targets.click()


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
