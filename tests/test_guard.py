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
    return load_settings(write_config({}), tmp_path / ".env").publisher


def _paragraph(data_id: str, text: str) -> str:
    return f'<p data-id="{data_id}" onclick="window.clicked.push(this.dataset.id)">{text}</p>'


def _show(page: Page, *elements: str) -> None:
    page.set_content(CLICK_SCRIPT + "".join(elements))


def _clicked(page: Page) -> list[str]:
    return page.evaluate("window.clicked")


@pytest.mark.parametrize("label", ["발행", "예약 발행", "공개 설정"])
def test_publish_buttons_are_blocked(page: Page, rules: PublisherConfig, label: str) -> None:
    _show(page, _button("target", label))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click(page, label, rules)

    assert _clicked(page) == []


def test_delete_button_is_blocked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("delete", "삭제"))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click(page, "삭제", rules)

    assert _clicked(page) == []


def test_temp_save_is_clicked_once(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("save", "임시저장"), _button("publish", "발행"))

    safe_click(page, "임시저장", rules)

    assert _clicked(page) == ["save"]


def test_ordinary_button_is_clicked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("quote", "인용구"))

    safe_click(page, "인용구", rules)

    assert _clicked(page) == ["quote"]


def test_duplicate_labels_are_blocked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("first", "임시저장"), _button("second", "임시저장"))

    with pytest.raises(PublishGuardError, match="2개"):
        safe_click(page, "임시저장", rules)

    assert _clicked(page) == []


def test_missing_label_is_blocked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("publish", "발행"))

    with pytest.raises(PublishGuardError, match="0개"):
        safe_click(page, "임시저장", rules)

    assert _clicked(page) == []


def test_hidden_duplicate_is_not_counted(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("hidden", "임시저장", 'style="display:none"'), _button("visible", "임시저장"))

    safe_click(page, "임시저장", rules)

    assert _clicked(page) == ["visible"]


def test_unreadable_button_is_blocked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("icon", '<img alt="임시저장">'))

    with pytest.raises(PublishGuardError, match="읽지 못했습니다"):
        safe_click(page, "임시저장", rules)

    assert _clicked(page) == []


def test_forbidden_title_overrides_allowed_text(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("mixed", "임시저장", 'title="발행"'))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click(page, "임시저장", rules)

    assert _clicked(page) == []


def test_allowed_text_must_match_exactly(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("prefixed", "발행 전 임시저장"))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click(page, "발행 전 임시저장", rules)

    assert _clicked(page) == []


def test_allowed_text_passes_forbidden_pattern(page: Page, rules: PublisherConfig) -> None:
    widened = rules.model_copy(update={"forbidden_click_pattern": "저장"})
    _show(page, _button("save", "임시저장"))

    safe_click(page, "임시저장", widened)

    assert _clicked(page) == ["save"]


def test_text_area_is_clicked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _paragraph("title", "제목"), _button("publish", "발행"))

    safe_click_text(page, "제목", rules)

    assert _clicked(page) == ["title"]


def test_text_inside_button_is_blocked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _button("save", "<span>저장</span>"))

    with pytest.raises(PublishGuardError, match="버튼 · 링크 안"):
        safe_click_text(page, "저장", rules)

    assert _clicked(page) == []


def test_forbidden_text_area_is_blocked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _paragraph("text", "발행"))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click_text(page, "발행", rules)

    assert _clicked(page) == []


def _image_component(
    data_id: str, label: str = "AI 활용 설정", *, toggle_attrs: str = "", inside_mark: str = "", picture: str = ""
) -> str:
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
    _show(page, component)

    with pytest.raises(PublishGuardError, match=word):
        safe_toggle_ai_mark(page.locator(IMAGES), rules)

    assert _clicked(page) == []


def test_ai_mark_needs_exactly_one_image(page: Page, rules: PublisherConfig) -> None:
    bare = (
        '<div class="se-component se-image"><img class="se-image-resource" src="data:," width="200" height="100"></div>'
    )
    _show(page, _image_component("first"), bare)

    with pytest.raises(PublishGuardError, match="2개"):
        safe_toggle_ai_mark(page.locator(IMAGES), rules)

    assert _clicked(page) == []


def test_select_image_clicks_only_the_picture(page: Page) -> None:
    _show(page, _image_component("first"), _image_component("second"))

    safe_select_image(page.locator(IMAGES).nth(0))

    assert _clicked(page) == ["first-img"]


def test_picture_inside_link_is_blocked(page: Page) -> None:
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
    _show(page, _sticker_component("first"), _sticker_component("second"))

    safe_select_sticker(page.locator(".se-component.se-sticker").nth(1))

    assert _clicked(page) == ["second-img"]


def test_sticker_picture_inside_link_is_blocked(page: Page) -> None:
    linked = '<a href="#" data-id="x-link"><img class="se-sticker-image" src="data:," width="100" height="100"></a>'
    _show(page, _sticker_component("x", picture=linked))

    with pytest.raises(PublishGuardError, match="버튼 · 링크 안"):
        safe_select_sticker(page.locator(".se-component.se-sticker"))

    assert _clicked(page) == []


def test_duplicate_text_is_blocked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _paragraph("first", "제목"), _paragraph("second", "제목"))

    with pytest.raises(PublishGuardError, match="2개"):
        safe_click_text(page, "제목", rules)

    assert _clicked(page) == []


OPEN_SCRIPT = "document.getElementById('layer').style.display = 'block'"
HIDDEN_TAG_INPUT = '<input id="tag-input" style="display:none">'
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
    _show(page, markup)

    with pytest.raises(PublishGuardError, match=message):
        safe_open_publish_layer(page, rules)

    assert _clicked(page) == []


@pytest.mark.parametrize(
    "open_script", ["", OPEN_AND_HIDE_HEADER_SCRIPT], ids=["nothing_opens", "header_hidden_after_open"]
)
def test_header_click_that_shows_no_layer_stops(page: Page, rules: PublisherConfig, open_script: str) -> None:
    _show(page, _publish_header(open_script=open_script))

    with pytest.raises(PublishGuardError, match="열리지 않"):
        safe_open_publish_layer(page, rules, timeout_seconds=1)

    assert _clicked(page) == ["open"]


def test_final_publish_button_is_still_blocked_by_safe_click(page: Page, rules: PublisherConfig) -> None:
    _show(page, _publish_header(layer_open=True))

    with pytest.raises(PublishGuardError):
        safe_click(page, "발행", rules)

    assert _clicked(page) == []


def _bubble_button(data_id: str, group: str = "propertyToolbar", value: str = "quotation_bubble") -> str:
    return _button(data_id, "인용구 3", f'data-group="{group}" data-value="{value}"')


def test_bubble_switch_clicks_only_the_property_toolbar_bubble(page: Page, rules: PublisherConfig) -> None:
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
    _show(page, _quote_component("quote"))

    safe_select_quote(page.locator(".se-component.se-quotation"))

    assert _clicked(page) == ["quote"]


def test_quote_text_inside_link_is_blocked(page: Page) -> None:
    linked = '<a href="#" data-id="link"><p class="se-text-paragraph">핵심</p></a>'
    _show(page, _quote_component("x", inner=linked))

    with pytest.raises(PublishGuardError, match="버튼 · 링크 안"):
        safe_select_quote(page.locator(".se-component.se-quotation"))

    assert _clicked(page) == []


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
    _show(page, layer)

    with pytest.raises(EditorError, match=message):
        _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금", "자녀장려금"])

    assert "confirm" not in _clicked(page)
