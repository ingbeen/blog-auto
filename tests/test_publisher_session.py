from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import TypedDict

import pytest
from playwright.sync_api import Browser, BrowserContext, Route, sync_playwright

from blog_auto.clock import KST
from blog_auto.publisher.session import Entry, classify_entry, editor_url, logged_in, open_editor, parse_resume_time

FIXTURES = Path(__file__).parent / "fixtures" / "publisher"
BLOG_ID = "testblog"
EDITOR = f"https://blog.naver.com/{BLOG_ID}/postwrite"
LOGIN = "https://nid.naver.com/nidlogin.login?mode=form&url=https%3A%2F%2Fblog.naver.com"


class Fast(TypedDict):
    timeout: float
    settle: float


FAST: Fast = {"timeout": 1.0, "settle": 0.0}

Pages = dict[str, tuple[int, dict[str, str], str]]


@pytest.mark.parametrize(
    ("url", "title_placeholder", "resume_popup", "entry"),
    [
        (LOGIN, False, False, Entry.LOGIN),
        (EDITOR, True, False, Entry.READY),
        (f"{EDITOR}?categoryNo=6", True, False, Entry.READY),
        (EDITOR, True, True, Entry.RESUME),
        (EDITOR, False, False, Entry.UNKNOWN),
        (f"https://blog.naver.com/{BLOG_ID}", True, False, Entry.UNKNOWN),
        ("https://blog.naver.com/otherblog/postwrite", True, False, Entry.UNKNOWN),
        ("https://nid.naver.com.example.com/postwrite", True, False, Entry.UNKNOWN),
    ],
    ids=[
        "login_host",
        "editor",
        "editor_with_category",
        "resume_popup",
        "editor_not_drawn",
        "blog_home",
        "other_blog",
        "look_alike_host",
    ],
)
def test_entry_is_unknown_unless_login_host_or_own_editor_with_title(
    url: str, title_placeholder: bool, resume_popup: bool, entry: Entry
) -> None:
    assert classify_entry(url, blog_id=BLOG_ID, title_placeholder=title_placeholder, resume_popup=resume_popup) == entry


NOW = datetime(2026, 11, 19, 10, 30, tzinfo=KST)


@pytest.mark.parametrize(
    ("text", "now", "expected"),
    [
        ("19일 오전 10시 1분에 작성중이던 내용이 있습니다.", NOW, datetime(2026, 11, 19, 10, 1, tzinfo=KST)),
        ("18일 오후 12시 5분에 작성중이던", NOW, datetime(2026, 11, 18, 12, 5, tzinfo=KST)),
        ("19일 오전 12시 0분에 작성중이던", NOW, datetime(2026, 11, 19, 0, 0, tzinfo=KST)),
        ("18일 오후 9시 22분에 작성중이던", NOW, datetime(2026, 11, 18, 21, 22, tzinfo=KST)),
        ("25일 오전 9시 0분에 작성중이던", NOW, datetime(2026, 10, 25, 9, 0, tzinfo=KST)),
        ("19일 오전 11시 0분에 작성중이던", NOW, datetime(2026, 10, 19, 11, 0, tzinfo=KST)),
        ("31일 오후 1시 0분에", datetime(2026, 12, 1, 9, 0, tzinfo=KST), datetime(2026, 10, 31, 13, 0, tzinfo=KST)),
    ],
    ids=["morning", "noon", "midnight", "evening", "last_month", "later_today_is_last_month", "skips_short_month"],
)
def test_resume_time_is_read_as_the_latest_past_moment(text: str, now: datetime, expected: datetime) -> None:
    assert parse_resume_time(text, now) == expected


@pytest.mark.parametrize(
    "text", ["작성 중인 글이 있습니다.", "19일 오전 13시 1분", ""], ids=["no_time", "bad_hour", "empty"]
)
def test_unreadable_resume_time_is_none(text: str) -> None:
    assert parse_resume_time(text, NOW) is None


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(channel="chrome", headless=True)
        yield launched
        launched.close()


@pytest.fixture
def serve(browser: Browser) -> Iterator[Callable[[Pages], BrowserContext]]:
    contexts: list[BrowserContext] = []

    def make(pages: Pages) -> BrowserContext:
        context = browser.new_context()
        contexts.append(context)

        def handle(route: Route) -> None:
            url = route.request.url
            if url not in pages:
                route.abort()
                return
            status, headers, fixture = pages[url]
            body = (FIXTURES / fixture).read_text(encoding="utf-8") if fixture else ""
            route.fulfill(status=status, headers=headers, body=body, content_type="text/html; charset=utf-8")

        context.route("**/*", handle)
        return context

    yield make
    for context in contexts:
        context.close()


def test_editor_fragment_is_ready(serve: Callable[[Pages], BrowserContext]) -> None:
    context = serve({EDITOR: (200, {}, "p12-editor.html")})

    _, entry = open_editor(context, blog_id=BLOG_ID, **FAST)

    assert entry is Entry.READY


def test_resume_popup_is_detected(serve: Callable[[Pages], BrowserContext]) -> None:
    context = serve({EDITOR: (200, {}, "p12-editor-resume.html")})

    _, entry = open_editor(context, blog_id=BLOG_ID, **FAST)

    assert entry is Entry.RESUME


def test_redirect_to_login_is_detected(serve: Callable[[Pages], BrowserContext]) -> None:
    context = serve({EDITOR: (302, {"location": LOGIN}, ""), LOGIN: (200, {}, "p8-login.html")})

    page, entry = open_editor(context, blog_id=BLOG_ID, **FAST)

    assert entry is Entry.LOGIN
    assert page.url == LOGIN


def test_unknown_page_on_editor_address_is_unknown(serve: Callable[[Pages], BrowserContext]) -> None:
    context = serve({EDITOR: (200, {}, "p8-login.html")})

    _, entry = open_editor(context, blog_id=BLOG_ID, **FAST)

    assert entry is Entry.UNKNOWN


@pytest.mark.parametrize(
    ("names", "expected"),
    [({"NID_AUT", "NID_SES"}, True), ({"NID_SES"}, False), (set(), False)],
    ids=["both", "one_missing", "none"],
)
def test_logged_in_needs_both_login_cookies(browser: Browser, names: set[str], expected: bool) -> None:
    context = browser.new_context()
    try:
        context.add_cookies([{"name": name, "value": "x", "domain": ".naver.com", "path": "/"} for name in names])

        assert logged_in(context) is expected
    finally:
        context.close()


def test_editor_url_carries_the_category_number() -> None:
    with_number = editor_url(BLOG_ID, 8)

    assert with_number == f"https://blog.naver.com/{BLOG_ID}/postwrite?categoryNo=8"
    assert editor_url(BLOG_ID) == f"https://blog.naver.com/{BLOG_ID}/postwrite"
    assert classify_entry(with_number, blog_id=BLOG_ID, title_placeholder=True, resume_popup=False) is Entry.READY
