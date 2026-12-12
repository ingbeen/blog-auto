import random
import re
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import BrowserContext, Dialog, Frame, Locator, Page, Response, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from blog_auto.agent.failures import FailureKind
from blog_auto.browser import chrome
from blog_auto.clock import KST
from blog_auto.commenter.flow import (
    BuddyResult,
    CommentDriver,
    Commenter,
    CommentStop,
    CommentsView,
    LikeView,
    Posted,
    PostView,
)
from blog_auto.commenter.theme import ThemePost, parse_theme_list
from blog_auto.config import Settings
from blog_auto.publisher.guard import (
    BUDDY_ADD_FORM,
    BUDDY_APPLY_FORM,
    BUDDY_MESSAGE,
    BUDDY_MUTUAL_RADIO,
    COMMENT_BOX_ID,
    COMMENT_SUBMIT,
    COMMENT_SUBMIT_LABEL,
    MY_LIKE,
    PublishGuardError,
    like_state,
    mutual_choice_closed,
    safe_buddy_next,
    safe_choose_mutual,
    safe_open_buddy_popup,
    safe_open_comment_box,
    safe_press_like,
    safe_submit_buddy,
    safe_submit_comment,
)
from blog_auto.publisher.session import logged_in
from blog_auto.style.extract import (
    BLOG_ID,
    EXTRACT_JS,
    RSS_URL,
    component_from_raw,
    is_read_host,
    parse_rss,
)
from blog_auto.text import one_line

DESKTOP_POST_URL = "https://blog.naver.com/{blog_id}/{log_no}"
BLOG_PAGE_PREFIX = "https://blog.naver.com/"
MAIN_FRAME = "mainFrame"
PAGE_SETTLE_SECONDS = 3
FRAME_SETTLE_SECONDS = 2
COMMENT_BUTTON = "#Comi{log_no}"
COMMENT_BOX = '[id^="naverComment_"][id$="_{log_no}"]'
WRITE_WRAP = ".u_cbox_write_wrap"
LOGGED_IN_BOX = ".u_cbox_write_box.u_cbox_type_logged_in"
COMMENT_INPUT = '.u_cbox_text[contenteditable="true"]'
COUNTER = ".u_cbox_count_num"
SECRET_CHECK = "input.u_cbox_secret_check"
LIKE_AREA = "#area_sympathy{log_no}"
CAPTCHA_FRAME = "#captchalayeredframe"
BOX_TIMEOUT_MS = 10000
POSTED_TIMEOUT_SECONDS = 12
LIKE_TIMEOUT_SECONDS = 5
POLL_SECONDS = 0.5
PAUSE_SECONDS = (1.5, 3.5)
SCROLL_PAUSE_SECONDS = (2.0, 6.0)
SCROLL_PIXELS = (250, 700)
SCROLL_EDGE_PIXELS = 10
SCROLL_TOP_ROUNDING_PIXELS = 1
SCROLL_BACK_TO_RATIO = (0.35, 0.5)
SCROLL_POSITION_JS = (
    "() => { const s = document.scrollingElement; return [s.scrollTop, s.scrollHeight - s.clientHeight]; }"
)
ACTIVE_ID_JS = "() => document.activeElement ? document.activeElement.id : null"
FOCUSED_JS = "() => { const a = document.activeElement; return a ? a.id || a.tagName.toLowerCase() : null; }"
FOCUS_TRY_JS = "(el) => { el.focus(); return document.activeElement === el; }"
VIEWPORT_JS = "() => [window.innerWidth, window.innerHeight]"
RSS_NOT_FOUND = 404
COMMENT_COUNT = re.compile(r"댓글 ?(\d+)(?: |$)")
NO_COMMENTS_YET = re.compile(r"댓글 ?쓰기(?: |$)")
COMMENTS_JS = """
(box) => Array.from(box.querySelectorAll('li.u_cbox_comment')).map((li) => ({
  mine: (li.getAttribute('data-info') || '').includes('mine:true'),
  contents: ((li.querySelector('.u_cbox_contents') || {}).innerText || '').replace(/\\s+/g, ' ').trim(),
}))
"""
ADMIN_HOST = "admin.blog.naver.com"
ADMIN_COMMENTS_URL = (
    "https://admin.blog.naver.com/AdminNaverCommentManageView.naver?blogId={blog_id}&paging.currentPage={page}"
)
ADMIN_PAGE_PARAM = "paging.currentPage"
ADMIN_TABLE = "tbody#tableListById"
ADMIN_PAGER_LINKS = ".paginate a"
ADMIN_PAGES_MAX = 10
POST_COMMENT_KIND = "201"
ADMIN_KEY = re.compile(r"\d+_(\d+)_\d+\|([^|]*)\|\d+")
ADMIN_TIME = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})\.\s*(\d{2}):(\d{2})")
ADMIN_ROWS_JS = """
(body) => Array.from(body.querySelectorAll(':scope > tr')).map((tr) => {
  const keys = tr.querySelectorAll('input[name="commentKey"]');
  const lines = tr.querySelectorAll('p.desc1');
  return {
    key: keys.length === 1 ? keys[0].value : null,
    time: lines.length ? lines[lines.length - 1].textContent : null,
  };
})
"""
LINK_HREFS_JS = "(links) => links.map((link) => link.href)"
THEME_URL = "https://section.blog.naver.com/ThemePost.naver?directoryNo=0&activeDirectorySeq=0&currentPage={page}"
THEME_HOST = "section.blog.naver.com"
THEME_LIST_PATH = "/ajax/DirectoryPostList.naver"
THEME_PAGE_PARAM = "pageNo"
THEME_LIST_TIMEOUT_SECONDS = 20
BUDDY_BUTTONS = ("a._addBuddyPop", "a._buddy_popup_btn")
BUDDY_ADD_TITLE = "네이버 :: 이웃추가"
BUDDY_DONE_TITLE = "네이버 :: 이웃추가 완료"
BUDDY_DONE_TEXT = "서로이웃을 신청하였습니다"
BUDDY_PENDING_DIALOG = "alert: 서로이웃 신청 진행중입니다."
BUDDY_SPAM_DIALOG = "alert: 블로그 주인이 설정한 스팸 차단에 의해 서로이웃 신청을 할 수 없습니다."
BUDDY_FULL_DIALOG = (
    "alert: 죄송합니다. {blog_id}님은 이웃수 5000명 초과로 서로이웃을 더 맺을 수 없습니다. 이웃으로 신청해주세요."
)
BUDDY_SETTINGS_FORM = 'form[name="buddyOrDelFrm"]'
BUDDY_WINDOW_FORMS = f"{BUDDY_ADD_FORM}, {BUDDY_SETTINGS_FORM}"
BUDDY_MESSAGE_ID = "message"
BUDDY_WINDOW_TIMEOUT_MS = 10000
BUDDY_STEP_TIMEOUT_SECONDS = 10
BuddyWindow = Literal["ADD", "NOT_ACCEPTING", "UNKNOWN"]


