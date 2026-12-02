import random
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Route, sync_playwright

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.commenter.flow import Commenter, CommentStop
from blog_auto.commenter.page import (
    COMMENT_INPUT,
    AdminRow,
    ChromeCommentDriver,
    admin_row,
    comment_count,
    commenters_from_rows,
    post_text,
    read_comment_count,
    require_write_box_ready,
)
from blog_auto.config import load_settings

WriteConfig = Callable[[dict[str, str]], Path]
SINCE = datetime(2026, 11, 25, 11, 30, tzinfo=KST)
OWNER = "me_blog"
ADMIN_PATTERN = "https://admin.blog.naver.com/**"
BOX_ID = "naverComment_201_100000000010"
RSS_PATTERN = "https://rss.blog.naver.com/**"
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
        (_write_box(box_id="naverComment_x_100000000010"), "상자 id"),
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


@pytest.mark.parametrize(
    ("label", "count"),
    [
        ("댓글 45 새 댓글 이 글에 댓글 단 블로거 열고 닫기", 45),
        ("댓글 쓰기 이 글에 댓글 단 블로거 열고 닫기", 0),
        ("댓글\n  100", 100),
        ("댓글 99+", None),
        ("댓글 1,234", None),
        ("댓글 많음", None),
        ("공감 45", None),
        ("", None),
    ],
    ids=[
        "with_comments",
        "no_comments_yet",
        "line_break_inside",
        "capped_number",
        "thousands_separator",
        "no_number",
        "other_button",
        "empty",
    ],
)
def test_comment_count_is_the_number_on_the_comment_button_and_none_for_an_unknown_shape(
    label: str, count: int | None
) -> None:
    assert comment_count(label) == count


@pytest.mark.parametrize(
    ("html", "count"),
    [
        ('<a id="Comi7" role="button">댓글 <em>45</em> <span>새 댓글</span></a>', 45),
        ('<a id="Comi8" role="button">댓글 45</a>', None),
        ('<a id="Comi7">댓글 3</a><a id="Comi7">댓글 3</a>', None),
    ],
    ids=["this_posts_button", "only_another_posts_button", "two_buttons"],
)
def test_comment_count_is_read_only_from_the_single_comment_button_of_that_post(
    page: Page, html: str, count: int | None
) -> None:
    page.set_content(html)

    assert read_comment_count(page.main_frame, "7") == count


def _rss(*links: str) -> str:
    items = "".join(f"<item><title>글</title><link>{link}</link></item>" for link in links)
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>t</title>{items}</channel></rss>'


@pytest.fixture
def context(browser: Browser) -> Iterator[BrowserContext]:
    opened = browser.new_context()
    yield opened
    opened.close()


@pytest.fixture
def rss_driver(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path
) -> Callable[[int, str], ChromeCommentDriver]:
    def make(status: int, body: str) -> ChromeCommentDriver:
        def answer(route: Route) -> None:
            route.fulfill(status=status, body=body, content_type="application/xml")

        context.route(RSS_PATTERN, answer)
        return ChromeCommentDriver(context, load_settings(write_config({}), tmp_path / ".env"), random.Random(7))

    return make


def test_latest_post_is_the_first_post_of_the_blog_in_its_rss(
    rss_driver: Callable[[int, str], ChromeCommentDriver],
) -> None:
    body = _rss("https://blog.naver.com/a_blog/100000000010?fromRss=true", "https://blog.naver.com/a_blog/100000000007")
    driver = rss_driver(200, body)

    assert driver.latest_log_no("a_blog") == "100000000010"


@pytest.mark.parametrize(
    "body",
    [_rss(), _rss("https://blog.naver.com/other_blog/100000000010"), _rss("https://blog.naver.com/a_blog?no=1")],
    ids=["no_items", "only_other_blogs_posts", "link_shape_changed"],
)
def test_rss_received_without_any_post_of_the_blog_fails_instead_of_meaning_no_latest_post(
    rss_driver: Callable[[int, str], ChromeCommentDriver], body: str
) -> None:
    driver = rss_driver(200, body)

    with pytest.raises(RuntimeError, match="하나도"):
        driver.latest_log_no("a_blog")


def test_rss_not_found_means_the_blog_has_no_latest_post(
    rss_driver: Callable[[int, str], ChromeCommentDriver],
) -> None:
    driver = rss_driver(404, "<html><body>Not Found</body></html>")

    assert driver.latest_log_no("a_blog") is None


def _row(writer: str, at: datetime, *, kind: str = "201") -> AdminRow:
    return AdminRow(kind=kind, writer=writer, at=at)


def _at(day: int, hour: int = 12, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=KST)


def test_commenters_are_other_people_on_posts_newest_first_once_each() -> None:
    rows = [
        _row("a_blog", _at(30, 14)),
        _row(OWNER, _at(30, 13)),
        _row("b_blog", _at(29), kind="202"),
        _row("c_blog", _at(28)),
        _row("a_blog", _at(27)),
    ]

    commenters = commenters_from_rows(rows, owner=OWNER, since=SINCE)

    assert commenters == [Commenter("a_blog", _at(30, 14)), Commenter("c_blog", _at(28))]


def test_comment_exactly_at_the_start_of_the_period_counts_and_an_older_one_ends_the_list() -> None:
    rows = [_row("a_blog", SINCE), _row("b_blog", SINCE - timedelta(minutes=1)), _row("c_blog", _at(1))]

    commenters = commenters_from_rows(rows, owner=OWNER, since=SINCE)

    assert [commenter.blog_id for commenter in commenters] == ["a_blog"]


def test_no_comment_rows_means_no_commenters() -> None:
    assert commenters_from_rows([], owner=OWNER, since=SINCE) == []


