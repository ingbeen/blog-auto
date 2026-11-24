import re
import time
from datetime import datetime
from enum import StrEnum
from urllib.parse import urlparse

from playwright.sync_api import BrowserContext, Page
from playwright.sync_api import Error as PlaywrightError

NAVER_BLOG = "https://blog.naver.com"
BLOG_HOST = "blog.naver.com"
LOGIN_HOST = "nid.naver.com"
TITLE_PLACEHOLDER = "제목"
BODY_PLACEHOLDER = "글감과 함께 나의 일상을 기록해보세요!"
RESUME_POPUP = re.compile("작성 중인 글|이어서 작성")
LOGIN_COOKIES = frozenset({"NID_AUT", "NID_SES"})
ENTRY_TIMEOUT_SECONDS = 20
POPUP_SETTLE_SECONDS = 3
POLL_SECONDS = 0.5
NAVIGATION_RETRIES = 1


class Entry(StrEnum):
    READY = "ready"
    LOGIN = "login"
    RESUME = "resume"
    UNKNOWN = "unknown"


def editor_url(blog_id: str, category_no: int | None = None) -> str:
    base = f"{NAVER_BLOG}/{blog_id}/postwrite"
    return base if category_no is None else f"{base}?categoryNo={category_no}"


def classify_entry(url: str, *, blog_id: str, title_placeholder: bool, resume_popup: bool) -> Entry:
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
MONTHS_BACK = 3


def read_resume_text(page: Page) -> str | None:
    texts = page.locator(RESUME_TEXT).filter(visible=True)
    return texts.first.inner_text() if texts.count() == 1 else None


def parse_resume_time(text: str, now: datetime) -> datetime | None:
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