@dataclass(frozen=True)
class AdminRow:
    kind: str
    writer: str
    at: datetime


def admin_row(raw: Mapping[str, Any]) -> AdminRow:
    key, when = raw.get("key"), raw.get("time")
    key_match = ADMIN_KEY.fullmatch(key) if isinstance(key, str) else None
    time_match = ADMIN_TIME.search(when) if isinstance(when, str) else None
    if key_match is None or time_match is None:
        raise RuntimeError(
            f"관리 화면의 댓글 행을 읽지 못했습니다 (체크박스 값 {key!r} · 날짜 {when!r}) — 화면이 바뀌었을 수 있습니다"
        )
    year, month, day, hour, minute = (int(part) for part in time_match.groups())
    return AdminRow(
        kind=key_match.group(1),
        writer=key_match.group(2),
        at=datetime(year, month, day, hour, minute, tzinfo=KST),
    )


def commenters_from_rows(rows: Sequence[AdminRow], *, owner: str, since: datetime) -> list[Commenter]:
    for newer, older in pairwise(rows):
        if older.at > newer.at:
            raise RuntimeError(
                f"관리 화면의 댓글이 최신순이 아닙니다 ({newer.at:%Y-%m-%d %H:%M} 다음에 {older.at:%Y-%m-%d %H:%M})"
                " — 화면이 바뀌었을 수 있어 답방 대상을 고르지 않았습니다"
            )
    commenters: dict[str, Commenter] = {}
    for row in rows:
        if row.at < since:
            break
        if row.kind != POST_COMMENT_KIND or row.writer == owner or row.writer in commenters:
            continue
        if not BLOG_ID.match(row.writer):
            raise RuntimeError(
                f"관리 화면의 댓글 작성자 ID 「{row.writer}」를 블로그 ID 로 읽을 수 없습니다"
                " — 화면이 바뀌었을 수 있습니다"
            )
        commenters[row.writer] = Commenter(blog_id=row.writer, commented_at=row.at)
    return list(commenters.values())


def comment_count(label: str) -> int | None:
    text = " ".join(label.split())
    if match := COMMENT_COUNT.match(text):
        return int(match.group(1))
    return 0 if NO_COMMENTS_YET.match(text) else None


def read_comment_count(frame: Frame, log_no: str) -> int | None:
    button = frame.locator(COMMENT_BUTTON.format(log_no=log_no))
    return comment_count(button.inner_text()) if button.count() == 1 else None


