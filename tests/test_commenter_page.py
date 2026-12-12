import json
import random
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Browser, BrowserContext, Frame, Locator, Page, Route, sync_playwright

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.commenter import page as page_module
from blog_auto.commenter.flow import Commenter, CommentStop
from blog_auto.commenter.page import (
    COMMENT_INPUT,
    SCROLL_EDGE_PIXELS,
    AdminRow,
    ChromeCommentDriver,
    admin_row,
    back_up_target,
    buddy_label,
    buddy_window_state,
    comment_count,
    commenters_from_rows,
    dialogs_after_last_next,
    post_text,
    read_comment_count,
    refused_before_send,
    require_write_box_ready,
    wheel_delta,
)
from blog_auto.config import load_settings

WriteConfig = Callable[[dict[str, str]], Path]
SINCE = datetime(2026, 11, 25, 11, 30, tzinfo=KST)
OWNER = "me_blog"
ADMIN_PATTERN = "https://admin.blog.naver.com/**"
BOX_ID = "naverComment_201_100000000010"
RSS_PATTERN = "https://rss.blog.naver.com/**"
THEME_PATTERN = "https://section.blog.naver.com/**"
THEME_APP = """<html><body><script>
const page = new URLSearchParams(location.search).get('currentPage');
fetch('/ajax/DirectoryPostList.naver?directorySeq=0&pageNo=' + page);
</script></body></html>"""
OTHER_PAGE_APP = """<html><body><script>
fetch('/ajax/DirectoryPostList.naver?directorySeq=0&pageNo=1');
</script></body></html>"""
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


@pytest.mark.parametrize(
    ("html", "label"),
    [
        (
            '<a href="#" class="btn _addBuddyPop">이웃추가</a><a href="#" class="_buddy_popup_btn">서로이웃</a>',
            "이웃추가",
        ),
        (
            '<a href="#" class="_addBuddyPop" style="display:none">이웃추가</a>'
            '<a href="#" class="_buddy_popup_btn"> 서로이웃</a>',
            "서로이웃",
        ),
        (
            '<a href="#" class="_addBuddyPop">이웃추가</a><a href="#" class="_addBuddyPop">이웃추가</a>'
            '<a href="#" class="_buddy_popup_btn">이웃추가</a>',
            None,
        ),
        ('<a href="#" class="_addBuddy" style="display:none">이웃추가</a>', None),
    ],
    ids=["profile_button_first", "post_header_when_the_profile_button_is_hidden", "two_profile_buttons", "only_hidden"],
)
def test_neighbor_button_label_is_read_from_exactly_one_visible_button(
    page: Page, html: str, label: str | None
) -> None:
    page.set_content(html)

    assert buddy_label(page.main_frame) == label


def _theme_list(page: str) -> str:
    posts = [
        {
            "postUrl": f"https://blog.naver.com/page{page}_blog/22450000000{number}",
            "logNo": int(f"22450000000{number}"),
            "commentCnt": number,
            "commentEnable": True,
            "sympathyEnable": True,
        }
        for number in (1, 2)
    ]
    return ")]}',\n" + json.dumps({"result": {"totalCount": 1000, "postList": posts}})


@pytest.fixture
def theme_driver(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path
) -> Callable[[str], tuple[ChromeCommentDriver, list[str]]]:
    def make(app: str) -> tuple[ChromeCommentDriver, list[str]]:
        asked: list[str] = []

        def answer(route: Route) -> None:
            url = urlparse(route.request.url)
            if url.path == "/ThemePost.naver":
                route.fulfill(status=200, body=app, content_type="text/html; charset=utf-8")
                return
            page = parse_qs(url.query)["pageNo"][0]
            asked.append(page)
            route.fulfill(status=200, body=_theme_list(page), content_type="application/json; charset=utf-8")

        context.route(THEME_PATTERN, answer)
        settings = load_settings(write_config({}), tmp_path / ".env")
        return ChromeCommentDriver(context, settings, random.Random(7)), asked

    return make


def test_theme_posts_are_read_from_the_list_the_screen_asks_for_that_page(
    theme_driver: Callable[[str], tuple[ChromeCommentDriver, list[str]]],
) -> None:
    driver, asked = theme_driver(THEME_APP)

    posts = driver.theme_posts(2)

    assert [(post.blog_id, post.log_no, post.comment_count) for post in posts] == [
        ("page2_blog", "224500000001", 1),
        ("page2_blog", "224500000002", 2),
    ]
    assert asked == ["2"]


