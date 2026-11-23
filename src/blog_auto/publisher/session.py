"""글쓰기 화면 진입 · 로그인 판별 (DESIGN §7.6 · §9).

로그인 화면이거나 글쓰기 화면이 아니면 아무 입력 없이 전체 중단(auth) — 캡차 · 보안 확인은 재현하지 못해
「모르는 화면」도 멈추는 쪽으로 막는다 (docs/POC.md P8).
이어쓰기 팝업은 판별만 한다 — 「취소」와 알림은 save.py 가 맡는다 (D118).
"""

import re
import time
from datetime import datetime
from enum import StrEnum
from urllib.parse import urlparse

from playwright.sync_api import BrowserContext, Page
from playwright.sync_api import Error as PlaywrightError

NAVER_BLOG = "https://blog.naver.com"
BLOG_HOST = "blog.naver.com"
# 로그인 안 된 프로필로 글쓰기 주소에 가면 이 호스트의 로그인 화면으로 넘어간다 (P8)
LOGIN_HOST = "nid.naver.com"
TITLE_PLACEHOLDER = "제목"
BODY_PLACEHOLDER = "글감과 함께 나의 일상을 기록해보세요!"
RESUME_POPUP = re.compile("작성 중인 글|이어서 작성")
# 「로그인 상태 유지」의 쿠키 — 이름만 본다, 값은 읽지 않는다 (P8)
LOGIN_COOKIES = frozenset({"NID_AUT", "NID_SES"})
ENTRY_TIMEOUT_SECONDS = 20
# 이어쓰기 팝업은 글쓰기 화면이 그려진 뒤에 뜬다 — 그만큼 더 지켜본다 (P7 은 load 뒤 3초)
POPUP_SETTLE_SECONDS = 3
POLL_SECONDS = 0.5
# 첫 이동이 net::ERR_ABORTED 로 한 번 실패한 적이 있다(원인 미확인, P5)
NAVIGATION_RETRIES = 1


class Entry(StrEnum):
    READY = "ready"
    LOGIN = "login"
    RESUME = "resume"
    UNKNOWN = "unknown"


def editor_url(blog_id: str, category_no: int | None = None) -> str:
    """카테고리 번호를 붙이면 그 카테고리가 임시저장에 남는다 (P19). 없으면 카테고리 없이 (P6)."""
    base = f"{NAVER_BLOG}/{blog_id}/postwrite"
    return base if category_no is None else f"{base}?categoryNo={category_no}"


def classify_entry(url: str, *, blog_id: str, title_placeholder: bool, resume_popup: bool) -> Entry:
    """글쓰기 주소로 이동한 뒤의 화면."""
    parsed = urlparse(url)
    if parsed.hostname == LOGIN_HOST:
        return Entry.LOGIN
    if parsed.hostname != BLOG_HOST or parsed.path.rstrip("/") != f"/{blog_id}/postwrite":
        return Entry.UNKNOWN
    if resume_popup:
        return Entry.RESUME
    return Entry.READY if title_placeholder else Entry.UNKNOWN


def open_editor(
    context: BrowserContext,
    *,
    blog_id: str,
    category_no: int | None = None,
    timeout: float = ENTRY_TIMEOUT_SECONDS,
    settle: float = POPUP_SETTLE_SECONDS,
) -> tuple[Page, Entry]:
    """새 탭으로 글쓰기 화면에 들어가 판별한다 — 아무것도 누르지 않는다."""
    page = context.new_page()
    _goto(page, editor_url(blog_id, category_no))
    return page, wait_for_entry(page, blog_id=blog_id, timeout=timeout, settle=settle)


def wait_for_entry(page: Page, *, blog_id: str, timeout: float, settle: float) -> Entry:
    deadline = time.monotonic() + timeout
    entry = read_entry(page, blog_id=blog_id)
    while entry is Entry.UNKNOWN and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        entry = read_entry(page, blog_id=blog_id)
    if entry is not Entry.READY:
        return entry
    time.sleep(settle)
    return read_entry(page, blog_id=blog_id)


def read_entry(page: Page, *, blog_id: str) -> Entry:
    return classify_entry(
        page.url,
        blog_id=blog_id,
        title_placeholder=page.get_by_text(TITLE_PLACEHOLDER, exact=True).filter(visible=True).count() == 1,
        resume_popup=page.get_by_text(RESUME_POPUP).filter(visible=True).count() > 0,
    )


RESUME_TIME = re.compile(r"(\d{1,2})일 (오전|오후) (\d{1,2})시 (\d{1,2})분")
RESUME_TEXT = ".se-popup-alert-text"
# 팝업의 날짜는 「일」뿐이라 이번 달부터 거꾸로 맞는 날을 찾는다 (31일이 없는 달은 건너뜀)
MONTHS_BACK = 3


def read_resume_text(page: Page) -> str | None:
    texts = page.locator(RESUME_TEXT).filter(visible=True)
    return texts.first.inner_text() if texts.count() == 1 else None


def parse_resume_time(text: str, now: datetime) -> datetime | None:
    """「19일 오전 10시 1분에 작성중이던 내용이 있습니다」 → now 이전의 가장 가까운 그 시각 (분 단위)."""
    match = RESUME_TIME.search(text)
    if match is None:
        return None
    day, half, hour, minute = int(match.group(1)), match.group(2), int(match.group(3)), int(match.group(4))
    if hour > 12 or minute > 59:
        return None
    hour24 = hour % 12 + (12 if half == "오후" else 0)
    year, month = now.year, now.month
    for _ in range(MONTHS_BACK):
        try:
            candidate = datetime(year, month, day, hour24, minute, tzinfo=now.tzinfo)
        except ValueError:
            candidate = None
        if candidate is not None and candidate <= now:
            return candidate
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return None


def logged_in(context: BrowserContext) -> bool:
    names = {cookie.get("name") for cookie in context.cookies(NAVER_BLOG)}
    return LOGIN_COOKIES <= names


def _goto(page: Page, url: str) -> None:
    for attempt in range(NAVIGATION_RETRIES + 1):
        try:
            page.goto(url, wait_until="load")
            return
        except PlaywrightError as exc:
            if "ERR_ABORTED" not in str(exc) or attempt == NAVIGATION_RETRIES:
                raise
