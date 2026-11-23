"""클릭 가드 — 발행 계열 · 무엇인지 모르는 것 · 1개가 아닌 것은 누르지 않고, 임시저장은 누른다.

시스템 크롬을 헤드리스 · 임시 프로필로 띄워 가짜 HTML 에서 실제 `safe_click` 을 돌린다.
가드가 무엇을 막는지는 Playwright 가 실제 DOM 에서 이름을 계산하는 방식에 달려 있어서다. 네트워크는 쓰지 않는다.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

from blog_auto.config import PublisherConfig, load_settings
from blog_auto.publisher.editor import Editor, EditorError
from blog_auto.publisher.guard import (
    PublishGuardError,
    safe_click,
    safe_click_text,
    safe_open_publish_layer,
    safe_select_image,
    safe_select_quote,
    safe_select_sticker,
    safe_set_quote_bubble,
    safe_toggle_ai_mark,
)

WriteConfig = Callable[[dict[str, str]], Path]

# 누르면 data-id 가 window.clicked 에 쌓임
CLICK_SCRIPT = "<script>window.clicked = [];</script>"


def _button(data_id: str, inner: str, attrs: str = "") -> str:
    return f'<button data-id="{data_id}" {attrs} onclick="window.clicked.push(this.dataset.id)">{inner}</button>'


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(channel="chrome", headless=True)
        yield launched
        launched.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    opened = browser.new_page()
    yield opened
    opened.close()


@pytest.fixture
def rules(write_config: WriteConfig, tmp_path: Path) -> PublisherConfig:
    # 예시 설정의 기본값 그대로 — 기본 패턴을 약하게 고치면 여기서 걸림
    return load_settings(write_config({}), tmp_path / ".env").publisher


def _paragraph(data_id: str, text: str) -> str:
    return f'<p data-id="{data_id}" onclick="window.clicked.push(this.dataset.id)">{text}</p>'


def _show(page: Page, *elements: str) -> None:
    page.set_content(CLICK_SCRIPT + "".join(elements))


def _clicked(page: Page) -> list[str]:
    return page.evaluate("window.clicked")


@pytest.mark.parametrize("label", ["발행", "예약 발행", "공개 설정"])
def test_publish_buttons_are_blocked(page: Page, rules: PublisherConfig, label: str) -> None:
    """발행 계열 버튼은 누르지 않는다.

    Given: 이름표가 발행 계열인 버튼 하나
    When: 그 이름표로 safe_click 하면
    Then: PublishGuardError, 아무것도 눌리지 않음
    """
    _show(page, _button("target", label))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click(page, label, rules)

    assert _clicked(page) == []


def test_delete_button_is_blocked(page: Page, rules: PublisherConfig) -> None:
    """삭제는 되돌릴 수 없어 누르지 않는다 — 기존 글이 있는 블로그다 (D07).

    Given: 「삭제」 버튼
    When: safe_click 하면
    Then: PublishGuardError, 눌리지 않음
    """
    _show(page, _button("delete", "삭제"))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click(page, "삭제", rules)

    assert _clicked(page) == []


def test_temp_save_is_clicked_once(page: Page, rules: PublisherConfig) -> None:
    """임시저장은 허용 목록이라 누른다 — 같은 화면의 발행 버튼은 건드리지 않는다.

    Given: 「임시저장」 · 「발행」 버튼
    When: 「임시저장」으로 safe_click 하면
    Then: 임시저장만 한 번 눌림
    """
    _show(page, _button("save", "임시저장"), _button("publish", "발행"))

    safe_click(page, "임시저장", rules)

    assert _clicked(page) == ["save"]


def test_ordinary_button_is_clicked(page: Page, rules: PublisherConfig) -> None:
    """금지 패턴에 안 걸리는 에디터 버튼은 누른다 — 가드가 모든 클릭을 막지는 않는다.

    Given: 「인용구」 버튼
    When: safe_click 하면
    Then: 한 번 눌림
    """
    _show(page, _button("quote", "인용구"))

    safe_click(page, "인용구", rules)

    assert _clicked(page) == ["quote"]


def test_duplicate_labels_are_blocked(page: Page, rules: PublisherConfig) -> None:
    """같은 이름표가 2개면 어느 것도 누르지 않는다.

    Given: 「임시저장」 버튼 2개
    When: safe_click 하면
    Then: PublishGuardError(2개), 아무것도 눌리지 않음
    """
    _show(page, _button("first", "임시저장"), _button("second", "임시저장"))

    with pytest.raises(PublishGuardError, match="2개"):
        safe_click(page, "임시저장", rules)

    assert _clicked(page) == []


def test_missing_label_is_blocked(page: Page, rules: PublisherConfig) -> None:
    """이름표가 없으면 다른 것을 누르지 않고 멈춘다 (0개 경계).

    Given: 「발행」 버튼만 있는 화면
    When: 「임시저장」으로 safe_click 하면
    Then: PublishGuardError(0개), 아무것도 눌리지 않음
    """
    _show(page, _button("publish", "발행"))

    with pytest.raises(PublishGuardError, match="0개"):
        safe_click(page, "임시저장", rules)

    assert _clicked(page) == []


def test_hidden_duplicate_is_not_counted(page: Page, rules: PublisherConfig) -> None:
    """숨은 같은 이름표는 세지 않는다 — 사람도 누를 수 없는 요소다.

    Given: 숨은 「임시저장」 하나와 보이는 「임시저장」 하나
    When: safe_click 하면
    Then: 보이는 것만 한 번 눌림
    """
    _show(page, _button("hidden", "임시저장", 'style="display:none"'), _button("visible", "임시저장"))

    safe_click(page, "임시저장", rules)

    assert _clicked(page) == ["visible"]


def test_unreadable_button_is_blocked(page: Page, rules: PublisherConfig) -> None:
    """이름이 이미지 alt 에서만 오면 무엇인지 읽지 못한 것으로 보고 막는다.

    Given: 텍스트 · aria-label · title 없이 alt="임시저장" 이미지만 든 버튼
    When: 「임시저장」으로 safe_click 하면
    Then: PublishGuardError(읽지 못함), 눌리지 않음
    """
    _show(page, _button("icon", '<img alt="임시저장">'))

    with pytest.raises(PublishGuardError, match="읽지 못했습니다"):
        safe_click(page, "임시저장", rules)

    assert _clicked(page) == []


def test_forbidden_title_overrides_allowed_text(page: Page, rules: PublisherConfig) -> None:
    """보이는 텍스트가 허용 목록이어도 title 이 발행 계열이면 막는다.

    Given: 텍스트 「임시저장」, title 「발행」인 버튼
    When: 「임시저장」으로 safe_click 하면
    Then: PublishGuardError, 눌리지 않음
    """
    _show(page, _button("mixed", "임시저장", 'title="발행"'))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click(page, "임시저장", rules)

    assert _clicked(page) == []


def test_allowed_text_must_match_exactly(page: Page, rules: PublisherConfig) -> None:
    """허용 목록은 정확히 같을 때만 통한다 — 「임시저장」이 들어 있다고 통과하지 않는다.

    Given: 「발행 전 임시저장」 버튼
    When: 그 이름표로 safe_click 하면
    Then: PublishGuardError, 눌리지 않음
    """
    _show(page, _button("prefixed", "발행 전 임시저장"))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click(page, "발행 전 임시저장", rules)

    assert _clicked(page) == []


def test_allowed_text_passes_forbidden_pattern(page: Page, rules: PublisherConfig) -> None:
    """금지 패턴에 걸려도 허용 목록과 정확히 같으면 누른다 — 허용 목록이 금지 패턴보다 앞선다.

    Given: 금지 패턴이 「저장」으로 넓어진 규칙, 「임시저장」 버튼
    When: 「임시저장」으로 safe_click 하면
    Then: 한 번 눌림
    """
    widened = rules.model_copy(update={"forbidden_click_pattern": "저장"})
    _show(page, _button("save", "임시저장"))

    safe_click(page, "임시저장", widened)

    assert _clicked(page) == ["save"]


def test_text_area_is_clicked(page: Page, rules: PublisherConfig) -> None:
    """버튼이 아닌 글 영역은 보이는 텍스트로 찾아 누른다 — 에디터 제목 · 본문에 커서를 둘 때.

    Given: 「제목」 문단과 「발행」 버튼
    When: 「제목」으로 safe_click_text 하면
    Then: 문단만 한 번 눌림
    """
    _show(page, _paragraph("title", "제목"), _button("publish", "발행"))

    safe_click_text(page, "제목", rules)

    assert _clicked(page) == ["title"]


def test_text_inside_button_is_blocked(page: Page, rules: PublisherConfig) -> None:
    """버튼 안의 텍스트는 safe_click_text 로 누르지 않는다 — 버튼의 이름표 검사를 건너뛰는 길이 되므로.

    Given: 「저장」 span 이 든 버튼
    When: 「저장」으로 safe_click_text 하면
    Then: PublishGuardError(버튼 안), 눌리지 않음
    """
    _show(page, _button("save", "<span>저장</span>"))

    with pytest.raises(PublishGuardError, match="버튼 · 링크 안"):
        safe_click_text(page, "저장", rules)

    assert _clicked(page) == []


def test_forbidden_text_area_is_blocked(page: Page, rules: PublisherConfig) -> None:
    """글 영역이어도 금지 패턴에 걸리면 누르지 않는다.

    Given: 「발행」 문단
    When: safe_click_text 하면
    Then: PublishGuardError, 눌리지 않음
    """
    _show(page, _paragraph("text", "발행"))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click_text(page, "발행", rules)

    assert _clicked(page) == []


def _image_component(
    data_id: str, label: str = "AI 활용 설정", *, toggle_attrs: str = "", inside_mark: str = "", picture: str = ""
) -> str:
    """에디터 이미지 컴포넌트를 본뜬 것 (docs/POC.md P12) — 그림 · 「사진 삭제」 · 「AI 활용 설정」(글자는 숨김)."""
    click = 'onclick="window.clicked.push(this.dataset.id)"'
    image = f'<img class="se-image-resource" src="data:," width="200" height="100" data-id="{data_id}-img" {click}>'
    return (
        f'<div class="se-component se-image">{picture or image}'
        f'<button class="se-image-delete-button" data-id="{data_id}-delete" {click}>'
        '<span class="se-blind">사진 삭제</span></button>'
        f'<div class="se-set-ai-mark-button"><p class="se-set-ai-mark-button-text" style="display:none">{label}</p>'
        f'<button type="button" class="se-set-ai-mark-button-toggle" style="width:24px;height:16px" '
        f'data-id="{data_id}-ai" {toggle_attrs} {click}></button>{inside_mark}</div></div>'
    )


IMAGES = "div.se-image"


def test_ai_mark_toggles_only_the_target_image(page: Page, rules: PublisherConfig) -> None:
    """「AI 활용 설정」은 겨냥한 이미지 컴포넌트의 토글만 누른다 — 화면에 숨은 글자도 DOM 으로 읽는다 (D41 · P12).

    Given: 이미지 컴포넌트 2개 (글자는 display:none)
    When: 두 번째 컴포넌트로 safe_toggle_ai_mark 하면
    Then: 두 번째 토글만 한 번 눌림 — 그림 · 「사진 삭제」 · 첫 번째 토글은 안 눌림
    """
    _show(page, _image_component("first"), _image_component("second"))

    safe_toggle_ai_mark(page.locator(IMAGES).nth(1), rules)

    assert _clicked(page) == ["second-ai"]


@pytest.mark.parametrize(
    ("component", "word"),
    [
        (_image_component("x", "AI 생성 표시"), "글자"),
        (_image_component("x", inside_mark='<button data-id="x-other">설정</button>'), "버튼 이 2개"),
        (_image_component("x", toggle_attrs='aria-label="삭제"'), "금지 패턴"),
    ],
    ids=["other_label", "extra_button_in_mark", "forbidden_toggle_label"],
)
def test_ai_mark_is_blocked_unless_it_is_exactly_that_toggle(
    page: Page, rules: PublisherConfig, component: str, word: str
) -> None:
    """글자가 「AI 활용 설정」이 아니거나, 묶음에 버튼이 더 있거나, 토글이 금지 패턴이면 누르지 않는다.

    Given: 조건을 하나씩 어긴 이미지 컴포넌트
    When: safe_toggle_ai_mark 하면
    Then: PublishGuardError, 아무것도 눌리지 않음
    """
    _show(page, component)

    with pytest.raises(PublishGuardError, match=word):
        safe_toggle_ai_mark(page.locator(IMAGES), rules)

    assert _clicked(page) == []


def test_ai_mark_needs_exactly_one_image(page: Page, rules: PublisherConfig) -> None:
    """이미지 컴포넌트를 하나로 좁히지 않으면 누르지 않는다 — 묶음이 하나뿐이어도 어느 그림의 것인지 모르므로.

    Given: 「AI 활용 설정」이 있는 이미지 컴포넌트와 없는 이미지 컴포넌트
    When: 둘 다 걸리는 로케이터로 safe_toggle_ai_mark 하면
    Then: PublishGuardError(2개), 눌리지 않음
    """
    bare = (
        '<div class="se-component se-image"><img class="se-image-resource" src="data:," width="200" height="100"></div>'
    )
    _show(page, _image_component("first"), bare)

    with pytest.raises(PublishGuardError, match="2개"):
        safe_toggle_ai_mark(page.locator(IMAGES), rules)

    assert _clicked(page) == []


def test_select_image_clicks_only_the_picture(page: Page) -> None:
    """사진 설명 칸을 띄우려고 그 컴포넌트의 그림만 누른다 (D101 · P12).

    Given: 이미지 컴포넌트 2개
    When: 첫 번째로 safe_select_image 하면
    Then: 첫 번째 그림만 한 번 눌림 — 「사진 삭제」 · 토글은 안 눌림
    """
    _show(page, _image_component("first"), _image_component("second"))

    safe_select_image(page.locator(IMAGES).nth(0))

    assert _clicked(page) == ["first-img"]


def test_picture_inside_link_is_blocked(page: Page) -> None:
    """그림이 링크 안이면 누르지 않는다 — 누르면 링크를 따라갈 수 있다.

    Given: 링크로 감싼 그림
    When: safe_select_image 하면
    Then: PublishGuardError(버튼 · 링크 안), 눌리지 않음
    """
    linked = '<a href="#" data-id="x-link"><img class="se-image-resource" src="data:," width="200" height="100"></a>'
    _show(page, _image_component("x", picture=linked))

    with pytest.raises(PublishGuardError, match="버튼 · 링크 안"):
        safe_select_image(page.locator(IMAGES))

    assert _clicked(page) == []


def _sticker_component(data_id: str, picture: str | None = None) -> str:
    default = (
        f'<img class="se-sticker-image" data-id="{data_id}-img" onclick="window.clicked.push(this.dataset.id)"'
        ' src="data:," width="100" height="100">'
    )
    return (
        '<div class="se-component se-sticker"><div class="se-section se-section-sticker se-section-align-left">'
        f'<div class="se-module se-module-sticker">{picture or default}</div></div></div>'
    )


def test_select_sticker_clicks_only_that_picture(page: Page) -> None:
    """스티커 고르기는 그 컴포넌트의 그림 하나만 누른다 — 정렬 도구 막대를 띄우려고 (D57).

    Given: 스티커 컴포넌트 2개
    When: 두 번째로 safe_select_sticker 하면
    Then: 두 번째 그림만 한 번 눌림
    """
    _show(page, _sticker_component("first"), _sticker_component("second"))

    safe_select_sticker(page.locator(".se-component.se-sticker").nth(1))

    assert _clicked(page) == ["second-img"]


def test_sticker_picture_inside_link_is_blocked(page: Page) -> None:
    """스티커 그림이 링크 안이면 누르지 않는다 — 글 화면처럼 링크로 감싼 모양이면 (P13).

    Given: 링크로 감싼 스티커 그림
    When: safe_select_sticker 하면
    Then: PublishGuardError(버튼 · 링크 안), 눌리지 않음
    """
    linked = '<a href="#" data-id="x-link"><img class="se-sticker-image" src="data:," width="100" height="100"></a>'
    _show(page, _sticker_component("x", picture=linked))

    with pytest.raises(PublishGuardError, match="버튼 · 링크 안"):
        safe_select_sticker(page.locator(".se-component.se-sticker"))

    assert _clicked(page) == []


def test_duplicate_text_is_blocked(page: Page, rules: PublisherConfig) -> None:
    """같은 텍스트가 2곳이면 어느 것도 누르지 않는다.

    Given: 「제목」 문단 2개
    When: safe_click_text 하면
    Then: PublishGuardError(2개), 눌리지 않음
    """
    _show(page, _paragraph("first", "제목"), _paragraph("second", "제목"))

    with pytest.raises(PublishGuardError, match="2개"):
        safe_click_text(page, "제목", rules)

    assert _clicked(page) == []


# ---------------------------------------------------------------- 발행 창 열기 (D137) — P19 의 형제 구조를 흉내
# 머리줄 「발행」과 발행 창은 같은 상자의 형제, 최종 「발행」은 창 안 (docs/POC.md P19)
OPEN_SCRIPT = "document.getElementById('layer').style.display = 'block'"
HIDDEN_TAG_INPUT = '<input id="tag-input" style="display:none">'
# 눌린 뒤에 숨긴다 — mousedown 에 바로 숨기면 click 이 그 버튼에 닿지 않는다
OPEN_AND_HIDE_HEADER_SCRIPT = OPEN_SCRIPT + "; setTimeout(() => { this.style.visibility = 'hidden' }, 50)"


def _publish_header(
    *, layer_open: bool = False, header: str = "", open_script: str = OPEN_SCRIPT, tag_input: str = ""
) -> str:
    open_button = header or _button("open", "발행", f'onmousedown="{open_script}"')
    display = "block" if layer_open else "none"
    tag = tag_input or '<input id="tag-input" role="combobox" placeholder="태그 입력 (최대 30개)">'
    return (
        '<div class="header"><div class="publish_area"><div>'
        f"{open_button}"
        f'<div id="layer" style="display:{display}"><div class="content">'
        '<button aria-label="카테고리 목록 버튼">정책 · 지원금 · 세금</button>'
        f"{tag}"
        f'<div class="btns">{_button("confirm", "발행")}</div>'
        "</div></div>"
        "</div></div></div>"
    )


def test_publish_layer_opens_only_from_the_header_button(page: Page, rules: PublisherConfig) -> None:
    """태그를 넣으려고 머리줄 「발행」으로 발행 창을 «여는» 것만 허용한다 (D137).

    Given: 발행 창이 닫혀 있고 보이는 「발행」은 머리줄 버튼 하나
    When: safe_open_publish_layer 하면
    Then: 머리줄 버튼만 눌리고 창(태그 칸)이 보인다 — 창 안 최종 「발행」은 안 눌림
    """
    _show(page, _publish_header())

    safe_open_publish_layer(page, rules)

    assert _clicked(page) == ["open"]
    assert page.locator("#tag-input").is_visible()


@pytest.mark.parametrize(
    ("markup", "message"),
    [
        (_publish_header(layer_open=True), "이미 열려"),
        (_publish_header(layer_open=True, header=" ", tag_input=HIDDEN_TAG_INPUT), "창 안"),
        (_publish_header(header=_button("open", "발행") + _button("open2", "발행")), "2개"),
        (_publish_header(header=" "), "0개"),
    ],
    ids=["layer_already_open", "only_the_final_button_is_visible", "two_header_buttons", "no_header_button"],
)
def test_publish_layer_is_not_opened_unless_it_is_exactly_the_header_button(
    page: Page, rules: PublisherConfig, markup: str, message: str
) -> None:
    """창이 이미 열렸거나, 보이는 「발행」이 창 안의 최종 버튼뿐이거나, 1개가 아니면 아무것도 누르지 않는다 (D137).

    창이 열린 동안 다시 「발행」을 누르면 최종 발행이 될 수 있다 — 네이버가 머리줄 버튼을 숨기는 경우까지 막는다.

    Given: 창이 열려 있음 / 머리줄 버튼 없이 창 안 「발행」만 보임(태그 칸은 숨음) / 머리줄 「발행」 2개 / 0개
    When: safe_open_publish_layer 하면
    Then: PublishGuardError, 아무것도 눌리지 않음
    """
    _show(page, markup)

    with pytest.raises(PublishGuardError, match=message):
        safe_open_publish_layer(page, rules)

    assert _clicked(page) == []


@pytest.mark.parametrize(
    "open_script", ["", OPEN_AND_HIDE_HEADER_SCRIPT], ids=["nothing_opens", "header_hidden_after_open"]
)
def test_header_click_that_shows_no_layer_stops(page: Page, rules: PublisherConfig, open_script: str) -> None:
    """경계: 머리줄 「발행」을 눌렀는데 창이 예상한 모양(태그 칸 · 「발행」 2개)으로 열리지 않으면 멈춘다 —
    무엇이 열렸는지 모르는 채 이어 가지 않게. 머리줄 버튼이 숨으면 보이는 「발행」이 최종 버튼 하나가 된다.

    Given: 누르면 아무것도 열리지 않는 · 창은 열리지만 머리줄 버튼이 숨는 머리줄 「발행」
    When: safe_open_publish_layer 하면
    Then: 머리줄 버튼은 눌렸고, PublishGuardError(열리지 않음)
    """
    _show(page, _publish_header(open_script=open_script))

    with pytest.raises(PublishGuardError, match="열리지 않"):
        safe_open_publish_layer(page, rules, timeout_seconds=1)

    assert _clicked(page) == ["open"]


def test_final_publish_button_is_still_blocked_by_safe_click(page: Page, rules: PublisherConfig) -> None:
    """발행 창을 연 뒤에도 일반 safe_click 으로는 「발행」을 누르지 못한다 — 예외는 여는 함수 하나뿐 (D137).

    Given: 발행 창이 열려 「발행」이 2개 보임
    When: safe_click(「발행」) 하면
    Then: PublishGuardError, 아무것도 눌리지 않음
    """
    _show(page, _publish_header(layer_open=True))

    with pytest.raises(PublishGuardError):
        safe_click(page, "발행", rules)

    assert _clicked(page) == []


# ---------------------------------------------------------------- 말풍선 인용구 (D126 · P19)
def _bubble_button(data_id: str, group: str = "propertyToolbar", value: str = "quotation_bubble") -> str:
    return _button(data_id, "인용구 3", f'data-group="{group}" data-value="{value}"')


def test_bubble_switch_clicks_only_the_property_toolbar_bubble(page: Page, rules: PublisherConfig) -> None:
    """인용구 안에 커서가 있을 때 보이는 모양 도구막대의 「인용구 3」(말풍선)만 누른다 (P19).

    Given: data-group=propertyToolbar · data-value=quotation_bubble 인 「인용구 3」 하나
    When: safe_set_quote_bubble 하면
    Then: 그 버튼만 눌림
    """
    _show(page, _bubble_button("bubble"))

    safe_set_quote_bubble(page, rules)

    assert _clicked(page) == ["bubble"]


@pytest.mark.parametrize(
    ("markup", "message"),
    [
        (_bubble_button("doc", group="documentToolbar"), "모양 도구막대"),
        (_bubble_button("line", value="quotation_line"), "말풍선"),
        (_bubble_button("doc", group="documentToolbar") + _bubble_button("prop"), "2개"),
    ],
    ids=["document_toolbar", "other_style", "document_list_open"],
)
def test_bubble_switch_refuses_anything_else(page: Page, rules: PublisherConfig, markup: str, message: str) -> None:
    """문서 도구막대의 「인용구 3」(새 인용구 넣기) · 다른 모양 · 2개면 누르지 않는다 (P19).

    Given: 문서 도구막대 쪽 · 말풍선이 아닌 모양 · 문서 목록을 열어 둘 다 보임
    When: safe_set_quote_bubble 하면
    Then: PublishGuardError, 눌리지 않음
    """
    _show(page, markup)

    with pytest.raises(PublishGuardError, match=message):
        safe_set_quote_bubble(page, rules)

    assert _clicked(page) == []


def _quote_component(data_id: str, *, inner: str = "") -> str:
    paragraph = (
        inner
        or f'<p class="se-text-paragraph" data-id="{data_id}" onclick="window.clicked.push(this.dataset.id)">핵심</p>'
    )
    return f'<div class="se-component se-quotation"><div class="se-quote">{paragraph}</div></div>'


def test_select_quote_clicks_its_text(page: Page) -> None:
    """인용구 컴포넌트 하나의 글자를 눌러 커서를 둔다 — 모양 도구막대는 그래야 나타난다 (P19).

    Given: 인용구 컴포넌트 하나
    When: safe_select_quote 하면
    Then: 그 인용구 글자만 눌림
    """
    _show(page, _quote_component("quote"))

    safe_select_quote(page.locator(".se-component.se-quotation"))

    assert _clicked(page) == ["quote"]


def test_quote_text_inside_link_is_blocked(page: Page) -> None:
    """인용구 글자가 링크 · 버튼 안이면 누르지 않는다.

    Given: 글자가 링크 안인 인용구
    When: safe_select_quote 하면
    Then: PublishGuardError(버튼 · 링크 안), 눌리지 않음
    """
    linked = '<a href="#" data-id="link"><p class="se-text-paragraph">핵심</p></a>'
    _show(page, _quote_component("x", inner=linked))

    with pytest.raises(PublishGuardError, match="버튼 · 링크 안"):
        safe_select_quote(page.locator(".se-component.se-quotation"))

    assert _clicked(page) == []


# ---------------------------------------------------------------- 발행 창에 태그 넣기 (D137)
# 가짜 칸: Enter 로 태그가 붙고 Escape 로 창이 닫힌다 — data-drop 의 태그는 붙지 않는다
TAG_ENTER = (
    "if (event.key === 'Enter') { const v = this.value.trim();"
    " if (v && !this.dataset.drop.split(',').includes(v)) {"
    " const s = document.createElement('span'); s.textContent = '#' + v;"
    " document.getElementById('chips').appendChild(s); }"
    " this.value = ''; }"
)
ESCAPE_CLOSES = (
    "<script>document.addEventListener('keydown', e => { if (e.key === 'Escape')"
    " document.getElementById('layer').style.display = 'none'; });</script>"
)


def _tag_layer(*, category: str = "정책 · 지원금 · 세금", drop: str = "", closes: bool = True) -> str:
    tag = f'<input id="tag-input" role="combobox" data-drop="{drop}" onkeydown="{TAG_ENTER}"><div id="chips"></div>'
    layer = _publish_header(tag_input=tag).replace("정책 · 지원금 · 세금", category)
    return layer + (ESCAPE_CLOSES if closes else "")


def _editor(page: Page, rules: PublisherConfig) -> Editor:
    return Editor(page, rules, lambda: None)


def test_tags_are_typed_into_the_publish_layer_and_it_closes(page: Page, rules: PublisherConfig) -> None:
    """발행 창을 열어 카테고리를 확인하고 태그마다 글자 + Enter, Escape 로 닫는다 — 창 안은 누르지 않는다 (D137 · P19).

    Given: 닫힌 발행 창, 카테고리 「정책 · 지원금 · 세금」
    When: 그 카테고리 · 태그 둘로 fill_publish_layer 하면
    Then: 머리줄 「발행」만 눌림, 붙은 태그가 그대로, 창은 닫힘
    """
    _show(page, _tag_layer())

    result = _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금", "자녀장려금"])

    assert _clicked(page) == ["open"]
    assert result.tags == ("근로장려금", "자녀장려금")
    assert not page.locator("#tag-input").is_visible()


@pytest.mark.parametrize(
    ("layer", "message"),
    [
        (_tag_layer(category="재테크"), "카테고리"),
        (_tag_layer(drop="자녀장려금"), "태그"),
        (_tag_layer(closes=False), "닫히지"),
    ],
    ids=["other_category", "tag_not_attached", "layer_stays_open"],
)
def test_publish_layer_mismatch_stops(page: Page, rules: PublisherConfig, layer: str, message: str) -> None:
    """카테고리가 설정과 다르거나 · 붙은 태그가 넣은 태그와 다르거나 · 창이 닫히지 않으면 멈춘다 — 저장하지 않게.

    Given: 다른 카테고리 · 둘째 태그가 붙지 않는 칸 · Escape 로 안 닫히는 창
    When: fill_publish_layer 하면
    Then: EditorError, 최종 「발행」은 눌리지 않음
    """
    _show(page, layer)

    with pytest.raises(EditorError, match=message):
        _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금", "자녀장려금"])

    assert "confirm" not in _clicked(page)