@pytest.mark.parametrize("app", ["<html><body>점검 중</body></html>", OTHER_PAGE_APP], ids=["no_list", "other_page"])
def test_theme_screen_without_the_list_of_that_page_fails_as_a_changed_screen(
    theme_driver: Callable[[str], tuple[ChromeCommentDriver, list[str]]],
    monkeypatch: pytest.MonkeyPatch,
    app: str,
) -> None:
    monkeypatch.setattr(page_module, "THEME_LIST_TIMEOUT_SECONDS", 1)
    driver, _ = theme_driver(app)

    with pytest.raises(RuntimeError, match="목록 응답"):
        driver.theme_posts(2)


def test_theme_screen_that_lands_outside_the_section_host_stops_everything_as_auth(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path
) -> None:
    context.route(
        THEME_PATTERN,
        lambda route: route.fulfill(status=302, headers={"Location": "https://nid.naver.com/nidlogin.login"}),
    )
    context.route("https://nid.naver.com/**", lambda route: route.fulfill(status=200, body="<html>로그인</html>"))
    driver = ChromeCommentDriver(context, load_settings(write_config({}), tmp_path / ".env"), random.Random(7))

    with pytest.raises(CommentStop) as raised:
        driver.theme_posts(1)

    assert raised.value.kind is FailureKind.AUTH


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


BUDDY_POST_PAGE = (
    '<html><body><a href="#" class="btn _addBuddyPop" onclick="window.open('
    "'https://blog.naver.com/BuddyAdd.naver?blogId=a_blog&trackingCode=profile_buddy_button', 'buddy',"
    " 'width=500,height=500'); return false;\">이웃추가</a></body></html>"
)
BUDDY_MESSAGE = "창가 룸 글 잘 봤어요 우리 서로이웃 해요"


def _buddy_first(mutual: str = "") -> str:
    return (
        "<html><head><title>네이버 :: 이웃추가</title></head><body>"
        '<form name="buddyFrm" method="POST" action="BuddyAdd.naver">'
        '<input type="hidden" name="blogId" value="a_blog">'
        '<span class="wrap_radio checked"><input type="radio" class="radio_button_buddy" id="buddy_add"'
        ' name="relation" value="0" checked><label for="buddy_add">이웃</label></span>'
        '<span class="wrap_radio"><input type="radio" class="radio_button_buddy" id="each_buddy_add"'
        f' name="relation" value="1" {mutual}><label for="each_buddy_add">서로이웃</label></span>'
        '<a href="#" class="button_cancel" onclick="window.close()">취소</a>'
        '<a href="#" class="button_next _buddyAddNext" onclick="document.buddyFrm.submit(); return false;">다음</a>'
        "</form></body></html>"
    )


BUDDY_SETTINGS = (
    "<html><head><title>서로이웃 설정 : 네이버 블로그</title></head><body>"
    '<form name="buddyOrDelFrm" method="post" action="BuddyAdd.naver">'
    '<input type="radio" id="buddy_change" name="relation" value="0" checked><label for="buddy_change">변경</label>'
    '<input type="radio" id="buddy_delete" name="relation" value="-1"><label for="buddy_delete">취소</label>'
    '<a href="#" class="button_next _buddyAddNext" onclick="document.buddyOrDelFrm.submit(); return false;">다음</a>'
    "</form></body></html>"
)
BUDDY_APPLY = (
    "<html><head><title>네이버</title></head><body>"
    '<form name="buddyApplyFrm" method="post" action="BuddyAdd.naver">'
    '<input type="hidden" name="relation" id="relation" value="1">'
    '<textarea name="message" id="message" class="text_box _bothBuddyAddMessage"></textarea>'
    '<a href="#" class="button_cancel" onclick="window.close()">취소</a>'
    '<a href="#" class="button_next _addBothBuddy" onclick="document.forms[\'buddyApplyFrm\'].submit(); return false;">'
    "다음</a></form></body></html>"
)
BUDDY_PENDING = "<html><body><script>alert('서로이웃 신청 진행중입니다.'); window.close();</script></body></html>"
PENDING_ALERT = "서로이웃 신청 진행중입니다."
SPAM_ALERT = "블로그 주인이 설정한 스팸 차단에 의해 서로이웃 신청을 할 수 없습니다."
OTHER_ALERT = "잠시 후 다시 시도해 주세요."
BUDDY_DONE = (
    "<html><head><title>네이버 :: 이웃추가 완료</title></head>"
    "<body><p>a님에게 서로이웃을 신청하였습니다.</p></body></html>"
)

