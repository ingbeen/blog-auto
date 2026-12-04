from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

from blog_auto.config import PublisherConfig, load_settings
from blog_auto.publisher.editor import Editor, EditorError, publish_layer_closed
from blog_auto.publisher.guard import (
    PublishGuardError,
    like_state,
    safe_buddy_next,
    safe_choose_mutual,
    safe_click,
    safe_click_text,
    safe_confirm_theme,
    safe_open_buddy_popup,
    safe_open_comment_box,
    safe_open_publish_layer,
    safe_open_theme_list,
    safe_press_like,
    safe_select_image,
    safe_select_quote,
    safe_select_sticker,
    safe_set_quote_bubble,
    safe_submit_buddy,
    safe_submit_comment,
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


def _tag_layer(
    *, category: str = "정책 · 지원금 · 세금", drop: str = "", closes: bool = True, theme: str | None = "비즈니스·경제"
) -> str:
    tag = (
        f'<input id="tag-input" role="combobox" data-drop="{drop}" onkeydown="{TAG_ENTER}"><div id="chips"></div>'
        '<input type="checkbox" id="publish-option-comment" checked>'
    )
    if theme is not None:
        tag = (
            '<a aria-label="주제 목록 버튼" aria-haspopup="true"'
            " onclick=\"window.clicked.push('theme'); if (window.openThemes) openThemes();\">"
            f"<span>{theme}</span> &gt;</a>{tag}"
        )
    layer = _publish_header(tag_input=tag).replace("정책 · 지원금 · 세금", category)
    return layer + (ESCAPE_CLOSES if closes else "")


def _editor(page: Page, rules: PublisherConfig) -> Editor:
    return Editor(page, rules, lambda: None)


def test_tags_are_typed_into_the_publish_layer_and_it_closes(page: Page, rules: PublisherConfig) -> None:
    _show(page, _tag_layer())

    result = _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금", "자녀장려금"], None)

    assert _clicked(page) == ["open"]
    assert result.tags == ("근로장려금", "자녀장려금")
    assert not page.locator("#tag-input").is_visible()


def test_publish_layer_theme_is_read_without_clicking_it(page: Page, rules: PublisherConfig) -> None:
    _show(page, _tag_layer(theme="국내여행"))

    result = _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금"], None)

    assert result.theme == "국내여행"
    assert _clicked(page) == ["open"]


def test_publish_layer_without_a_theme_box_still_takes_the_tags(page: Page, rules: PublisherConfig) -> None:
    _show(page, _tag_layer(theme=None))

    result = _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금"], None)

    assert (result.theme, result.tags) == (None, ("근로장려금",))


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
        _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금", "자녀장려금"], None)

    assert "confirm" not in _clicked(page)


THEME_SCRIPT = """<script>
function openThemes() {
  document.querySelector('#layer .content').style.display = 'none';
  document.getElementById('themes').style.display = 'block';
}
function applyTheme() {
  const themes = document.getElementById('themes');
  const picked = themes.querySelector('input[type=radio]:checked');
  document.querySelector('[aria-label="주제 목록 버튼"] span').textContent = picked.labels[0].textContent;
  themes.style.display = 'none';
  document.querySelector('#layer .content').style.display = 'block';
  if (themes.dataset.breaks) document.getElementById('publish-option-comment').checked = false;
}
</script>"""


def _theme_choice(label: str, number: int, *, checked: bool) -> str:
    return (
        f'<span><input type="radio" id="{label}_{number}" name="publishPublic"{" checked" if checked else ""}>'
        f'<label for="{label}_{number}" role="button" onclick="window.clicked.push(this.textContent)">{label}</label>'
        "</span>"
    )


def _theme_layer(
    *, current: str = "국내여행", always: bool = False, breaks: bool = False, stray_confirm: bool = False
) -> str:
    choices = "".join(
        _theme_choice(label, number, checked=label == current)
        for number, label in enumerate(["영화", "드라마", "국내여행"], start=6)
    )
    popup = (
        f'<div id="themes" style="display:none"{" data-breaks=1" if breaks else ""}>'
        f"<strong>주제 설정</strong>{choices}"
        f'<span><input type="checkbox" id="autoByCategoryYn"{" checked" if always else ""}>'
        '<label for="autoByCategoryYn">이 카테고리의 글은 항상 이 주제로 분류</label></span>'
        f"{_button('theme-cancel', '취소')}"
        '<button data-id="theme-ok" onclick="window.clicked.push(this.dataset.id); applyTheme()"><span>확인</span>'
        "</button></div>"
    )
    stray = _button("other-ok", "확인") if stray_confirm else ""
    return _tag_layer(theme=current) + popup + stray + THEME_SCRIPT


def test_a_different_theme_is_picked_and_confirmed_before_the_tags(page: Page, rules: PublisherConfig) -> None:
    _show(page, _theme_layer(current="국내여행"))

    result = _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금"], "영화")

    assert _clicked(page) == ["open", "theme", "영화", "theme-ok"]
    assert (result.theme, result.tags) == ("영화", ("근로장려금",))


@pytest.mark.parametrize("theme", ["국내여행", None], ids=["already_set", "no_theme"])
def test_the_theme_list_stays_closed_when_there_is_nothing_to_change(
    page: Page, rules: PublisherConfig, theme: str | None
) -> None:
    _show(page, _theme_layer(current="국내여행"))

    result = _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금"], theme)

    assert _clicked(page) == ["open"]
    assert result.theme == "국내여행"


@pytest.mark.parametrize(
    ("layer", "theme", "message"),
    [
        (_theme_layer(always=True), "영화", "항상 이 주제로 분류"),
        (_theme_layer(stray_confirm=True), "영화", "2개"),
        (_theme_layer(), "스포츠", "0개"),
    ],
    ids=["always_this_theme_on", "another_confirm_button", "theme_not_offered"],
)
def test_the_theme_is_not_confirmed_unless_only_that_theme_changes(
    page: Page, rules: PublisherConfig, layer: str, theme: str, message: str
) -> None:
    _show(page, layer)

    with pytest.raises(PublishGuardError, match=message):
        _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금"], theme)

    assert "theme-ok" not in _clicked(page)
    assert page.locator("#chips").inner_text() == ""


def test_a_publish_setting_changed_by_the_theme_stops_before_the_tags(page: Page, rules: PublisherConfig) -> None:
    _show(page, _theme_layer(breaks=True))

    with pytest.raises(EditorError, match="다른 설정 바뀜"):
        _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금"], "영화")

    assert page.locator("#chips").inner_text() == ""


def test_the_theme_is_picked_inside_the_theme_list_even_with_a_same_named_button_outside(
    page: Page, rules: PublisherConfig
) -> None:
    _show(page, _theme_layer(current="국내여행"), _button("stray-movie", "영화"))

    result = _editor(page, rules).fill_publish_layer("정책 · 지원금 · 세금", ["근로장려금"], "영화")

    assert _clicked(page) == ["open", "theme", "영화", "theme-ok"]
    assert result.theme == "영화"


def test_confirm_is_refused_while_another_theme_is_picked(page: Page, rules: PublisherConfig) -> None:
    _show(page, _theme_layer(current="국내여행"))
    safe_open_publish_layer(page, rules)
    safe_open_theme_list(page, rules)

    with pytest.raises(PublishGuardError, match="「국내여행」"):
        safe_confirm_theme(page, "영화", rules)

    assert "theme-ok" not in _clicked(page)


def test_the_theme_list_counts_as_an_open_publish_layer(page: Page, rules: PublisherConfig) -> None:
    _show(page, _theme_layer())
    safe_open_publish_layer(page, rules)

    safe_open_theme_list(page, rules)

    assert not publish_layer_closed(page)


def test_a_theme_box_outside_the_publish_layer_is_not_opened(page: Page, rules: PublisherConfig) -> None:
    outside = '<a aria-label="주제 목록 버튼" onclick="window.clicked.push(\'theme\')"><span>영화</span> &gt;</a>'
    _show(page, _publish_header(layer_open=True), outside)

    with pytest.raises(PublishGuardError, match="발행 창 밖"):
        safe_open_theme_list(page, rules)

    assert _clicked(page) == []


def _comment_box(*buttons: str, box_id: str = "naverComment_201_100000000010") -> str:
    return f'<div id="{box_id}"><div contenteditable="true">댓글</div>{"".join(buttons)}</div>'


def _submit(data_id: str, label: str = "등록", attrs: str = "") -> str:
    return (
        f'<button type="button" class="u_cbox_btn_upload" data-action="write#request" data-id="{data_id}" {attrs}'
        f' onclick="window.clicked.push(this.dataset.id)"><span class="u_cbox_txt_upload">{label}</span></button>'
    )


def _like_area(*mine: str, area_id: str = "area_sympathy100000000010") -> str:
    others = (
        '<span class="u_likeit_button _face off" role="button" aria-pressed="false" data-id="others"'
        ' onclick="window.clicked.push(this.dataset.id)">공감 52</span>'
    )
    return f'<div id="{area_id}" class="area_sympathy"><div class="my_reaction">{"".join(mine)}</div>{others}</div>'


def _my_like(state: str = "off", pressed: str = "false") -> str:
    return (
        f'<a href="#" class="u_likeit_button _face {state}" role="button" aria-pressed="{pressed}" data-id="mine"'
        ' style="display:inline-block;width:20px;height:20px"'
        ' onclick="window.clicked.push(this.dataset.id); return false;"></a>'
    )


def test_comment_submit_is_clicked_when_the_box_has_exactly_one_visible_submit(page: Page) -> None:
    _show(page, _comment_box(_submit("hidden", attrs='style="display:none"'), _submit("visible")))

    safe_submit_comment(page.locator("#naverComment_201_100000000010"))

    assert _clicked(page) == ["visible"]


@pytest.mark.parametrize(
    ("box", "message"),
    [
        (_comment_box(_submit("a"), _submit("b")), "2개"),
        (_comment_box(_submit("edit", label="수정")), "글자"),
        (_comment_box(), "0개"),
    ],
    ids=["two_submits", "not_the_submit_label", "no_submit"],
)
def test_comment_submit_is_refused_unless_it_is_the_one_submit_labelled_register(
    page: Page, box: str, message: str
) -> None:
    _show(page, box)

    with pytest.raises(PublishGuardError, match=message):
        safe_submit_comment(page.locator("#naverComment_201_100000000010"))

    assert _clicked(page) == []


def test_comment_submit_outside_a_comment_box_is_refused(page: Page) -> None:
    _show(page, _comment_box(_submit("target"), box_id="se-publish-layer"))

    with pytest.raises(PublishGuardError, match="댓글 상자"):
        safe_submit_comment(page.locator("#se-publish-layer"))

    assert _clicked(page) == []


def test_register_is_still_blocked_for_the_ordinary_click_guard(page: Page, rules: PublisherConfig) -> None:
    _show(page, _comment_box(_submit("target")))

    with pytest.raises(PublishGuardError, match="금지 패턴"):
        safe_click(page, "등록", rules)

    assert _clicked(page) == []


def test_my_like_is_pressed_and_the_others_display_is_left_alone(page: Page) -> None:
    _show(page, _like_area(_my_like()))

    safe_press_like(page.locator("#area_sympathy100000000010"))

    assert _clicked(page) == ["mine"]


@pytest.mark.parametrize(
    ("area", "message"),
    [
        (_like_area(_my_like("on", "true")), "이미 눌린"),
        (_like_area(_my_like(), _my_like()), "2개"),
        (_like_area(), "0개"),
        (_like_area(_my_like(), area_id="sympathy-list"), "공감 영역"),
    ],
    ids=["already_on", "two_buttons", "no_button", "not_a_like_area"],
)
def test_like_is_refused_unless_it_is_my_one_unpressed_button(page: Page, area: str, message: str) -> None:
    _show(page, area)
    area_id = "sympathy-list" if "sympathy-list" in area else "area_sympathy100000000010"

    with pytest.raises(PublishGuardError, match=message):
        safe_press_like(page.locator(f"#{area_id}"))

    assert _clicked(page) == []


@pytest.mark.parametrize(
    ("state", "pressed", "expected"),
    [("off", "false", "off"), ("on", "true", "on"), ("on", "false", "unknown"), ("", "false", "unknown")],
)
def test_like_state_needs_the_class_and_aria_pressed_to_agree(
    page: Page, state: str, pressed: str, expected: str
) -> None:
    _show(page, _like_area(_my_like(state, pressed)))

    assert like_state(page.locator("#area_sympathy100000000010 .my_reaction a.u_likeit_button")) == expected


def _comment_button(data_id: str, label: str) -> str:
    return (
        f'<a href="#" role="button" id="Comi100000000010" class="btn_comment" data-id="{data_id}"'
        f' onclick="window.clicked.push(this.dataset.id); return false;">{label}</a>'
    )


@pytest.mark.parametrize("label", ["댓글 쓰기 이 글에 댓글 단 블로거 열고 닫기", "댓글 45 새 댓글"])
def test_comment_box_button_starting_with_comment_is_clicked(page: Page, rules: PublisherConfig, label: str) -> None:
    _show(page, _comment_button("open", label))

    safe_open_comment_box(page.locator("#Comi100000000010"), rules)

    assert _clicked(page) == ["open"]


@pytest.mark.parametrize(
    ("label", "message"),
    [("댓글 삭제", "금지 패턴"), ("공감 52", "「댓글」"), ("", "읽지 못했습니다")],
    ids=["forbidden_word", "not_a_comment_button", "no_text"],
)
def test_comment_box_button_is_refused_unless_it_reads_as_the_comment_button(
    page: Page, rules: PublisherConfig, label: str, message: str
) -> None:
    _show(page, _comment_button("open", label))

    with pytest.raises(PublishGuardError, match=message):
        safe_open_comment_box(page.locator("#Comi100000000010"), rules)

    assert _clicked(page) == []


def _buddy_add_window(mutual_attrs: str = "", label_attrs: str = "", mutual_class: str = "") -> str:
    return (
        '<form name="buddyFrm" method="POST" action="BuddyAdd.naver" onsubmit="return false">'
        '<span class="wrap_radio checked"><input type="radio" class="radio_button_buddy" id="buddy_add"'
        ' name="relation" value="0" checked><label for="buddy_add">이웃</label></span>'
        f'<span class="wrap_radio"><input type="radio" class="radio_button_buddy{mutual_class}" id="each_buddy_add"'
        f' name="relation" value="1" {mutual_attrs}><label for="each_buddy_add" {label_attrs}>서로이웃</label></span>'
        '<a href="#" class="button_cancel" onclick="window.clicked.push(\'cancel\'); return false;">취소</a>'
        '<a href="#" class="button_next _buddyAddNext" onclick="window.clicked.push(\'next\'); return false;">다음</a>'
        "</form>"
    )


MUTUAL_SETTINGS_WINDOW = (
    '<form name="buddyOrDelFrm" method="post" action="BuddyAdd.naver" onsubmit="return false">'
    '<input type="radio" class="radio_button_buddy" id="buddy_change" name="relation" value="0" checked>'
    '<label for="buddy_change">서로이웃을 이웃으로 변경합니다.</label>'
    '<input type="radio" class="radio_button_buddy" id="buddy_delete" name="relation" value="-1">'
    '<label for="buddy_delete">서로이웃과 이웃을 모두 취소합니다.</label>'
    '<a href="#" class="button_next _buddyAddNext" onclick="window.clicked.push(\'next\'); return false;">다음</a>'
    "</form>"
)


def _buddy_apply_window(text: str, *, relation: str = "1", submits: int = 1) -> str:
    submit = (
        '<a href="#" class="button_next _addBothBuddy" onclick="window.clicked.push(\'submit\'); return false;">'
        "다음</a>"
    )
    return (
        '<form name="buddyApplyFrm" method="post" action="BuddyAdd.naver" onsubmit="return false">'
        f'<input type="hidden" name="relation" id="relation" value="{relation}">'
        f'<textarea name="message" id="message" class="text_box _bothBuddyAddMessage">{text}</textarea>'
        '<a href="#" class="button_cancel" onclick="window.clicked.push(\'cancel\'); return false;">취소</a>'
        f"{submit * submits}</form>"
    )


def _picked(page: Page) -> list[str]:
    return page.evaluate(
        "() => Array.from(document.querySelectorAll('input[name=relation]:checked')).map(r => r.value)"
    )


def test_mutual_choice_is_picked_through_its_label(page: Page) -> None:
    _show(page, _buddy_add_window())

    safe_choose_mutual(page)

    assert (_picked(page), _clicked(page)) == (["1"], [])


@pytest.mark.parametrize(("attrs", "extra_class"), [("disabled", ""), ("", " disabled")], ids=["attribute", "class"])
def test_mutual_choice_of_a_blogger_who_takes_no_requests_is_never_picked(
    page: Page, attrs: str, extra_class: str
) -> None:
    _show(page, _buddy_add_window(mutual_attrs=attrs, mutual_class=extra_class))

    with pytest.raises(PublishGuardError, match="받지 않는"):
        safe_choose_mutual(page)

    assert _picked(page) == ["0"]


def test_label_that_does_not_pick_mutual_stops_before_the_next_button(page: Page) -> None:
    _show(page, _buddy_add_window(label_attrs='onclick="event.preventDefault()"'))

    with pytest.raises(PublishGuardError, match="골라진 값이"):
        safe_choose_mutual(page)

    assert _clicked(page) == []


def test_first_next_is_refused_while_the_one_way_neighbor_choice_is_picked(page: Page) -> None:
    _show(page, _buddy_add_window())

    with pytest.raises(PublishGuardError, match="한쪽 이웃"):
        safe_buddy_next(page)

    assert _clicked(page) == []


def test_first_next_is_clicked_once_mutual_is_picked(page: Page) -> None:
    _show(page, _buddy_add_window())

    safe_choose_mutual(page)
    safe_buddy_next(page)

    assert _clicked(page) == ["next"]


def test_mutual_settings_window_of_an_existing_mutual_neighbor_is_never_touched(page: Page) -> None:
    _show(page, MUTUAL_SETTINGS_WINDOW)

    for step in (safe_choose_mutual, safe_buddy_next):
        with pytest.raises(PublishGuardError, match="buddyFrm"):
            step(page)

    assert (_picked(page), _clicked(page)) == (["0"], [])


def test_last_next_is_clicked_when_the_message_box_holds_the_message(page: Page) -> None:
    _show(page, _buddy_apply_window("창가 룸 글 잘 봤어요\n  서로이웃 해요"))

    safe_submit_buddy(page, "창가 룸 글 잘 봤어요 서로이웃 해요")

    assert _clicked(page) == ["submit"]


@pytest.mark.parametrize(
    ("window", "message"),
    [
        (_buddy_apply_window("다른 글자"), "메시지와 달라"),
        (_buddy_apply_window("창가 룸 글 잘 봤어요", relation="0"), "relation"),
        (_buddy_apply_window("창가 룸 글 잘 봤어요", submits=2), "2개"),
        (_buddy_add_window(), "buddyApplyFrm"),
    ],
    ids=["other_text", "not_mutual", "two_buttons", "first_window"],
)
def test_last_next_is_refused_unless_the_request_form_holds_exactly_this_message(
    page: Page, window: str, message: str
) -> None:
    _show(page, window)

    with pytest.raises(PublishGuardError, match=message):
        safe_submit_buddy(page, "창가 룸 글 잘 봤어요")

    assert _clicked(page) == []


@pytest.mark.parametrize(
    ("buttons", "message"),
    [
        ('<a href="#" class="_addBuddyPop" onclick="window.clicked.push(\'add\')">서로이웃</a>', "서로이웃"),
        ('<a href="#" class="_addBuddyPop">이웃추가</a><a href="#" class="_addBuddyPop">이웃추가</a>', "2개"),
    ],
    ids=["already_mutual", "two_buttons"],
)
def test_request_window_opens_only_from_one_button_reading_add_neighbor(page: Page, buttons: str, message: str) -> None:
    _show(page, buttons)

    with pytest.raises(PublishGuardError, match=message):
        safe_open_buddy_popup(page.locator("a._addBuddyPop").filter(visible=True))

    assert _clicked(page) == []


def test_add_neighbor_button_opens_the_request_window(page: Page) -> None:
    _show(page, '<a href="#" class="_addBuddyPop" onclick="window.clicked.push(\'add\'); return false;"> 이웃추가</a>')

    safe_open_buddy_popup(page.locator("a._addBuddyPop").filter(visible=True))

    assert _clicked(page) == ["add"]