def buddy_label(frame: Frame) -> str | None:
    for selector in BUDDY_BUTTONS:
        buttons = frame.locator(selector).filter(visible=True)
        count = buttons.count()
        if count == 1:
            return " ".join(buttons.inner_text().split())
        if count > 1:
            return None
    return None


def buddy_window_state(popup: Page) -> tuple[BuddyWindow, str]:
    title = popup.title()
    forms = popup.locator(BUDDY_ADD_FORM).count()
    radios = popup.locator(BUDDY_ADD_FORM).locator(BUDDY_MUTUAL_RADIO)
    seen = (
        f"창 제목 「{title}」 · 이웃추가 양식 {forms}개 · 서로이웃 설정 양식"
        f" {popup.locator(BUDDY_SETTINGS_FORM).count()}개 · 「서로이웃」 선택지 {radios.count()}개"
    )
    if title != BUDDY_ADD_TITLE or forms != 1 or radios.count() != 1:
        return "UNKNOWN", seen
    return ("NOT_ACCEPTING" if mutual_choice_closed(radios) else "ADD"), seen


def require_write_box_ready(box: Locator, field: Locator, *, wait_ms: int) -> None:
    if wait_ms <= 0:
        raise ValueError(f"wait_ms 는 1 이상이어야 합니다 (0 은 끝없이 기다림): {wait_ms}")
    problems = []
    box_id = box.get_attribute("id") or ""
    if not COMMENT_BOX_ID.fullmatch(box_id):
        problems.append(f"댓글 상자 id 가 「{box_id}」")
    if not field.get_attribute("id"):
        problems.append("입력칸에 id 가 없음")
    submits = box.locator(COMMENT_SUBMIT).filter(visible=True)
    with suppress(PlaywrightTimeoutError):
        submits.first.wait_for(state="visible", timeout=wait_ms)
    if submits.count() != 1:
        problems.append(f"보이는 「{COMMENT_SUBMIT_LABEL}」 버튼이 {submits.count()}개")
    elif (label := " ".join(submits.inner_text().split())) != COMMENT_SUBMIT_LABEL:
        problems.append(f"「{COMMENT_SUBMIT_LABEL}」 자리의 버튼 글자가 「{label}」")
    secret = box.locator(SECRET_CHECK)
    if secret.count() != 1 or secret.is_checked():
        problems.append("비밀댓글 체크가 1개가 아니거나 켜져 있음")
    if box.locator(COUNTER).count() == 0:
        problems.append("글자 수 표시가 없음")
    if not field.evaluate(FOCUS_TRY_JS):
        problems.append("입력칸에 포커스가 가지 않음")
    if problems:
        raise RuntimeError(
            "댓글 쓰기 상자가 등록할 수 있는 상태가 아니라 AI 를 부르지 않았습니다 — " + " · ".join(problems)
        )


def post_text(data: Mapping[str, Any]) -> tuple[str, str, bool]:
    title = " ".join(str(data.get("title") or "").split())
    lines = [line.text for raw in data.get("components") or [] for line in component_from_raw(raw).lines if line.text]
    return title, "\n".join(lines), data.get("containerCount") == 1


def back_up_target(target: float | None, top: float, start: float, end: float, rng: random.Random) -> float | None:
    if target is not None:
        return None if top < max(target, SCROLL_EDGE_PIXELS) + SCROLL_TOP_ROUNDING_PIXELS else target
    if top < end - SCROLL_EDGE_PIXELS:
        return None
    back_to = start + (end - start) * rng.uniform(*SCROLL_BACK_TO_RATIO)
    return back_to if back_to < top - SCROLL_EDGE_PIXELS else None


def wheel_delta(target: float | None, top: float, pixels: int) -> float:
    return pixels if target is None else -min(pixels, top - target)


