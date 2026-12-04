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

AI_MARK = ".se-set-ai-mark-button"
AI_MARK_TEXT = ".se-set-ai-mark-button-text"
AI_MARK_TOGGLE = "button.se-set-ai-mark-button-toggle"
AI_MARK_LABEL = "AI 활용 설정"
IMAGE_RESOURCE = "img.se-image-resource"
STICKER_IMAGE = "img.se-sticker-image"
QUOTE_TEXT = ".se-quote .se-text-paragraph"
BUBBLE_LABEL = "인용구 3"
BUBBLE_GROUP = "propertyToolbar"
BUBBLE_VALUE = "quotation_bubble"
PUBLISH_LABEL = "발행"
TAG_INPUT = "#tag-input"
THEME_BUTTON = "주제 목록 버튼"
THEME_ALWAYS = "#autoByCategoryYn"
THEME_CONFIRM_LABEL = "확인"
THEME_POPUP_XPATH = f"xpath=ancestor::*[.//button[normalize-space(.)='{THEME_CONFIRM_LABEL}']][1]"
RADIO_LABEL_JS = "(radio) => radio.labels && radio.labels.length === 1 ? radio.labels[0].textContent.trim() : null"
COMMENT_OPEN_PREFIX = "댓글"
COMMENT_BOX_ID = re.compile(r"naverComment_\d+_\d+")
COMMENT_SUBMIT = 'button.u_cbox_btn_upload[data-action="write#request"]'
COMMENT_SUBMIT_LABEL = "등록"
LIKE_AREA_ID = re.compile(r"area_sympathy\d+")
MY_LIKE = ".my_reaction a.u_likeit_button._face"
LikeState = Literal["on", "off", "unknown"]
BUDDY_ADD_LABEL = "이웃추가"
BUDDY_MUTUAL_LABEL = "서로이웃"
BUDDY_NEXT_LABEL = "다음"
BUDDY_ADD_FORM = 'form[name="buddyFrm"]'
BUDDY_MUTUAL_RADIO = "#each_buddy_add"
BUDDY_MUTUAL_RADIO_LABEL = 'label[for="each_buddy_add"]'
BUDDY_NEXT = "a._buddyAddNext"
BUDDY_APPLY_FORM = 'form[name="buddyApplyFrm"]'
BUDDY_RELATION = 'input[name="relation"]'
BUDDY_MESSAGE = "textarea#message"
BUDDY_SUBMIT = "a._addBothBuddy"
MUTUAL_RELATION = "1"
DISABLED_CLASS = "disabled"
CHECKED_RELATIONS_JS = (
    "(form) => Array.from(form.querySelectorAll('input[name=relation]')).filter((r) => r.checked).map((r) => r.value)"
)
PUBLISH_LAYER_TIMEOUT_SECONDS = 10
PUBLISH_LAYER_SETTLE_SECONDS = 0.5
POLL_SECONDS = 0.25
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
    pass


def safe_click(
    scope: Scope, label: str, rules: PublisherConfig, *, role: ClickRole = "button", timeout_ms: float | None = None
) -> None:
    targets = scope.get_by_role(role, name=label, exact=True)
    _click_only_one(targets, f"이름표 「{label}」인 {role}", rules, timeout_ms=timeout_ms)


def safe_click_text(scope: Scope, text: str, rules: PublisherConfig) -> None:
    _click_only_one(scope.get_by_text(text, exact=True), f"텍스트 「{text}」", rules, text_only=True)


def safe_open_publish_layer(
    page: Page, rules: PublisherConfig, *, timeout_seconds: float = PUBLISH_LAYER_TIMEOUT_SECONDS
) -> None:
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
            "에디터 헤더의 「발행」을 눌렀지만 발행 창이 예상한 모양(태그 칸 · 「발행」 2개)으로 열리지 않았습니다"
            " — 무엇이 열렸는지 몰라 멈춥니다"
        )


def safe_open_theme_list(page: Page, rules: PublisherConfig) -> None:
    links = page.locator(f'[aria-label="{THEME_BUTTON}"]').filter(visible=True)
    _require_one(links, f"보이는 「{THEME_BUTTON}」")
    if not links.evaluate(IN_PUBLISH_LAYER_JS, [TAG_INPUT, PUBLISH_LABEL]):
        raise PublishGuardError(f"「{THEME_BUTTON}」이 발행 창 밖이라 누르지 않았습니다")
    reason = blocked_reason(_read_texts(links), rules)
    if reason is not None:
        raise PublishGuardError(f"「{THEME_BUTTON}」을 누르지 않았습니다 — {reason}")
    links.click()


def theme_list_open(page: Page) -> bool:
    return page.locator(THEME_ALWAYS).filter(visible=True).count() > 0


def theme_popup(page: Page) -> Locator:
    return page.locator(THEME_ALWAYS).filter(visible=True).locator(THEME_POPUP_XPATH)


def picked_theme(page: Page) -> str | None:
    if page.locator(THEME_ALWAYS).filter(visible=True).count() != 1:
        return None
    picked = theme_popup(page).locator("input[type=radio]:checked")
    return picked.evaluate(RADIO_LABEL_JS) if picked.count() == 1 else None


