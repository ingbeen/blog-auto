import json
import random
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Route, sync_playwright

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.commenter import page as page_module
from blog_auto.commenter.flow import Commenter, CommentStop
from blog_auto.commenter.page import (
    COMMENT_INPUT,
    AdminRow,
    ChromeCommentDriver,
    admin_row,
    buddy_label,
    buddy_window_state,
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
        driver._frame, driver._log_no = tab.main_frame, "1"
        return driver, events, forms

    return make


def _drawn_late(html: str) -> str:
    return (
        "<html><head><title>Loading</title></head><body><script>"
        f"setTimeout(() => {{ document.open(); document.write({json.dumps(html)}); document.close(); }}, 500);"
        "</script></body></html>"
    )


def _message_box_with(oninput: str) -> str:
    return BUDDY_APPLY.replace('<textarea name="message"', f'<textarea oninput="{oninput}" name="message"')


def _request(driver: ChromeCommentDriver, events: list[str], tmp_path: Path, answer: bool | None = None) -> str:
    confirm = None if answer is None else (lambda _summary: answer)
    result = driver.request_buddy(
        BUDDY_MESSAGE, shots_dir=tmp_path / "shots", before_click=lambda: events.append("click"), confirm=confirm
    )
    return result.state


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

    assert _request(driver, events, tmp_path) == "UNKNOWN"
    assert events == []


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


def test_request_declined_at_the_confirm_sends_no_message(buddy_site: BuddySite, tmp_path: Path) -> None:
    driver, events, _ = buddy_site(_buddy_first())

    assert _request(driver, events, tmp_path, answer=False) == "DECLINED"
    assert events == ["first"]


def test_request_whose_message_box_differs_from_the_message_fails_before_recording_the_click(
    buddy_site: BuddySite, tmp_path: Path
) -> None:
    altered = _message_box_with("if(!window.done){window.done=1;this.value+='!';}")
    driver, events, _ = buddy_site(_buddy_first(), after_first=altered)

    with pytest.raises(RuntimeError, match="메시지 칸 글자가 메시지와 달라"):
        _request(driver, events, tmp_path)

    assert events == ["first"]


@pytest.mark.parametrize(
    ("alert", "state"),
    [("잠시 후 다시 시도해 주세요.", "UNKNOWN"), ("서로이웃 신청 진행중입니다.", "PENDING")],
    ids=["unknown_alert", "pending_alert"],
)
def test_request_with_an_alert_while_typing_the_message_never_clicks_the_last_next(
    buddy_site: BuddySite, tmp_path: Path, alert: str, state: str
) -> None:
    alerting = _message_box_with(f"if(!window.done){{window.done=1;alert('{alert}');}}")
    driver, events, _ = buddy_site(_buddy_first(), after_first=alerting)

    assert _request(driver, events, tmp_path) == state
    assert events == ["first"]


def test_request_with_an_alert_while_waiting_for_the_confirm_never_clicks_the_last_next(
    buddy_site: BuddySite, context: BrowserContext, tmp_path: Path
) -> None:
    driver, events, _ = buddy_site(_buddy_first())

    def confirm(_summary: str) -> bool:
        window = next(page for page in context.pages if "BuddyAdd" in page.url)
        window.evaluate("() => { setTimeout(() => alert('확인 대기 중 알림'), 0); }")
        window.wait_for_timeout(500)
        return True

    result = driver.request_buddy(
        BUDDY_MESSAGE, shots_dir=tmp_path / "shots", before_click=lambda: events.append("click"), confirm=confirm
    )

    assert (result.state, events) == ("UNKNOWN", ["first"])


def test_request_with_an_alert_on_the_post_instead_of_a_window_keeps_the_alert_as_an_unknown_window(
    buddy_site: BuddySite, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_module, "BUDDY_WINDOW_TIMEOUT_MS", 1000)
    post = (
        '<html><body><a href="#" class="_addBuddyPop" onclick="alert(\'하루 신청 한도\'); return false;">'
        "이웃추가</a></body></html>"
    )
    driver, events, _ = buddy_site(_buddy_first(), post=post)

    result = driver.request_buddy(BUDDY_MESSAGE, shots_dir=tmp_path / "shots", before_click=lambda: None, confirm=None)

    assert (result.state, "하루 신청 한도" in (result.detail or "")) == ("UNKNOWN", True)
    assert events == []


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
