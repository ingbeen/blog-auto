from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

from blog_auto.commenter.page import COMMENT_INPUT, post_text, require_write_box_ready

BOX_ID = "naverComment_201_224491003158"
SUBMIT_TAG = '<button class="u_cbox_btn_upload" data-action="write#request"'
LATE_SUBMIT_SCRIPT = """<script>
setTimeout(() => {
  const button = document.createElement('button');
  button.className = 'u_cbox_btn_upload';
  button.dataset.action = 'write#request';
  button.textContent = '등록';
  document.querySelector('body > div').appendChild(button);
}, 300);
</script>"""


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


def _write_box(
    *,
    submits: str = f"{SUBMIT_TAG}><span>등록</span></button>",
    secret: str = '<input type="checkbox" class="u_cbox_secret_check">',
    counter: str = '<span class="u_cbox_count_num">0</span>',
    field_attrs: str = f'id="{BOX_ID}__write_textarea"',
    box_id: str = BOX_ID,
) -> str:
    field = f'<div class="u_cbox_text" contenteditable="true" {field_attrs}></div>'
    return f'<div id="{box_id}">{field}{counter}{secret}{submits}</div>'


def _check(page: Page, html: str, *, wait_ms: int = 100) -> None:
    page.set_content(html)
    box = page.locator("body > div")
    require_write_box_ready(box, box.locator(COMMENT_INPUT), wait_ms=wait_ms)


def test_write_box_ready_to_post_passes(page: Page) -> None:
    _check(page, _write_box())


def test_register_button_drawn_a_little_after_the_box_opens_is_waited_for(page: Page) -> None:
    _check(page, _write_box(submits="") + LATE_SUBMIT_SCRIPT, wait_ms=5000)


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (_write_box(submits=""), "「등록」"),
        (_write_box(submits=f'{SUBMIT_TAG} style="display:none">등록</button>'), "「등록」"),
        (_write_box(submits=f"{SUBMIT_TAG}>등록</button>{SUBMIT_TAG}>등록</button>"), "2개"),
        (_write_box(submits=f"{SUBMIT_TAG}>수정</button>"), "수정"),
        (_write_box(secret=""), "비밀댓글"),
        (_write_box(secret='<input type="checkbox" class="u_cbox_secret_check" checked>'), "비밀댓글"),
        (_write_box(counter=""), "글자 수"),
        (_write_box(field_attrs=f'id="{BOX_ID}__write_textarea" onfocus="this.blur()"'), "포커스"),
        (_write_box(field_attrs=""), "입력칸에 id"),
        (_write_box(box_id="naverComment_x_224491003158"), "상자 id"),
    ],
    ids=[
        "no_submit",
        "hidden_submit_only",
        "two_submits",
        "submit_not_labelled_register",
        "no_secret_check",
        "secret_check_on",
        "no_counter",
        "field_refuses_focus",
        "field_without_id",
        "box_id_not_a_comment_box",
    ],
)
def test_write_box_that_cannot_take_a_comment_stops_before_the_ai_with_the_reason(
    page: Page, html: str, expected: str
) -> None:
    with pytest.raises(RuntimeError, match="AI 를 부르지 않았습니다") as raised:
        _check(page, html)

    assert expected in str(raised.value)


def _line(text: str) -> dict[str, object]:
    return {"text": text, "classes": "se-text-paragraph se-text-paragraph-align-left", "visualLines": 1}


def test_post_text_joins_paragraph_and_table_lines_and_drops_empty_ones() -> None:
    data = {
        "containerCount": 1,
        "title": "  [대구 삼덕동 맛집]\n우기집 ",
        "components": [
            {"classes": "se-component se-text", "lines": [_line("오늘은 우기집 후기"), _line("​")]},
            {"classes": "se-component se-image", "lines": [{"text": "", "inlineImage": True}]},
            {"classes": "se-component se-table", "lines": [], "cells": ["메뉴", "가격"]},
        ],
    }

    title, body, readable = post_text(data)

    assert (title, body, readable) == ("[대구 삼덕동 맛집] 우기집", "오늘은 우기집 후기\n메뉴\n가격", True)


def test_post_without_exactly_one_editor_body_is_unreadable() -> None:
    assert post_text({"containerCount": 0, "title": None, "components": []}) == ("", "", False)