def safe_confirm_theme(page: Page, theme: str, rules: PublisherConfig) -> None:
    always = page.locator(THEME_ALWAYS).filter(visible=True)
    _require_one(always, "보이는 「이 카테고리의 글은 항상 이 주제로 분류」 칸")
    if always.is_checked():
        raise PublishGuardError(
            "「이 카테고리의 글은 항상 이 주제로 분류」가 켜져 있어 「확인」을 누르지 않았습니다"
            " — 누르면 그 카테고리의 모든 글의 주제 설정이 바뀝니다"
        )
    found = picked_theme(page)
    if found != theme:
        raise PublishGuardError(
            f"골라진 글 주제가 「{found}」라 「확인」을 누르지 않았습니다 — 「{theme}」일 때만 누릅니다"
        )
    buttons = page.get_by_role("button", name=THEME_CONFIRM_LABEL, exact=True)
    _require_one(buttons, f"이름표 「{THEME_CONFIRM_LABEL}」인 button")
    inside = theme_popup(page).get_by_role("button", name=THEME_CONFIRM_LABEL, exact=True)
    _require_one(inside, f"「주제 설정」 창 안 「{THEME_CONFIRM_LABEL}」")
    reason = blocked_reason(_read_texts(buttons), rules)
    if reason is not None:
        raise PublishGuardError(f"「{THEME_CONFIRM_LABEL}」을 누르지 않았습니다 — {reason}")
    buttons.click()


def _publish_layer_open(page: Page, buttons: Locator) -> bool:
    return page.locator(TAG_INPUT).filter(visible=True).count() == 1 and buttons.count() == 2


def _publish_layer_settled(page: Page, buttons: Locator, timeout_seconds: float) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if _publish_layer_open(page, buttons):
            time.sleep(PUBLISH_LAYER_SETTLE_SECONDS)
            if _publish_layer_open(page, buttons):
                return True
        time.sleep(POLL_SECONDS)
    return False


def safe_open_comment_box(button: Locator, rules: PublisherConfig) -> None:
    _require_one(button, "「댓글」 버튼")
    texts = _read_texts(button)
    reason = blocked_reason(texts, rules)
    if reason is not None:
        raise PublishGuardError(f"「댓글」 버튼을 누르지 않았습니다 — {reason}")
    if not texts[0].startswith(COMMENT_OPEN_PREFIX):
        raise PublishGuardError(
            f"버튼 글자가 「{COMMENT_OPEN_PREFIX}」로 시작하지 않아 누르지 않았습니다: {texts[0]!r}"
        )
    button.click()


def safe_submit_comment(box: Locator) -> None:
    _require_one(box, "댓글 상자")
    box_id = box.get_attribute("id") or ""
    if not COMMENT_BOX_ID.fullmatch(box_id):
        raise PublishGuardError(f"id 가 「{box_id}」라 댓글 상자가 아니어서 「등록」을 누르지 않았습니다")
    buttons = box.locator(COMMENT_SUBMIT).filter(visible=True)
    _require_one(buttons, f"댓글 상자 안 보이는 「{COMMENT_SUBMIT_LABEL}」")
    label = " ".join(buttons.inner_text().split())
    if label != COMMENT_SUBMIT_LABEL:
        raise PublishGuardError(f"「{COMMENT_SUBMIT_LABEL}」 자리의 버튼 글자가 「{label}」라 누르지 않았습니다")
    buttons.click()


def like_state(button: Locator) -> LikeState:
    classes = (button.get_attribute("class") or "").split()
    pressed = button.get_attribute("aria-pressed")
    if "on" in classes and pressed == "true":
        return "on"
    if "off" in classes and pressed == "false":
        return "off"
    return "unknown"


def safe_press_like(area: Locator) -> None:
    _require_one(area, "공감 영역")
    area_id = area.get_attribute("id") or ""
    if not LIKE_AREA_ID.fullmatch(area_id):
        raise PublishGuardError(f"id 가 「{area_id}」라 글의 공감 영역이 아니어서 누르지 않았습니다")
    button = area.locator(MY_LIKE)
    _require_one(button, "내 공감 버튼")
    state = like_state(button)
    if state != "off":
        raise PublishGuardError(
            f"이미 눌린 공감이거나 상태를 모르는 버튼({state})이라 누르지 않았습니다 — 누르면 취소된다"
        )
    button.click()


def safe_open_buddy_popup(button: Locator) -> None:
    _require_one(button, "보이는 이웃 버튼")
    label = one_line(button.inner_text())
    if label != BUDDY_ADD_LABEL:
        raise PublishGuardError(
            f"이웃 버튼 글자가 「{label}」라 누르지 않았습니다 — 「{BUDDY_ADD_LABEL}」일 때만 신청 창을 엽니다"
        )
    button.click()


def mutual_choice_closed(radio: Locator) -> bool:
    return radio.is_disabled() or DISABLED_CLASS in (radio.get_attribute("class") or "").split()