class ChromeCommentDriver:
    def __init__(self, context: BrowserContext, settings: Settings, rng: random.Random) -> None:
        self._context = context
        self._settings = settings
        self._rng = rng
        self._page: Page | None = None
        self._frame: Frame | None = None
        self._log_no: str | None = None
        self._blog_id: str | None = None
        self._dialogs: list[str] = []

    def recent_commenters(self, blog_id: str, since: datetime) -> list[Commenter]:
        page = self._tab()
        rows: list[AdminRow] = []
        for number in range(1, ADMIN_PAGES_MAX + 1):
            page.goto(ADMIN_COMMENTS_URL.format(blog_id=blog_id, page=number), wait_until="load")
            if urlparse(page.url).hostname != ADMIN_HOST:
                raise CommentStop(FailureKind.AUTH, self._not_blog(page))
            table = page.locator(ADMIN_TABLE)
            if table.count() != 1:
                raise RuntimeError(
                    f"관리 화면 {number}쪽에서 댓글 표를 {table.count()}개 찾았습니다 — 화면이 바뀌었을 수 있습니다"
                )
            found = [admin_row(raw) for raw in table.evaluate(ADMIN_ROWS_JS)]
            rows += found
            if not found or found[-1].at < since or not self._has_admin_page(page, number + 1):
                break
        return commenters_from_rows(rows, owner=blog_id, since=since)

    @staticmethod
    def _has_admin_page(page: Page, number: int) -> bool:
        hrefs: list[str] = page.locator(ADMIN_PAGER_LINKS).evaluate_all(LINK_HREFS_JS)
        return any(parse_qs(urlparse(href).query).get(ADMIN_PAGE_PARAM) == [str(number)] for href in hrefs)

    def theme_posts(self, page: int) -> list[ThemePost]:
        tab = self._tab()
        listed: list[Response] = []

        def keep(response: Response) -> None:
            parsed = urlparse(response.url)
            if parsed.path == THEME_LIST_PATH and parse_qs(parsed.query).get(THEME_PAGE_PARAM) == [str(page)]:
                listed.append(response)

        tab.on("response", keep)
        try:
            tab.goto(THEME_URL.format(page=page), wait_until="load")
            if urlparse(tab.url).hostname != THEME_HOST:
                raise CommentStop(FailureKind.AUTH, self._not_blog(tab))
            deadline = time.monotonic() + THEME_LIST_TIMEOUT_SECONDS
            while not listed and time.monotonic() < deadline:
                tab.wait_for_timeout(POLL_SECONDS * 1000)
        finally:
            tab.remove_listener("response", keep)
        if not listed:
            raise RuntimeError(
                f"주제별 보기 {page}쪽을 열었지만 목록 응답이 {THEME_LIST_TIMEOUT_SECONDS}초 안에 오지 않았습니다"
                " — 화면이 바뀌었을 수 있습니다"
            )
        if not listed[0].ok:
            raise RuntimeError(f"주제별 보기 {page}쪽 목록 응답이 {listed[0].status} 입니다")
        return parse_theme_list(listed[0].text())

    def latest_log_no(self, blog_id: str) -> str | None:
        page = self._tab()
        response = page.goto(RSS_URL.format(blog_id=blog_id), wait_until="load")
        if not is_read_host(page.url):
            raise CommentStop(FailureKind.AUTH, self._not_blog(page))
        if response is not None and response.status == RSS_NOT_FOUND:
            return None
        if response is None or not response.ok:
            status = None if response is None else response.status
            raise RuntimeError(f"RSS 를 받지 못했습니다 (상태 {status})")
        refs = parse_rss(response.text(), blog_id)
        if not refs:
            raise RuntimeError(
                "RSS 는 받았는데 이 블로그의 글을 하나도 읽지 못했습니다"
                " — 글이 없는 블로그이거나 RSS 형식이 바뀌었을 수 있습니다"
            )
        return refs[0].log_no

    def open_post(self, blog_id: str, log_no: str, *, shots_dir: Path) -> PostView:
        page = self._tab()
        self._dialogs.clear()
        self._frame, self._log_no, self._blog_id = None, None, None
        page.goto(DESKTOP_POST_URL.format(blog_id=blog_id, log_no=log_no), wait_until="load")
        time.sleep(PAGE_SETTLE_SECONDS)
        if not (page.url or "").startswith(BLOG_PAGE_PREFIX):
            raise CommentStop(FailureKind.AUTH, self._not_blog(page))
        if not logged_in(self._context):
            raise CommentStop(
                FailureKind.AUTH,
                "네이버 로그인 쿠키가 없습니다 — 로그인이 풀렸습니다. 아무것도 누르지 않았습니다"
                " → uv run blog chrome login",
            )
        frame = page.frame(name=MAIN_FRAME)
        if frame is None:
            raise RuntimeError("글 프레임(mainFrame)이 없습니다 — 글 주소가 아니거나 화면이 바뀌었습니다")
        frame.wait_for_load_state("load")
        time.sleep(FRAME_SETTLE_SECONDS)
        self._frame, self._log_no, self._blog_id = frame, log_no, blog_id
        title, body, readable = post_text(frame.evaluate(EXTRACT_JS))
        shots_dir.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=shots_dir / "post.png")
        return PostView(
            title=title,
            body=body,
            readable=readable,
            like=self._like_view(frame, log_no),
            comment_count=read_comment_count(frame, log_no),
            buddy_label=buddy_label(frame),
        )

    def dwell(self, seconds: float) -> None:
        page = self._tab()
        frame, _ = self._current()
        width, height = page.evaluate(VIEWPORT_JS)
        page.mouse.move(width / 2, height / 2)
        start, _ = frame.evaluate(SCROLL_POSITION_JS)
        target: float | None = None
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            top, end = frame.evaluate(SCROLL_POSITION_JS)
            target = back_up_target(target, top, start, end, self._rng)
            page.mouse.wheel(0, wheel_delta(target, top, self._rng.randint(*SCROLL_PIXELS)))
            time.sleep(min(left, self._rng.uniform(*SCROLL_PAUSE_SECONDS)))

    def open_comments(self) -> CommentsView:
        frame, log_no = self._current()
        box = frame.locator(COMMENT_BOX.format(log_no=log_no))
        button = frame.locator(COMMENT_BUTTON.format(log_no=log_no))
        if button.count() != 1:
            raise RuntimeError(f"「댓글」 버튼이 {button.count()}개 — 댓글을 막은 글이거나 화면이 바뀌었을 수 있습니다")
        expected = comment_count(button.inner_text())
        if expected is None:
            raise RuntimeError("「댓글」 버튼에서 댓글 수를 읽지 못했습니다 — 화면이 바뀌었을 수 있습니다")
        if box.locator(WRITE_WRAP).filter(visible=True).count() == 0:
            button.scroll_into_view_if_needed()
            self._pause()
            self._guarded(lambda: safe_open_comment_box(button, self._settings.publisher))
            try:
                box.locator(WRITE_WRAP).first.wait_for(state="visible", timeout=BOX_TIMEOUT_MS)
            except PlaywrightTimeoutError as exc:
                raise RuntimeError(
                    "「댓글」을 눌러도 쓰기 상자가 뜨지 않았습니다 — 화면이 바뀌었을 수 있습니다"
                ) from exc
        if box.count() != 1:
            raise RuntimeError(f"댓글 상자가 {box.count()}개 — 정확히 1개일 때만 씁니다")
        if box.locator(LOGGED_IN_BOX).count() != 1:
            raise RuntimeError(
                "댓글 쓰기 상자에 로그인 표시가 없습니다 (로그인 쿠키는 있음)"
                " — 이웃만 댓글을 받는 글이거나 화면이 바뀌었을 수 있습니다"
            )
        if box.locator(COMMENT_INPUT).count() != 1:
            raise RuntimeError("댓글 입력칸을 찾지 못했습니다 — 댓글을 막은 글이거나 화면이 바뀌었을 수 있습니다")
        if self._dialogs:
            raise RuntimeError(f"확인창이 떴습니다: {self._dialogs} — AI 를 부르지 않았습니다")
        require_write_box_ready(box, box.locator(COMMENT_INPUT), wait_ms=BOX_TIMEOUT_MS)
        return CommentsView(mine=any(item["mine"] for item in self._loaded_comments(box, expected)))

    def _loaded_comments(self, box: Locator, expected: int) -> list[dict[str, Any]]:
        deadline = time.monotonic() + BOX_TIMEOUT_MS / 1000
        while True:
            items: list[dict[str, Any]] = box.evaluate(COMMENTS_JS)
            if items or expected == 0:
                return items
            if time.monotonic() >= deadline:
                raise RuntimeError(f"댓글 {expected}개가 있다는데 목록이 뜨지 않았습니다 — 화면이 바뀌었을 수 있습니다")
            time.sleep(POLL_SECONDS)

    def post_comment(
        self,
        text: str,
        *,
        shots_dir: Path,
        before_click: Callable[[], None],
        after_posted: Callable[[], None],
    ) -> Posted:
        frame, log_no = self._current()
        page = self._tab()
        box = frame.locator(COMMENT_BOX.format(log_no=log_no))
        field = box.locator(COMMENT_INPUT)
        if box.count() != 1 or field.count() != 1:
            raise RuntimeError(f"댓글 상자 {box.count()}개 · 입력칸 {field.count()}개 — 정확히 1개일 때만 씁니다")
        field.scroll_into_view_if_needed()
        self._pause()
        field.focus()
        field_id = field.get_attribute("id")
        if not field_id or frame.evaluate(ACTIVE_ID_JS) != field_id:
            raise RuntimeError("포커스가 댓글 입력칸이 아니라 치지 않았습니다")
        self._type_into(page, frame, field_id, text, "댓글 입력칸")
        problems = self._before_submit(frame, box, field, field_id, text)
        shots_dir.mkdir(parents=True, exist_ok=True)
        box.locator(WRITE_WRAP).first.screenshot(path=shots_dir / "before-submit.png")
        if problems:
            raise RuntimeError("「등록」을 누르지 않았습니다 — " + " · ".join(problems))
        self._pause()
        if problems := self._before_submit(frame, box, field, field_id, text):
            raise RuntimeError("「등록」을 누르지 않았습니다 — 누르기 직전 다시 보니 " + " · ".join(problems))
        before_click()
        self._guarded(lambda: safe_submit_comment(box))
        self._wait_posted(frame, text)
        after_posted()
        box.screenshot(path=shots_dir / "after-submit.png")
        self._pause()
        liked = self._like(frame, log_no, shots_dir)
        if self._dialogs:
            raise CommentStop(FailureKind.OTHER, f"「등록」 뒤 확인창이 떴습니다: {self._dialogs}")
        return Posted(liked=liked)

    def request_buddy(
        self,
        message: str,
        *,
        shots_dir: Path,
        before_click: Callable[[], None],
    ) -> BuddyResult:
        frame, _ = self._current()
        blog_id = self._blog_id
        if blog_id is None:
            raise RuntimeError("내부 불변조건 위반: 연 글의 블로그 ID 없이 서로이웃 신청을 시작함 (blog_id=None)")
        button = _visible_buddy_button(frame)
        button.scroll_into_view_if_needed()
        self._pause()
        dialogs: list[str] = []

        def keep(dialog: Dialog) -> None:
            dialogs.append(f"{dialog.type}: {dialog.message}")
            if dialog.page is not self._page:
                dialog.dismiss()

        self._context.on("dialog", keep)
        try:
            if self._dialogs:
                return BuddyResult(
                    "UNKNOWN", f"신청 창을 열기 전 글 화면에 확인창 {self._dialogs} — 신청 창을 열지 않았습니다"
                )
            return self._open_and_request(button, dialogs, blog_id, message, shots_dir, before_click)
        finally:
            self._context.remove_listener("dialog", keep)

    def _open_and_request(
        self,
        button: Locator,
        dialogs: list[str],
        blog_id: str,
        message: str,
        shots_dir: Path,
        before_click: Callable[[], None],
    ) -> BuddyResult:
        seen = len(self._dialogs)
        try:
            with self._context.expect_page(timeout=BUDDY_WINDOW_TIMEOUT_MS) as info:
                self._guarded(lambda: safe_open_buddy_popup(button))
        except PlaywrightTimeoutError:
            if len(self._dialogs) > seen:
                return BuddyResult(
                    "UNKNOWN",
                    f"「이웃추가」 뒤 신청 창 대신 글 화면에 확인창 {self._dialogs[seen:]} — 신청은 보내지 않았습니다",
                )
            raise
        popup = info.value
        shots_dir.mkdir(parents=True, exist_ok=True)
        try:
            return self._request_in(popup, dialogs, blog_id, message, shots_dir, before_click)
        finally:
            if not popup.is_closed():
                popup.close()

    def _request_in(
        self,
        popup: Page,
        dialogs: list[str],
        blog_id: str,
        message: str,
        shots_dir: Path,
        before_click: Callable[[], None],
    ) -> BuddyResult:
        try:
            popup.wait_for_load_state("load")
        except PlaywrightError:
            if not dialogs:
                raise
        _wait_in_window(popup, dialogs, lambda: popup.locator(BUDDY_WINDOW_FORMS).count() > 0)
        if dialogs:
            return BuddyResult("UNKNOWN", f"신청 창을 연 뒤 확인창 {dialogs} — 아무것도 누르지 않았습니다")
        popup.wait_for_load_state("load")
        state, seen = buddy_window_state(popup)
        popup.screenshot(path=shots_dir / "buddy-window.png")
        if state == "NOT_ACCEPTING":
            return BuddyResult("NOT_ACCEPTING", "서로이웃 신청을 받지 않는 블로거입니다")
        if state == "UNKNOWN":
            return BuddyResult("UNKNOWN", f"신청 창이 예상한 화면과 달라 누르지 않았습니다 — {seen}")
        self._pause()
        self._guarded(lambda: safe_choose_mutual(popup))
        self._pause()
        self._guarded(lambda: safe_buddy_next(popup))
        form_ready = _wait_in_window(popup, dialogs, lambda: popup.locator(BUDDY_APPLY_FORM).count() == 1)
        if (refused := refused_before_send(dialogs, blog_id)) is not None:
            return refused
        if dialogs or not form_ready:
            shown = f"확인창 {dialogs}" if dialogs else f"{BUDDY_STEP_TIMEOUT_SECONDS}초 안에 신청 양식이 뜨지 않음"
            return BuddyResult("UNKNOWN", f"첫 「다음」 뒤 {shown} — 신청은 보내지 않았습니다")
        self._type_message(popup, message)
        popup.screenshot(path=shots_dir / "buddy-before.png")
        if (stopped := _before_last_next(popup, dialogs, blog_id, message)) is not None:
            return stopped
        self._pause()
        if (stopped := _before_last_next(popup, dialogs, blog_id, message)) is not None:
            return stopped
        before_click()
        self._guarded(lambda: safe_submit_buddy(popup, message))
        done = _wait_in_window(popup, dialogs, lambda: _request_done(popup))
        if (ended := dialogs_after_last_next(dialogs)) is not None:
            return ended
        if not done:
            raise RuntimeError(
                f"마지막 「다음」 뒤 {BUDDY_STEP_TIMEOUT_SECONDS}초 안에 완료 문구가 보이지 않았습니다"
                " — 신청됐을 수 있습니다"
            )
        popup.screenshot(path=shots_dir / "buddy-done.png")
        return BuddyResult("REQUESTED")

    def _type_message(self, popup: Page, message: str) -> None:
        field = popup.locator(BUDDY_APPLY_FORM).locator(BUDDY_MESSAGE)
        if field.count() != 1:
            raise RuntimeError(f"신청 메시지 칸이 {field.count()}개 — 정확히 1개일 때만 씁니다")
        self._pause()
        field.focus()
        if popup.evaluate(ACTIVE_ID_JS) != BUDDY_MESSAGE_ID:
            raise RuntimeError("포커스가 신청 메시지 칸이 아니라 치지 않았습니다")
        self._type_into(popup, popup, BUDDY_MESSAGE_ID, message, "신청 메시지 칸")

    def _type_into(self, page: Page, scope: Page | Frame, field_id: str, text: str, field_name: str) -> None:
        config = self._settings.comment
        for char in text:
            if (focused := scope.evaluate(FOCUSED_JS)) != field_id:
                raise RuntimeError(f"치는 도중 포커스가 {field_name}을 벗어나 멈췄습니다 (지금 포커스: {focused!r})")
            page.keyboard.type(char)
            time.sleep(self._rng.randint(config.typing_ms_min, config.typing_ms_max) / 1000)
        time.sleep(1)

    def _before_submit(self, frame: Frame, box: Locator, field: Locator, field_id: str, text: str) -> list[str]:
        problems = []
        typed = " ".join(field.inner_text().split())
        if typed != text:
            problems.append(f"입력칸 글자가 댓글과 다릅니다 ({typed!r})")
        counter = box.locator(COUNTER).first.inner_text().strip()
        if counter != str(len(text)):
            problems.append(f"글자 수 표시가 {counter} 라 댓글 길이 {len(text)} 와 다릅니다")
        secret = box.locator(SECRET_CHECK)
        if secret.count() != 1 or secret.is_checked():
            problems.append("비밀댓글 체크가 1개가 아니거나 켜져 있습니다")
        if frame.evaluate(ACTIVE_ID_JS) != field_id:
            problems.append("포커스가 입력칸을 벗어났습니다")
        if self._dialogs:
            problems.append(f"확인창이 떴습니다: {self._dialogs}")
        return problems

    def _wait_posted(self, frame: Frame, text: str) -> None:
        deadline = time.monotonic() + POSTED_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if self._dialogs:
                raise CommentStop(FailureKind.OTHER, f"「등록」 뒤 확인창이 떴습니다: {self._dialogs}")
            if frame.locator(CAPTCHA_FRAME).is_visible():
                raise CommentStop(FailureKind.AUTH, "「등록」 뒤 자동등록방지(캡차)가 떴습니다 — 사람이 확인하세요")
            box = frame.locator(COMMENT_BOX.format(log_no=self._log_no))
            if any(item["mine"] and item["contents"] == text for item in box.evaluate(COMMENTS_JS)):
                return
            time.sleep(POLL_SECONDS)
        raise RuntimeError(
            f"「등록」 뒤 {POSTED_TIMEOUT_SECONDS}초 안에 내 댓글이 보이지 않았습니다 — 등록됐을 수 있습니다"
        )

    def _like(self, frame: Frame, log_no: str, shots_dir: Path) -> bool:
        area = frame.locator(LIKE_AREA.format(log_no=log_no))
        area.scroll_into_view_if_needed()
        self._pause()
        self._guarded(lambda: safe_press_like(area))
        deadline = time.monotonic() + LIKE_TIMEOUT_SECONDS
        liked = False
        while time.monotonic() < deadline and not liked:
            time.sleep(POLL_SECONDS)
            liked = like_state(area.locator(MY_LIKE)) == "on"
        area.screenshot(path=shots_dir / "like.png")
        return liked

    def _like_view(self, frame: Frame, log_no: str) -> LikeView:
        area = frame.locator(LIKE_AREA.format(log_no=log_no))
        if area.count() == 0:
            return "none" if frame.locator(COMMENT_BUTTON.format(log_no=log_no)).count() == 1 else "unknown"
        button = area.locator(MY_LIKE)
        return like_state(button) if button.count() == 1 else "unknown"

    def _guarded(self, click: Callable[[], None]) -> None:
        try:
            click()
        except PublishGuardError as exc:
            raise CommentStop(FailureKind.AUTH, f"가드가 누르지 않았습니다 — {exc}") from exc

    def _current(self) -> tuple[Frame, str]:
        if self._frame is None or self._log_no is None:
            raise RuntimeError(
                f"내부 불변조건 위반: 글을 열기 전에 글 화면을 다룸 (frame 없음={self._frame is None},"
                f" log_no={self._log_no!r})"
            )
        return self._frame, self._log_no

    def _tab(self) -> Page:
        if self._page is None or self._page.is_closed():
            self._page = self._context.new_page()
            self._page.on("dialog", self._on_dialog)
        return self._page

    def _on_dialog(self, dialog: Dialog) -> None:
        self._dialogs.append(f"{dialog.type}: {dialog.message}")
        dialog.dismiss()

    def _pause(self) -> None:
        time.sleep(self._rng.uniform(*PAUSE_SECONDS))

    @staticmethod
    def _not_blog(page: Page) -> str:
        return (
            f"블로그가 아닌 화면({page.url})으로 넘어가 멈췄습니다 — 로그인 · 보안 확인일 수 있습니다."
            " 아무것도 누르지 않았습니다 → uv run blog chrome login"
        )