BuddySite = Callable[..., tuple[ChromeCommentDriver, list[str], list[dict[str, list[str]]]]]


@pytest.fixture
def buddy_site(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> BuddySite:
    monkeypatch.setattr(page_module, "PAUSE_SECONDS", (0.0, 0.0))

    def make(
        first: str, after_first: str = BUDDY_APPLY, after_last: str = BUDDY_DONE, post: str = BUDDY_POST_PAGE
    ) -> tuple[ChromeCommentDriver, list[str], list[dict[str, list[str]]]]:
        events: list[str] = []
        forms: list[dict[str, list[str]]] = []

        def answer(route: Route) -> None:
            request = route.request
            body = post
            if urlparse(request.url).path == "/BuddyAdd.naver" and request.method == "POST":
                form = parse_qs(request.post_data or "", keep_blank_values=True)
                forms.append(form)
                events.append("last" if "message" in form else "first")
                body = after_last if "message" in form else after_first
            elif urlparse(request.url).path == "/BuddyAdd.naver":
                body = first
            route.fulfill(status=200, body=body, content_type="text/html; charset=utf-8")

        context.route("https://blog.naver.com/**", answer)
        typing = {"typing_ms_min = 100": "typing_ms_min = 0", "typing_ms_max = 300": "typing_ms_max = 0"}
        driver = ChromeCommentDriver(context, load_settings(write_config(typing), tmp_path / ".env"), random.Random(7))
        tab = driver._tab()
        tab.goto("https://blog.naver.com/a_blog/1")
        driver._frame, driver._log_no, driver._blog_id = tab.main_frame, "1", "a_blog"
        return driver, events, forms

    return make


def _drawn_late(html: str) -> str:
    return (
        "<html><head><title>Loading</title></head><body><script>"
        f"setTimeout(() => {{ document.open(); document.write({json.dumps(html)}); document.close(); }}, 500);"
        "</script></body></html>"
    )


def _full_alert(blog_id: str) -> str:
    return f"죄송합니다. {blog_id}님은 이웃수 5000명 초과로 서로이웃을 더 맺을 수 없습니다. 이웃으로 신청해주세요."


def _message_box_with(oninput: str) -> str:
    return BUDDY_APPLY.replace('<textarea name="message"', f'<textarea oninput="{oninput}" name="message"')


def _request_with_reason(driver: ChromeCommentDriver, events: list[str], tmp_path: Path) -> tuple[str, str]:
    result = driver.request_buddy(
        BUDDY_MESSAGE, shots_dir=tmp_path / "shots", before_click=lambda: events.append("click")
    )
    return result.state, result.detail or ""


def _request(driver: ChromeCommentDriver, events: list[str], tmp_path: Path) -> str:
    return _request_with_reason(driver, events, tmp_path)[0]


def test_request_picks_mutual_types_the_message_and_clicks_only_after_recording_the_click(
    buddy_site: BuddySite, context: BrowserContext, tmp_path: Path
) -> None:
    driver, events, forms = buddy_site(_buddy_first())

    state = _request(driver, events, tmp_path)

    assert state == "REQUESTED"
    assert events == ["first", "click", "last"]
    assert (forms[0]["relation"], forms[1]["message"]) == (["1"], [BUDDY_MESSAGE])
    assert [page.url for page in context.pages if "BuddyAdd" in page.url] == []


@pytest.mark.parametrize(
    ("first", "state"),
    [(_buddy_first("disabled"), "NOT_ACCEPTING"), (BUDDY_SETTINGS, "UNKNOWN")],
    ids=["takes_no_requests", "already_mutual_settings"],
)
def test_request_window_that_cannot_take_a_request_sends_nothing(
    buddy_site: BuddySite, tmp_path: Path, first: str, state: str
) -> None:
    driver, events, _ = buddy_site(first)

    assert _request(driver, events, tmp_path) == state
    assert events == []


def test_request_window_drawn_a_little_after_it_opens_is_waited_for_before_it_is_judged(
    buddy_site: BuddySite, tmp_path: Path
) -> None:
    driver, events, _ = buddy_site(_drawn_late(_buddy_first()))

    assert _request(driver, events, tmp_path) == "REQUESTED"
    assert events == ["first", "click", "last"]


def test_request_window_that_alerts_as_it_opens_is_unknown_and_nothing_is_pressed(
    buddy_site: BuddySite, tmp_path: Path
) -> None:
    alerting = _buddy_first().replace("<head>", "<head><script>alert('잠시 후 다시 시도해 주세요.');</script>")
    driver, events, _ = buddy_site(alerting)

    state, reason = _request_with_reason(driver, events, tmp_path)

    assert (state, "잠시 후 다시 시도해 주세요." in reason) == ("UNKNOWN", True)
    assert events == []


class _TakesNewWindowsLate:
    def __init__(self, context: BrowserContext) -> None:
        self._context = context

    def __getattr__(self, name: str) -> object:
        return getattr(self._context, name)

    @contextmanager
    def expect_page(self, timeout: float) -> Iterator[object]:
        with self._context.expect_page(timeout=timeout) as info:
            yield info
        time.sleep(1)


def test_request_window_that_alerts_before_the_driver_takes_the_window_is_unknown_and_nothing_is_pressed(
    buddy_site: BuddySite, context: BrowserContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alerting = _buddy_first().replace("<head>", "<head><script>alert('잠시 후 다시 시도해 주세요.');</script>")
    driver, events, _ = buddy_site(alerting)
    monkeypatch.setattr(driver, "_context", _TakesNewWindowsLate(context))

    state, reason = _request_with_reason(driver, events, tmp_path)

    assert (state, "잠시 후 다시 시도해 주세요." in reason) == ("UNKNOWN", True)
    assert events == []


def test_request_window_that_alerts_and_closes_itself_as_it_opens_is_unknown_with_the_alert(
    buddy_site: BuddySite, tmp_path: Path
) -> None:
    closing = "<html><head><script>alert('하루 신청 한도'); window.close();</script></head><body></body></html>"
    driver, events, _ = buddy_site(closing)

    state, reason = _request_with_reason(driver, events, tmp_path)

    assert (state, "하루 신청 한도" in reason) == ("UNKNOWN", True)
    assert events == []


def test_request_with_an_alert_on_the_post_after_the_window_opens_never_sends_the_request(
    buddy_site: BuddySite, tmp_path: Path
) -> None:
    post = BUDDY_POST_PAGE.replace(
        "return false;", "setTimeout(() => alert('잠시 후 다시 시도해 주세요.'), 0); return false;"
    )
    driver, events, _ = buddy_site(_buddy_first(), post=post)

    state, reason = _request_with_reason(driver, events, tmp_path)

    assert (state, "잠시 후 다시 시도해 주세요." in reason) == ("UNKNOWN", True)
    assert "last" not in events


def test_request_after_an_alert_on_the_post_since_it_was_opened_never_opens_the_window(
    buddy_site: BuddySite, context: BrowserContext, tmp_path: Path
) -> None:
    driver, events, _ = buddy_site(_buddy_first())
    driver._tab().evaluate("() => alert('공감 한도')")

    state, reason = _request_with_reason(driver, events, tmp_path)

    assert (state, "공감 한도" in reason) == ("UNKNOWN", True)
    assert (events, [page.url for page in context.pages if "BuddyAdd" in page.url]) == ([], [])


def test_request_after_an_alert_that_reaches_the_driver_only_while_it_finds_the_button_never_opens_the_window(
    buddy_site: BuddySite, context: BrowserContext, tmp_path: Path
) -> None:
    driver, events, _ = buddy_site(_buddy_first())
    driver._tab().evaluate("() => { setTimeout(() => alert('늦게 온 공감 한도'), 0); }")
    time.sleep(1)

    state, reason = _request_with_reason(driver, events, tmp_path)

    assert (state, "늦게 온 공감 한도" in reason) == ("UNKNOWN", True)
    assert (events, [page.url for page in context.pages if "BuddyAdd" in page.url]) == ([], [])


def test_request_window_that_never_draws_a_known_form_is_unknown_and_sends_nothing(
    buddy_site: BuddySite, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_module, "BUDDY_STEP_TIMEOUT_SECONDS", 1)
    driver, events, _ = buddy_site("<html><head><title>네이버</title></head><body>잠시 후 다시</body></html>")

    assert _request(driver, events, tmp_path) == "UNKNOWN"
    assert events == []


def test_request_already_pending_is_known_from_the_alert_after_the_first_next(
    buddy_site: BuddySite, tmp_path: Path
) -> None:
    driver, events, _ = buddy_site(_buddy_first(), after_first=BUDDY_PENDING)

    assert _request(driver, events, tmp_path) == "PENDING"
    assert events == ["first"]


def test_request_to_a_blogger_whose_neighbors_are_full_is_known_from_the_alert_after_the_first_next(
    buddy_site: BuddySite, tmp_path: Path
) -> None:
    full = f"<html><body><script>alert('{_full_alert('a_blog')}');</script></body></html>"
    driver, events, _ = buddy_site(_buddy_first(), after_first=full)

    assert _request(driver, events, tmp_path) == "BUDDIES_FULL"
    assert events == ["first"]


@pytest.mark.parametrize(
    ("dialogs", "state"),
    [
        ([f"alert: {_full_alert('a_blog')}"], "BUDDIES_FULL"),
        ([f"alert: {PENDING_ALERT}"], "PENDING"),
        ([f"alert: {_full_alert('b_blog')}"], None),
        ([f"alert: {_full_alert('a_blog')}", f"alert: {OTHER_ALERT}"], None),
        ([f"alert: {OTHER_ALERT}", f"alert: {_full_alert('a_blog')}"], None),
        ([], None),
    ],
    ids=["full_alone", "pending_alone", "full_naming_another_blog", "full_then_other", "other_then_full", "none"],
)
def test_only_a_single_known_alert_naming_the_opened_blog_is_a_refusal_before_sending(
    dialogs: list[str], state: str | None
) -> None:
    result = refused_before_send(dialogs, "a_blog")

    assert (None if result is None else result.state) == state


def test_request_whose_message_box_differs_from_the_message_fails_before_recording_the_click(
    buddy_site: BuddySite, tmp_path: Path
) -> None:
    altered = _message_box_with("if(!window.done){window.done=1;this.value+='!';}")
    driver, events, _ = buddy_site(_buddy_first(), after_first=altered)

    with pytest.raises(RuntimeError, match="메시지 칸 글자가 메시지와 달라"):
        _request(driver, events, tmp_path)

    assert events == ["first"]


@pytest.mark.parametrize(
    ("alert", "state", "reason"),
    [
        ("잠시 후 다시 시도해 주세요.", "UNKNOWN", "잠시 후 다시 시도해 주세요."),
        ("서로이웃 신청 진행중입니다.", "PENDING", "이미 서로이웃을 신청해 둔"),
        (_full_alert("a_blog"), "BUDDIES_FULL", "이웃이 5000명을 넘어"),
    ],
    ids=["unknown_alert", "pending_alert", "full_alert"],
)
def test_request_with_an_alert_while_typing_the_message_never_clicks_the_last_next(
    buddy_site: BuddySite, tmp_path: Path, alert: str, state: str, reason: str
) -> None:
    alerting = _message_box_with(f"if(!window.done){{window.done=1;alert('{alert}');}}")
    driver, events, _ = buddy_site(_buddy_first(), after_first=alerting)

    found, why = _request_with_reason(driver, events, tmp_path)

    assert (found, reason in why) == (state, True)
    assert events == ["first"]


def test_request_stops_typing_once_the_focus_leaves_the_message_box(buddy_site: BuddySite, tmp_path: Path) -> None:
    tabbed = _message_box_with("if(this.value.length===2){document.querySelector('a._addBothBuddy').focus();}")
    driver, events, _ = buddy_site(_buddy_first(), after_first=tabbed)

    with pytest.raises(
        RuntimeError, match=r"치는 도중 포커스가 신청 메시지 칸을 벗어나 멈췄습니다 \(지금 포커스: 'a'\)"
    ):
        _request(driver, events, tmp_path)

    assert events == ["first"]


def test_request_with_an_alert_after_the_message_is_checked_never_clicks_the_last_next(
    buddy_site: BuddySite, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver, events, _ = buddy_site(_buddy_first())
    checked = page_module._before_last_next

    def check_then_alert(popup: Page, dialogs: list[str], blog_id: str, message: str) -> object:
        result = checked(popup, dialogs, blog_id, message)
        popup.evaluate("() => { setTimeout(() => alert('쉬는 사이 알림'), 0); }")
        popup.wait_for_timeout(500)
        return result

    monkeypatch.setattr(page_module, "_before_last_next", check_then_alert)

    state, reason = _request_with_reason(driver, events, tmp_path)

    assert (state, "쉬는 사이 알림" in reason, events) == ("UNKNOWN", True, ["first"])


def test_request_with_an_alert_on_the_post_instead_of_a_window_keeps_the_alert_as_an_unknown_window(
    buddy_site: BuddySite, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_module, "BUDDY_WINDOW_TIMEOUT_MS", 1000)
    post = (
        '<html><body><a href="#" class="_addBuddyPop" onclick="alert(\'하루 신청 한도\'); return false;">'
        "이웃추가</a></body></html>"
    )
    driver, events, _ = buddy_site(_buddy_first(), post=post)

    result = driver.request_buddy(BUDDY_MESSAGE, shots_dir=tmp_path / "shots", before_click=lambda: None)

    assert (result.state, "하루 신청 한도" in (result.detail or "")) == ("UNKNOWN", True)
    assert events == []


@pytest.mark.parametrize(
    ("dialogs", "state"),
    [
        ([f"alert: {SPAM_ALERT}"], "SPAM_BLOCKED"),
        ([f"alert: {OTHER_ALERT}"], "UNKNOWN"),
        ([f"alert: {SPAM_ALERT}", f"alert: {OTHER_ALERT}"], "UNKNOWN"),
        ([f"alert: {OTHER_ALERT}", f"alert: {SPAM_ALERT}"], "UNKNOWN"),
    ],
    ids=["spam_alone", "other_alone", "spam_then_other", "other_then_spam"],
)
def test_dialogs_after_the_last_next_are_spam_blocked_only_when_the_spam_alert_is_alone(
    dialogs: list[str], state: str
) -> None:
    result = dialogs_after_last_next(dialogs)

    assert result is not None and result.state == state


def test_no_dialog_after_the_last_next_leaves_the_end_to_the_done_words() -> None:
    assert dialogs_after_last_next([]) is None


@pytest.mark.parametrize(
    ("alert", "state"), [(SPAM_ALERT, "SPAM_BLOCKED"), (OTHER_ALERT, "UNKNOWN")], ids=["spam", "other"]
)
def test_request_with_an_alert_after_the_last_next_is_judged_after_the_click(
    buddy_site: BuddySite, tmp_path: Path, alert: str, state: str
) -> None:
    driver, events, _ = buddy_site(
        _buddy_first(), after_last=f"<html><body><script>alert('{alert}');</script></body></html>"
    )

    assert _request(driver, events, tmp_path) == state
    assert events == ["first", "click", "last"]


def test_request_without_the_done_words_fails_after_the_click_as_maybe_sent(
    buddy_site: BuddySite, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_module, "BUDDY_STEP_TIMEOUT_SECONDS", 1)
    driver, events, _ = buddy_site(_buddy_first(), after_last="<html><body>잠시 후 다시</body></html>")

    with pytest.raises(RuntimeError, match="신청됐을 수 있습니다"):
        _request(driver, events, tmp_path)

    assert events == ["first", "click", "last"]


@pytest.mark.parametrize(
    ("html", "state"),
    [(_buddy_first(), "ADD"), (_buddy_first("disabled"), "NOT_ACCEPTING"), (BUDDY_SETTINGS, "UNKNOWN")],
    ids=["open", "closed", "settings"],
)
def test_request_window_state_is_read_from_its_title_form_and_mutual_choice(page: Page, html: str, state: str) -> None:
    page.set_content(html)

    assert buddy_window_state(page)[0] == state


POST_FRAME_PAGE = (
    '<html style="height:100%"><body style="margin:0;height:100%">'
    '<iframe name="mainFrame" src="/PostView.naver" style="display:block;width:100%;height:100%;border:0"></iframe>'
    "</body></html>"
)
POST_FRAME_BODY = (
    '<html><body style="margin:0"><div style="height:2000px"></div><script>'
    "window.wheels = [];"
    "addEventListener('wheel', (e) => wheels.push("
    "[e.deltaY, scrollY, document.scrollingElement.scrollHeight - innerHeight]), {passive: false});"
    "</script></body></html>"
)
Wheel = tuple[float, float, float]


@pytest.fixture
def read_post(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., list[Wheel]]:
    monkeypatch.setattr(page_module, "SCROLL_PAUSE_SECONDS", (0.25, 0.25))
    monkeypatch.setattr(page_module, "SCROLL_PIXELS", (500, 500))

    def answer(route: Route) -> None:
        body = POST_FRAME_BODY if urlparse(route.request.url).path == "/PostView.naver" else POST_FRAME_PAGE
        route.fulfill(status=200, body=body, content_type="text/html; charset=utf-8")

    context.route("https://blog.naver.com/**", answer)

    def read(seed: int, start: int = 0) -> list[Wheel]:
        settings = load_settings(write_config({}), tmp_path / ".env")
        driver = ChromeCommentDriver(context, settings, random.Random(seed))
        tab = driver._tab()
        tab.goto("https://blog.naver.com/a_blog/1")
        frame = tab.frame(name="mainFrame")
        if frame is None:
            raise RuntimeError("시험 화면에 글 프레임이 없습니다")
        frame.wait_for_load_state("load")
        frame.evaluate("(y) => scrollTo(0, y)", start)
        driver._frame, driver._log_no = frame, "1"
        driver.dwell(4)
        return [(delta, top, end) for delta, top, end in frame.evaluate("() => wheels")]

    return read


def test_reading_never_wheels_down_once_the_post_frame_is_at_its_bottom(
    read_post: Callable[..., list[Wheel]],
) -> None:
    wheels = read_post(7)

    at_bottom = [delta for delta, top, end in wheels if top >= end - 1]
    assert at_bottom
    assert all(delta < 0 for delta in at_bottom)


@pytest.mark.parametrize("seed", [7, 16])
def test_reading_goes_back_up_past_the_middle_but_not_to_the_top_and_then_down_again(
    read_post: Callable[..., list[Wheel]], seed: int
) -> None:
    wheels = read_post(seed)

    turns = [(top, end) for (before, _, _), (delta, top, end) in pairwise(wheels) if before < 0 < delta]
    assert turns
    top, end = turns[0]
    assert 0 < top <= end / 2


def test_reading_goes_back_up_only_to_around_the_middle_of_what_lies_below_where_it_started(
    read_post: Callable[..., list[Wheel]],
) -> None:
    wheels = read_post(7, start=600)

    turns = [(top, end) for (before, _, _), (delta, top, end) in pairwise(wheels) if before < 0 < delta]
    assert turns
    top, end = turns[0]
    assert 600 + (end - 600) / 4 <= top <= 600 + (end - 600) / 2


@pytest.mark.parametrize("seed", range(20))
def test_bottom_within_the_edge_sets_a_target_past_the_middle_of_the_post_but_not_near_its_head(seed: int) -> None:
    target = back_up_target(None, 1000 - SCROLL_EDGE_PIXELS, 400, 1000, random.Random(seed))

    assert target is not None
    assert 400 + 600 / 4 <= target <= 400 + 600 / 2


@pytest.mark.parametrize(
    ("target", "top", "expected"),
    [
        (None, 1000 - SCROLL_EDGE_PIXELS - 1, None),
        (400.0, 401.0, 400.0),
        (400.0, 400.0, None),
        (5.0, SCROLL_EDGE_PIXELS, None),
        (556.97, 557.0, None),
    ],
    ids=[
        "above_the_bottom_keeps_down",
        "below_the_target_keeps_up",
        "at_the_target_turns_down",
        "at_the_top_turns_down",
        "top_rounded_to_a_whole_pixel_past_the_target_turns_down",
    ],
)
def test_reading_turns_only_at_the_bottom_at_its_target_or_at_the_top(
    target: float | None, top: float, expected: float | None
) -> None:
    assert back_up_target(target, top, 0, 1000, random.Random(7)) == expected


@pytest.mark.parametrize("end", [0, 15], ids=["cannot_scroll", "scrolls_only_within_the_edge"])
def test_post_frame_without_room_to_go_back_keeps_wheeling_down(end: int) -> None:
    assert back_up_target(None, end, 0, end, random.Random(7)) is None


@pytest.mark.parametrize(
    ("target", "top", "expected"),
    [(None, 600.0, 500), (400.0, 1000.0, -500), (400.0, 600.0, -200)],
    ids=["down_by_the_wheel", "up_by_the_wheel", "up_only_as_far_as_the_target"],
)
def test_going_back_up_stops_at_its_target_instead_of_passing_it(
    target: float | None, top: float, expected: float
) -> None:
    assert wheel_delta(target, top, 500) == expected


COMMENT_LOG_NO = "100000000010"
COMMENT_TEXT = "창가 룸 글 잘 봤어요"
COMMENT_PAGE = (
    f'<html><body><div id="{BOX_ID}"><div class="u_cbox_write_wrap">'
    f'<div class="u_cbox_text" contenteditable="true" id="{BOX_ID}__write_textarea"></div>'
    '<span class="u_cbox_count_num">0</span><input type="checkbox" class="u_cbox_secret_check">'
    f"{SUBMIT_TAG}>등록</button></div></div><script>"
    "const field = document.querySelector('.u_cbox_text');"
    "field.addEventListener('input', () => {"
    "document.querySelector('.u_cbox_count_num').textContent = field.innerText.length; });"
    "</script></body></html>"
)


def test_comment_changed_while_pausing_before_the_register_click_is_never_clicked(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_module, "PAUSE_SECONDS", (0.0, 0.0))
    typing = {"typing_ms_min = 100": "typing_ms_min = 0", "typing_ms_max = 300": "typing_ms_max = 0"}
    driver = ChromeCommentDriver(context, load_settings(write_config(typing), tmp_path / ".env"), random.Random(7))
    tab = driver._tab()
    tab.set_content(COMMENT_PAGE)
    driver._frame, driver._log_no = tab.main_frame, COMMENT_LOG_NO
    checked = ChromeCommentDriver._before_submit
    typed: list[str] = []

    def check_then_someone_types(
        self: ChromeCommentDriver, frame: Frame, box: Locator, field: Locator, field_id: str, text: str
    ) -> list[str]:
        problems = checked(self, frame, box, field, field_id, text)
        if not typed:
            tab.keyboard.type("!")
            typed.append("!")
        return problems

    monkeypatch.setattr(ChromeCommentDriver, "_before_submit", check_then_someone_types)
    clicks: list[str] = []

    with pytest.raises(RuntimeError, match="누르기 직전"):
        driver.post_comment(
            COMMENT_TEXT,
            shots_dir=tmp_path / "shots",
            before_click=lambda: clicks.append("click"),
            after_posted=lambda: None,
        )

    assert clicks == []


def test_comment_typing_stops_once_the_focus_leaves_the_field_so_its_keys_never_press_register(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_module, "PAUSE_SECONDS", (0.0, 0.0))
    typing = {"typing_ms_min = 100": "typing_ms_min = 0", "typing_ms_max = 300": "typing_ms_max = 0"}
    driver = ChromeCommentDriver(context, load_settings(write_config(typing), tmp_path / ".env"), random.Random(7))
    tab = driver._tab()
    tabbed = COMMENT_PAGE.replace(SUBMIT_TAG, f'{SUBMIT_TAG} onclick="window.registered = true"').replace(
        "</script>",
        "field.addEventListener('input', () => {"
        " if (field.innerText.length === 2) document.querySelector('button.u_cbox_btn_upload').focus(); });"
        "</script>",
    )
    tab.set_content(tabbed)
    driver._frame, driver._log_no = tab.main_frame, COMMENT_LOG_NO
    clicks: list[str] = []

    with pytest.raises(
        RuntimeError, match=r"치는 도중 포커스가 댓글 입력칸을 벗어나 멈췄습니다 \(지금 포커스: 'button'\)"
    ):
        driver.post_comment(
            COMMENT_TEXT,
            shots_dir=tmp_path / "shots",
            before_click=lambda: clicks.append("click"),
            after_posted=lambda: None,
        )

    assert (tab.evaluate("() => window.registered === true"), clicks) == (False, [])


ALERT_AFTER_LIKE_PAGE = COMMENT_PAGE.replace(
    "</button></div></div><script>",
    f'</button></div><ul></ul></div><div id="area_sympathy{COMMENT_LOG_NO}"><div class="my_reaction">'
    '<a class="u_likeit_button _face off" aria-pressed="false" role="button"'
    ' style="display:inline-block;width:20px;height:20px"></a></div></div><script>',
).replace(
    "</script>",
    "document.querySelector('button.u_cbox_btn_upload').addEventListener('click', () => {"
    " const item = document.createElement('li'); item.className = 'u_cbox_comment';"
    " item.setAttribute('data-info', 'mine:true');"
    " const contents = document.createElement('span'); contents.className = 'u_cbox_contents';"
    " contents.textContent = field.innerText; item.appendChild(contents);"
    " document.querySelector('ul').appendChild(item); });"
    "document.querySelector('a._face').addEventListener('click', (event) => {"
    " event.target.className = 'u_likeit_button _face on'; event.target.setAttribute('aria-pressed', 'true');"
    " setTimeout(() => alert('공감 한도'), 0); });"
    "</script>",
)


def test_comment_with_an_alert_that_comes_with_the_like_after_the_register_click_stops_the_run(
    context: BrowserContext, write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_module, "PAUSE_SECONDS", (0.0, 0.0))
    typing = {"typing_ms_min = 100": "typing_ms_min = 0", "typing_ms_max = 300": "typing_ms_max = 0"}
    driver = ChromeCommentDriver(context, load_settings(write_config(typing), tmp_path / ".env"), random.Random(7))
    tab = driver._tab()
    tab.set_content(ALERT_AFTER_LIKE_PAGE)
    driver._frame, driver._log_no = tab.main_frame, COMMENT_LOG_NO

    with pytest.raises(CommentStop, match="「등록」 뒤 확인창이 떴습니다: .*공감 한도"):
        driver.post_comment(
            COMMENT_TEXT, shots_dir=tmp_path / "shots", before_click=lambda: None, after_posted=lambda: None
        )