def safe_choose_mutual(popup: Page) -> None:
    form = popup.locator(BUDDY_ADD_FORM)
    _require_one(form, "이웃추가 양식(buddyFrm)")
    radio = form.locator(BUDDY_MUTUAL_RADIO)
    _require_one(radio, "「서로이웃」 선택지")
    if mutual_choice_closed(radio):
        raise PublishGuardError(
            "「서로이웃」 선택지가 꺼져 있어 누르지 않았습니다 — 서로이웃 신청을 받지 않는 블로거입니다"
        )
    label = form.locator(BUDDY_MUTUAL_RADIO_LABEL).filter(visible=True)
    _require_one(label, "보이는 「서로이웃」 이름표")
    text = one_line(label.inner_text())
    if text != BUDDY_MUTUAL_LABEL:
        raise PublishGuardError(f"「서로이웃」 자리의 이름표 글자가 「{text}」라 누르지 않았습니다")
    label.click()
    picked = form.evaluate(CHECKED_RELATIONS_JS)
    if picked != [MUTUAL_RELATION]:
        raise PublishGuardError(f"「서로이웃」을 눌렀지만 골라진 값이 {picked} 라 멈춥니다")


def safe_buddy_next(popup: Page) -> None:
    form = popup.locator(BUDDY_ADD_FORM)
    _require_one(form, "이웃추가 양식(buddyFrm)")
    picked = form.evaluate(CHECKED_RELATIONS_JS)
    if picked != [MUTUAL_RELATION]:
        raise PublishGuardError(
            f"골라진 값이 {picked} 라 「{BUDDY_NEXT_LABEL}」을 누르지 않았습니다"
            " — 「서로이웃」(1) 하나일 때만 누릅니다. 「이웃」(0)으로 넘어가면 한쪽 이웃으로 추가됩니다"
        )
    buttons = form.locator(BUDDY_NEXT).filter(visible=True)
    _require_one(buttons, f"양식 안 보이는 첫 「{BUDDY_NEXT_LABEL}」")
    _require_label(buttons, BUDDY_NEXT_LABEL)
    buttons.click()


def safe_submit_buddy(popup: Page, message: str) -> None:
    form = popup.locator(BUDDY_APPLY_FORM)
    _require_one(form, "서로이웃 신청 양식(buddyApplyFrm)")
    relation = form.locator(BUDDY_RELATION)
    _require_one(relation, "신청 양식의 relation 칸")
    if relation.input_value() != MUTUAL_RELATION:
        raise PublishGuardError(f"신청 양식의 relation 값이 「{relation.input_value()}」라 누르지 않았습니다")
    field = form.locator(BUDDY_MESSAGE)
    _require_one(field, "신청 메시지 칸")
    typed = one_line(field.input_value())
    if typed != message:
        raise PublishGuardError(f"메시지 칸 글자가 메시지와 달라 누르지 않았습니다 ({typed!r})")
    buttons = form.locator(BUDDY_SUBMIT).filter(visible=True)
    _require_one(buttons, f"양식 안 보이는 마지막 「{BUDDY_NEXT_LABEL}」")
    _require_label(buttons, BUDDY_NEXT_LABEL)
    buttons.click()


def _require_label(button: Locator, expected: str) -> None:
    label = one_line(button.inner_text())
    if label != expected:
        raise PublishGuardError(f"「{expected}」 자리의 버튼 글자가 「{label}」라 누르지 않았습니다")


def safe_toggle_ai_mark(image: Locator, rules: PublisherConfig) -> None:
    _require_one(image, "이미지 컴포넌트")
    marks = image.locator(AI_MARK)
    _require_one(marks, "「AI 활용 설정」 묶음")
    texts = marks.locator(AI_MARK_TEXT)
    _require_one(texts, "「AI 활용 설정」 글자")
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
    _require_one(component, "인용구 컴포넌트")
    paragraphs = component.locator(QUOTE_TEXT)
    if paragraphs.count() == 0:
        raise PublishGuardError("인용구 글자 줄이 없어 누르지 않았습니다")
    first = paragraphs.first
    if first.evaluate(f"el => el.closest({json.dumps(INTERACTIVE_SELECTOR)}) !== null"):
        raise PublishGuardError("인용구 글자가 버튼 · 링크 안에 있어 누르지 않았습니다")
    first.click()


def safe_set_quote_bubble(page: Page, rules: PublisherConfig) -> None:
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
    _select_picture(image, IMAGE_RESOURCE, "이미지")


def safe_select_sticker(sticker: Locator) -> None:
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
    if text_only and targets.evaluate(f"el => el.closest({json.dumps(INTERACTIVE_SELECTOR)}) !== null"):
        raise PublishGuardError(
            f"{what} 은 버튼 · 링크 안에 있어 누르지 않았습니다 — safe_click 으로 이름표를 지정하세요"
        )
    reason = blocked_reason(_read_texts(targets), rules)
    if reason is not None:
        raise PublishGuardError(f"{what} 을 누르지 않았습니다 — {reason}")
    targets.click(timeout=timeout_ms)


def blocked_reason(texts: list[str], rules: PublisherConfig) -> str | None:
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