def test_rows_not_newest_first_are_refused_as_a_changed_screen() -> None:
    rows = [_row("a_blog", _at(28)), _row("b_blog", _at(30)), _row("c_blog", _at(1))]

    with pytest.raises(RuntimeError, match="최신순"):
        commenters_from_rows(rows, owner=OWNER, since=SINCE)


def test_writer_that_cannot_be_a_blog_id_within_the_period_is_refused() -> None:
    with pytest.raises(RuntimeError, match="작성자"):
        commenters_from_rows([_row("", _at(30))], owner=OWNER, since=SINCE)


def test_admin_row_reads_kind_writer_and_minute_from_the_checkbox_and_the_last_line() -> None:
    raw = {"key": "73_201_100000000010|a_blog|912", "time": "\n  2026.12.01. 14:50\n"}

    assert admin_row(raw) == AdminRow(kind="201", writer="a_blog", at=datetime(2026, 12, 1, 14, 50, tzinfo=KST))


@pytest.mark.parametrize(
    "raw",
    [
        {"key": None, "time": "2026.12.01. 14:50"},
        {"key": "a_blog|912", "time": "2026.12.01. 14:50"},
        {"key": "73_201_100000000010|a_blog|912", "time": None},
        {"key": "73_201_100000000010|a_blog|912", "time": "어제"},
    ],
    ids=["no_checkbox", "key_shape_changed", "no_time_line", "time_shape_changed"],
)
def test_admin_row_that_cannot_be_read_is_refused_as_a_changed_screen(raw: dict[str, str | None]) -> None:
    with pytest.raises(RuntimeError, match="화면이 바뀌었을 수"):
        admin_row(raw)


def _admin_html(rows: list[tuple[str, str, str]], *, next_page: int | None = None) -> str:
    cells = "".join(
        f'<tr><td><input type="checkbox" name="commentKey" value="73_{kind}_100000000010|{writer}|9"></td>'
        f'<td><p class="desc1"><span>본문 2026.01.01. 00:00 같은 글자</span></p>'
        f'<p class="desc1"><span>{when.split()[0]}</span> <span>{when.split()[1]}</span></p></td></tr>'
        for writer, kind, when in rows
    )
    pager = (
        ""
        if next_page is None
        else f'<div class="paginate"><strong>{next_page - 1}</strong>'
        f'<a href="/AdminNaverCommentManageView.naver?blogId={OWNER}&amp;paging.currentPage={next_page}">'
        f"{next_page}</a></div>"
    )
    return f'<table><tbody id="tableListById">{cells}</tbody></table>{pager}'


@pytest.fixture
def admin_driver(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path
) -> Callable[[dict[int, str]], tuple[ChromeCommentDriver, list[int]]]:
    def make(pages: dict[int, str]) -> tuple[ChromeCommentDriver, list[int]]:
        asked: list[int] = []

        def answer(route: Route) -> None:
            number = int(parse_qs(urlparse(route.request.url).query)["paging.currentPage"][0])
            asked.append(number)
            route.fulfill(status=200, body=pages[number], content_type="text/html; charset=utf-8")

        context.route(ADMIN_PATTERN, answer)
        settings = load_settings(write_config({}), tmp_path / ".env")
        return ChromeCommentDriver(context, settings, random.Random(7)), asked

    return make


def test_admin_pages_are_read_in_turn_until_a_comment_older_than_the_period(
    admin_driver: Callable[[dict[int, str]], tuple[ChromeCommentDriver, list[int]]],
) -> None:
    pages = {
        1: _admin_html([("a_blog", "201", "2026.11.30. 14:50"), ("b_blog", "201", "2026.11.29. 09:00")], next_page=2),
        2: _admin_html([("c_blog", "201", "2026.11.26. 23:02"), ("d_blog", "201", "2024.08.02. 18:53")], next_page=3),
        3: _admin_html([("e_blog", "201", "2015.01.16. 01:15")]),
    }
    driver, asked = admin_driver(pages)

    commenters = driver.recent_commenters(OWNER, SINCE)

    assert [commenter.blog_id for commenter in commenters] == ["a_blog", "b_blog", "c_blog"]
    assert asked == [1, 2]


def test_admin_reading_ends_on_the_last_page_even_when_every_comment_is_recent(
    admin_driver: Callable[[dict[int, str]], tuple[ChromeCommentDriver, list[int]]],
) -> None:
    driver, asked = admin_driver({1: _admin_html([("a_blog", "201", "2026.11.30. 14:50")])})

    commenters = driver.recent_commenters(OWNER, SINCE)

    assert [commenter.blog_id for commenter in commenters] == ["a_blog"]
    assert asked == [1]


def test_admin_page_without_the_comment_table_is_refused_as_a_changed_screen(
    admin_driver: Callable[[dict[int, str]], tuple[ChromeCommentDriver, list[int]]],
) -> None:
    driver, _ = admin_driver({1: "<html><body>점검 중입니다</body></html>"})

    with pytest.raises(RuntimeError, match="댓글 표"):
        driver.recent_commenters(OWNER, SINCE)


def test_admin_page_that_lands_outside_the_admin_host_stops_everything_as_auth(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path
) -> None:
    context.route(
        ADMIN_PATTERN,
        lambda route: route.fulfill(status=302, headers={"Location": "https://nid.naver.com/nidlogin.login"}),
    )
    context.route("https://nid.naver.com/**", lambda route: route.fulfill(status=200, body="<html>로그인</html>"))
    driver = ChromeCommentDriver(context, load_settings(write_config({}), tmp_path / ".env"), random.Random(7))

    with pytest.raises(CommentStop) as raised:
        driver.recent_commenters(OWNER, SINCE)

    assert raised.value.kind is FailureKind.AUTH