def _visible_buddy_button(frame: Frame) -> Locator:
    for selector in BUDDY_BUTTONS:
        buttons = frame.locator(selector).filter(visible=True)
        if buttons.count() > 0:
            return buttons
    return frame.locator(BUDDY_BUTTONS[0]).filter(visible=True)


def refused_before_send(dialogs: list[str], blog_id: str) -> BuddyResult | None:
    if dialogs == [BUDDY_PENDING_DIALOG]:
        return BuddyResult("PENDING", "이미 서로이웃을 신청해 둔 블로거입니다")
    if dialogs == [BUDDY_FULL_DIALOG.format(blog_id=blog_id)]:
        return BuddyResult("BUDDIES_FULL", "이웃이 5000명을 넘어 서로이웃을 더 맺을 수 없는 블로거입니다")
    return None


def _before_last_next(popup: Page, dialogs: list[str], blog_id: str, message: str) -> BuddyResult | None:
    if (refused := refused_before_send(dialogs, blog_id)) is not None:
        return refused
    if dialogs:
        return BuddyResult("UNKNOWN", f"마지막 「다음」 전 확인창 {dialogs} — 신청은 보내지 않았습니다")
    field = popup.locator(BUDDY_APPLY_FORM).locator(BUDDY_MESSAGE)
    if field.count() != 1:
        raise RuntimeError(f"신청 메시지 칸이 {field.count()}개 — 마지막 「다음」을 누르지 않았습니다")
    typed = one_line(field.input_value())
    if typed != message:
        raise RuntimeError(f"메시지 칸 글자가 메시지와 달라 마지막 「다음」을 누르지 않았습니다 ({typed!r})")
    return None


