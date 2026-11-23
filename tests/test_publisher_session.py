"""글쓰기 화면 판별 — 로그인 화면 · 모르는 화면이면 auth, 이어쓰기 팝업은 멈춤 (DESIGN §7.6 · D65 · docs/POC.md P8).

화면 판별은 실제 화면에서 잘라 낸 HTML 조각(tests/fixtures/publisher/)을 헤드리스 시스템 크롬에 띄워 확인한다.
요청은 모두 page.route 로 가로채 조각을 돌려준다 — 네트워크를 쓰지 않는다.
"""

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


# 조각은 즉시 그려진다 — 기다림을 줄여 테스트를 빠르게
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
def test_classify_entry(url: str, title_placeholder: bool, resume_popup: bool, entry: Entry) -> None:
    """로그인 호스트면 로그인, 내 블로그 글쓰기 주소가 아니거나 제목 자리표시가 없으면 모르는 화면, 팝업이면 이어쓰기.

    Given: 이동한 뒤의 주소 · 화면 사실
    When: 판별하면
    Then: 그 판정 — 비슷한 호스트 · 다른 블로그는 모르는 화면(멈춤)
    """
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
    """이어쓰기 팝업의 「일 · 오전/오후 · 시 · 분」은 now 이전의 가장 가까운 시각이다 — 달은 없어 거꾸로 맞춘다 (D107).

    Given: 팝업 문구와 지금
    When: 시각을 읽으면
    Then: 오전 12시 = 0시, 오후 12시 = 12시, 오늘보다 뒤면 지난달, 그 날이 없는 달은 건너뜀
    """
    assert parse_resume_time(text, now) == expected


@pytest.mark.parametrize(
    "text", ["작성 중인 글이 있습니다.", "19일 오전 13시 1분", ""], ids=["no_time", "bad_hour", "empty"]
)
def test_unreadable_resume_time_is_none(text: str) -> None:
    """시각을 읽지 못하면 None — 우리 것인지 모르니 누르지 않는 쪽으로 간다.

    Given: 시각이 없거나 틀린 문구
    When: 읽으면
    Then: None
    """
    assert parse_resume_time(text, NOW) is None


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(channel="chrome", headless=True)
        yield launched
        launched.close()


@pytest.fixture
def serve(browser: Browser) -> Iterator[Callable[[Pages], BrowserContext]]:
    """주소 → (상태 코드, 헤더, 조각 파일 이름) 대로만 응답하는 컨텍스트. 그 밖의 요청은 끊는다."""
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
    """글쓰기 화면 조각이면 정상 — 저장 · 발행 버튼이 있어도 아무것도 누르지 않는다.

    Given: 글쓰기 주소가 실제 화면에서 잘라 낸 글쓰기 화면 조각을 돌려줌
    When: 들어가면
    Then: 정상
    """
    context = serve({EDITOR: (200, {}, "p12-editor.html")})

    _, entry = open_editor(context, blog_id=BLOG_ID, **FAST)

    assert entry is Entry.READY


def test_resume_popup_is_detected(serve: Callable[[Pages], BrowserContext]) -> None:
    """이어쓰기 팝업이 뜬 화면이면 이어쓰기 — 「취소」 · 「확인」을 누르지 않는다 (D65).

    Given: 팝업이 뜬 글쓰기 화면 조각 (P12 에서 잘라 냄)
    When: 들어가면
    Then: 이어쓰기
    """
    context = serve({EDITOR: (200, {}, "p12-editor-resume.html")})

    _, entry = open_editor(context, blog_id=BLOG_ID, **FAST)

    assert entry is Entry.RESUME


def test_redirect_to_login_is_detected(serve: Callable[[Pages], BrowserContext]) -> None:
    """로그인이 풀린 프로필은 로그인 화면으로 넘어간다 — 그 호스트면 로그인 (P8).

    Given: 글쓰기 주소가 로그인 화면으로 넘기고, 로그인 화면은 P8 조각
    When: 들어가면
    Then: 로그인
    """
    context = serve({EDITOR: (302, {"location": LOGIN}, ""), LOGIN: (200, {}, "p8-login.html")})

    page, entry = open_editor(context, blog_id=BLOG_ID, **FAST)

    assert entry is Entry.LOGIN
    assert page.url == LOGIN


def test_unknown_page_on_editor_address_is_unknown(serve: Callable[[Pages], BrowserContext]) -> None:
    """글쓰기 주소인데 제목 자리표시가 없으면 모르는 화면 — 보안 확인일 수 있어 멈추는 쪽 (P8 미검증).

    Given: 글쓰기 주소가 로그인 조각(제목 자리표시 없음)을 돌려줌
    When: 들어가면 (기다림 상한 1초)
    Then: 모르는 화면
    """
    context = serve({EDITOR: (200, {}, "p8-login.html")})

    _, entry = open_editor(context, blog_id=BLOG_ID, **FAST)

    assert entry is Entry.UNKNOWN


@pytest.mark.parametrize(
    ("names", "expected"),
    [({"NID_AUT", "NID_SES"}, True), ({"NID_SES"}, False), (set(), False)],
    ids=["both", "one_missing", "none"],
)
def test_logged_in_needs_both_login_cookies(browser: Browser, names: set[str], expected: bool) -> None:
    """저장 직전 로그인 확인은 로그인 쿠키 두 개가 다 있을 때만 참 — 이름만 본다 (P8).

    Given: .naver.com 쿠키 이름들 (값은 가짜)
    When: 확인하면
    Then: 둘 다 있을 때만 참
    """
    context = browser.new_context()
    try:
        context.add_cookies([{"name": name, "value": "x", "domain": ".naver.com", "path": "/"} for name in names])

        assert logged_in(context) is expected
    finally:
        context.close()


def test_editor_url_carries_the_category_number() -> None:
    """글쓰기 주소에 형식의 카테고리 번호를 붙이면 그 카테고리가 임시저장에 남는다 (P19) — 없으면 카테고리 없이.

    Given: 블로그 ID 와 카테고리 번호 8 · 번호 없음
    When: 글쓰기 주소를 만들면
    Then: …/postwrite?categoryNo=8 · …/postwrite, 둘 다 글쓰기 화면으로 판별
    """
    with_number = editor_url(BLOG_ID, 8)

    assert with_number == f"https://blog.naver.com/{BLOG_ID}/postwrite?categoryNo=8"
    assert editor_url(BLOG_ID) == f"https://blog.naver.com/{BLOG_ID}/postwrite"
    assert classify_entry(with_number, blog_id=BLOG_ID, title_placeholder=True, resume_popup=False) is Entry.READY