def dialogs_after_last_next(dialogs: list[str]) -> BuddyResult | None:
    if dialogs == [BUDDY_SPAM_DIALOG]:
        return BuddyResult("SPAM_BLOCKED", "블로그 주인이 스팸 차단을 설정해 서로이웃 신청을 할 수 없는 블로거입니다")
    if dialogs:
        return BuddyResult("UNKNOWN", f"마지막 「다음」 뒤 확인창 {dialogs} — 신청됐는지 모릅니다")
    return None


def _request_done(popup: Page) -> bool:
    return popup.title() == BUDDY_DONE_TITLE or BUDDY_DONE_TEXT in popup.locator("body").inner_text()


def _wait_in_window(popup: Page, dialogs: list[str], ready: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + BUDDY_STEP_TIMEOUT_SECONDS
    while time.monotonic() < deadline and not dialogs and not popup.is_closed():
        try:
            if ready():
                return True
            popup.wait_for_timeout(POLL_SECONDS * 1000)
        except PlaywrightError:
            if popup.is_closed():
                return False
            time.sleep(POLL_SECONDS)
    return False


@contextmanager
def chrome_comment_driver(settings: Settings) -> Iterator[CommentDriver]:
    with sync_playwright() as playwright, chrome.chrome_session(playwright, settings.browser) as browser:
        yield ChromeCommentDriver(browser.contexts[0], settings, random.Random())
