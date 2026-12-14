import math
import random
import sqlite3
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import chain
from pathlib import Path
from typing import Literal, Protocol

from playwright.sync_api import Error as PlaywrightError

from blog_auto.agent.billing_guard import BillingGuardError
from blog_auto.agent.calls import AgentStepError, StepCaller
from blog_auto.agent.failures import FailureKind
from blog_auto.browser.chrome import ChromeError
from blog_auto.clock import iso, now_kst
from blog_auto.commenter.drafting import (
    PostText,
    body_chars,
    draft_comment,
    load_buddy_message_rules,
    load_comment_rules,
)
from blog_auto.commenter.targets import Source, Target, reply_target, theme_target
from blog_auto.commenter.theme import ThemePost, theme_candidates
from blog_auto.config import CommentConfig, Settings
from blog_auto.db import buddies as buddy_db
from blog_auto.db import comments as comment_db
from blog_auto.gates.banned import Rule
from blog_auto.models import CommentSkipReason
from blog_auto.runlog import RunLog

Result = Literal["COMMENTED", "SKIPPED", "FAILED", "STOPPED"]
LikeView = Literal["none", "on", "off", "unknown"]
BuddyState = Literal["REQUESTED", "NOT_ACCEPTING", "PENDING", "SPAM_BLOCKED", "BUDDIES_FULL", "UNKNOWN", "FAILED"]
BUDDY_LABELS: dict[BuddyState, str] = {
    "REQUESTED": "서로이웃 신청",
    "NOT_ACCEPTING": "서로이웃 받지 않음",
    "PENDING": "이미 신청 중",
    "SPAM_BLOCKED": "스팸 차단",
    "BUDDIES_FULL": "상대 이웃 수 초과",
    "UNKNOWN": "처음 보는 신청 창",
    "FAILED": "신청 실패",
}
SkipKind = Literal[
    "no_latest",
    "clicked_before",
    "mine",
    "no_like",
    "liked",
    "crowded",
    "short",
    "ai_heavy",
    "ai_thin",
    "checks_failed",
    "mutual",
    "neighbor",
    "buddy_unknown",
]
SKIP_LABELS: dict[SkipKind, str] = {
    "no_latest": "최신 글 없음",
    "clicked_before": "댓글 기록",
    "mine": "내 댓글 있음",
    "no_like": "공감 버튼 없음",
    "liked": "이미 공감",
    "crowded": "댓글 많음",
    "short": "본문 짧음",
    "ai_heavy": "무거운 글(AI)",
    "ai_thin": "본문 적음(AI)",
    "checks_failed": "자동 검사 두 번",
    "mutual": "이미 서로이웃",
    "neighbor": "이미 이웃",
    "buddy_unknown": "이웃 버튼 모름",
}
COMMENT_DIR_NAME = "comment"
FAILURES_WITHOUT_PASS_MAX = 2
BUDDY_TROUBLES_MAX = 2
BUDDY_TROUBLES: frozenset[BuddyState] = frozenset({"FAILED", "UNKNOWN"})
SAME_SKIPS_MAX = 3
PAGE_PASSED: frozenset[Result] = frozenset({"COMMENTED"})
UNCOUNTED_SKIPS: frozenset[SkipKind] = frozenset({"clicked_before", "mutual", "neighbor"})
BUDDY_ADD = "이웃추가"
BUDDY_MUTUAL = "서로이웃"
BUDDY_ONE_WAY = "이웃"
READ_JITTER = 0.2
LOOKUP_PAUSE_SECONDS = (1.5, 3.5)
AI_STOP_KINDS = frozenset({FailureKind.LIMIT, FailureKind.AUTH})
AI_SKIPS: dict[CommentSkipReason, tuple[SkipKind, str]] = {
    "heavy": ("ai_heavy", "무거운 글"),
    "thin": ("ai_thin", "본문이 거의 없는 글"),
}


class CommentStop(Exception):
    def __init__(self, kind: FailureKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.outcome: CommentOutcome | None = None


@dataclass(frozen=True)
class PostView:
    title: str
    body: str
    readable: bool
    like: LikeView
    comment_count: int | None
    buddy_label: str | None


@dataclass(frozen=True)
class CommentsView:
    mine: bool


@dataclass(frozen=True)
class Posted:
    liked: bool | None
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Commenter:
    blog_id: str
    commented_at: datetime


@dataclass(frozen=True)
class BuddyResult:
    state: BuddyState
    detail: str | None = None


class CommentDriver(Protocol):
    def recent_commenters(self, blog_id: str, since: datetime) -> list[Commenter]: ...

    def theme_posts(self, page: int) -> list[ThemePost]: ...

    def latest_log_no(self, blog_id: str) -> str | None: ...

    def open_post(self, blog_id: str, log_no: str, *, shots_dir: Path) -> PostView: ...

    def dwell(self, seconds: float) -> None: ...

    def open_comments(self) -> CommentsView: ...

    def post_comment(
        self,
        text: str,
        *,
        shots_dir: Path,
        before_click: Callable[[], None],
        after_posted: Callable[[], None],
    ) -> Posted: ...

    def request_buddy(
        self,
        message: str,
        *,
        shots_dir: Path,
        before_click: Callable[[], None],
    ) -> BuddyResult: ...


DriverFactory = Callable[[Settings], AbstractContextManager[CommentDriver]]


@dataclass(frozen=True)
class CommentOutcome:
    address: str
    blog_id: str
    log_no: str | None
    title: str | None
    result: Result
    reason: str | None = None
    comment: str | None = None
    liked: bool | None = None
    notes: tuple[str, ...] = ()
    clicked: bool = False
    posted: bool = False
    skip_kind: SkipKind | None = None
    source: Source = "THEME"
    warning: str | None = None
    buddy: BuddyState | None = None
    buddy_reason: str | None = None
    buddy_message: str | None = None


@dataclass
class ReplyVisits:
    days: int
    commenters: int | None = None
    error: str | None = None


@dataclass
class ThemeVisits:
    pages: int = 0
    error: str | None = None
    cut_short: bool = False
    buddy_cap: int | None = None


@dataclass
class CommentReport:
    outcomes: list[CommentOutcome] = field(default_factory=list)
    stopped: str | None = None
    stop_kind: FailureKind | None = None
    daily_cap: bool = False
    reply: ReplyVisits | None = None
    theme: ThemeVisits | None = None


@dataclass(frozen=True)
class _LimitStop:
    reason: str
    kind: FailureKind | None
    daily_cap: bool = False


class _Skip(Exception):
    def __init__(self, kind: SkipKind, message: str, *, warning: str | None = None) -> None:
        super().__init__(message)
        self.kind: SkipKind = kind
        self.warning = warning


@dataclass
class _Pacing:
    config: CommentConfig
    rng: random.Random
    sleep: Callable[[float], None]
    opened: int = 0

    def before_lookup(self) -> None:
        self.sleep(self.rng.uniform(*LOOKUP_PAUSE_SECONDS))

    def before_open(self) -> None:
        if self.opened:
            self.sleep(self.rng.uniform(self.config.gap_seconds_min, self.config.gap_seconds_max))
        self.opened += 1


@dataclass
class _Run:
    settings: Settings
    connection: sqlite3.Connection
    run_id: int
    run_log: RunLog
    caller: StepCaller
    driver: CommentDriver
    rules: tuple[Rule, ...]
    buddy_rules: tuple[Rule, ...]
    now: Callable[[], datetime]
    rng: random.Random
    pacing: _Pacing
    drafted: list[str] = field(default_factory=list)


def run_comments(
    settings: Settings,
    connection: sqlite3.Connection,
    *,
    run_id: int,
    run_log: RunLog,
    caller: StepCaller,
    driver_factory: DriverFactory,
    run_limit: int | None,
    deadline: datetime | None = None,
    now: Callable[[], datetime] = now_kst,
    rng: random.Random | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> CommentReport:
    config = settings.comment
    report = CommentReport()
    has_work = config.reply_visit_days > 0 or config.theme_pages_max > 0
    rules: tuple[Rule, ...] = ()
    buddy_rules: tuple[Rule, ...] = ()
    if has_work and config.daily_limit == 0:
        report.stopped = "설정 [comment] daily_limit 가 0 이라 댓글을 달지 않았습니다"
    elif has_work:
        try:
            rules = load_comment_rules()
            buddy_rules = load_buddy_message_rules() if config.theme_pages_max > 0 else ()
        except ValueError as exc:
            report.stopped, report.stop_kind = str(exc), FailureKind.OTHER
    if has_work and report.stopped is None:
        _visit_all(
            settings,
            connection,
            run_id,
            run_log,
            caller,
            driver_factory,
            rules,
            buddy_rules,
            report,
            run_limit=run_limit,
            deadline=deadline,
            now=now,
            rng=rng or random.Random(),
            sleep=sleep,
        )
    run_log.event("comment", "end", stopped=report.stopped)
    return report


def _visit_all(
    settings: Settings,
    connection: sqlite3.Connection,
    run_id: int,
    run_log: RunLog,
    caller: StepCaller,
    driver_factory: DriverFactory,
    rules: tuple[Rule, ...],
    buddy_rules: tuple[Rule, ...],
    report: CommentReport,
    *,
    run_limit: int | None,
    deadline: datetime | None,
    now: Callable[[], datetime],
    rng: random.Random,
    sleep: Callable[[float], None],
) -> None:
    config = settings.comment
    done_blogs: set[str] = set()
    failures = 0
    buddy_troubles = 0
    skips: Counter[SkipKind] = Counter()
    left_today = max(config.daily_limit - _clicks_today(connection, now), 0)
    if left_today == 0:
        _apply_stop(report, _daily_cap_stop(config))
        run_log.event("comment", "stopped", kind=report.stop_kind, reason=report.stopped)
        return
    if deadline is not None and now() >= deadline:
        report.stopped = (
            f"댓글 예약 종료 시각({deadline:%H:%M})이 지나 댓글을 시작하지 못했습니다"
            " — 앞 실행(글 예약 등)이 길어졌는지 보세요"
        )
        report.stop_kind = FailureKind.OTHER
        run_log.event("comment", "stopped", kind=report.stop_kind, reason=report.stopped)
        return
    max_visits = visit_cap(config, left_today if run_limit is None else min(left_today, run_limit))
    pacing = _Pacing(config, rng, sleep)
    try:
        with driver_factory(settings) as driver:
            run = _Run(settings, connection, run_id, run_log, caller, driver, rules, buddy_rules, now, rng, pacing)

            def limit() -> _LimitStop | None:
                return _limit_stop(run, report, run_limit=run_limit, max_visits=max_visits, deadline=deadline)

            targets = chain(_reply_targets(run, report), _theme_targets(run, report, done_blogs, limit))
            for index, target in enumerate(targets, start=1):
                if target.blog_id in done_blogs:
                    continue
                if (stop := limit()) is not None:
                    _apply_stop(report, stop)
                    break
                outcome = _one(run, target, index)
                report.outcomes.append(outcome)
                done_blogs.add(target.blog_id)
                counted = _counted_skip(target, outcome)
                if outcome.result in PAGE_PASSED:
                    failures = 0
                    skips.clear()
                elif outcome.result == "FAILED":
                    failures += 1
                elif counted is not None:
                    skips[counted] += 1
                if failures >= FAILURES_WITHOUT_PASS_MAX:
                    report.stopped = f"등록 없이 모르는 오류가 {failures}번 나 멈췄습니다 — 화면이 바뀌었을 수 있습니다"
                    report.stop_kind = FailureKind.OTHER
                    break
                if counted is not None and skips[counted] >= SAME_SKIPS_MAX:
                    report.stopped = (
                        f"등록 없이 같은 사유({SKIP_LABELS[counted]})로 {SAME_SKIPS_MAX}번"
                        " 건너뛰어 멈췄습니다 — 화면이 바뀌었을 수 있습니다"
                    )
                    report.stop_kind = FailureKind.OTHER
                    break
                if outcome.buddy is not None:
                    buddy_troubles = buddy_troubles + 1 if outcome.buddy in BUDDY_TROUBLES else 0
                if buddy_troubles >= BUDDY_TROUBLES_MAX:
                    report.stopped = (
                        f"서로이웃 신청이 연달아 {buddy_troubles}번 실패하거나 처음 보는 창으로 끝나 멈췄습니다"
                        " — 신청 창이 바뀌었을 수 있습니다"
                    )
                    report.stop_kind = FailureKind.OTHER
                    break
            if report.stopped is None and report.theme is not None and report.theme.cut_short:
                if (stop := limit()) is not None:
                    _apply_stop(report, stop)
    except CommentStop as stop:
        if stop.outcome is not None:
            report.outcomes.append(stop.outcome)
        report.stopped = str(stop)
        report.stop_kind = stop.kind
    except (ChromeError, PlaywrightError) as exc:
        report.stopped = f"브라우저 문제로 멈췄습니다 — {exc}"
        report.stop_kind = FailureKind.OTHER
    if report.stopped is not None:
        run_log.event("comment", "stopped", kind=report.stop_kind, reason=report.stopped)


def visit_cap(config: CommentConfig, remaining: int) -> int:
    margin = math.ceil(Decimal(str(config.visits_extra_ratio)) * remaining)
    return remaining + max(config.visits_extra_min, margin)


def _daily_cap_stop(config: CommentConfig) -> _LimitStop:
    return _LimitStop(
        f"오늘 댓글 상한({config.daily_limit}개)에 닿았습니다 — 나머지는 다음 실행에서 답니다",
        FailureKind.LIMIT,
        daily_cap=True,
    )


def _limit_stop(
    run: _Run, report: CommentReport, *, run_limit: int | None, max_visits: int, deadline: datetime | None
) -> _LimitStop | None:
    config = run.settings.comment
    if _clicks_today(run.connection, run.now) >= config.daily_limit:
        return _daily_cap_stop(config)
    if run_limit is not None and sum(outcome.clicked for outcome in report.outcomes) >= run_limit:
        return _LimitStop(f"이 실행의 댓글 수({run_limit}개)에 닿았습니다 — 나머지는 다음 실행에서 답니다", None)
    if run.pacing.opened >= max_visits:
        return _LimitStop(
            f"한 실행에서 여는 글 상한({max_visits}개)에 닿았습니다 — 나머지는 다음 실행에서 답니다", None
        )
    if deadline is not None and run.now() >= deadline:
        return _LimitStop(
            f"댓글 예약 종료 시각({deadline:%H:%M})이 지나 멈췄습니다 — 나머지는 다음 실행에서 답니다", None
        )
    return None


def _apply_stop(report: CommentReport, stop: _LimitStop) -> None:
    report.stopped, report.stop_kind, report.daily_cap = stop.reason, stop.kind, stop.daily_cap


def _theme_targets(
    run: _Run, report: CommentReport, done_blogs: set[str], limit: Callable[[], _LimitStop | None]
) -> Iterator[Target]:
    config = run.settings.comment
    if config.theme_pages_max == 0:
        return
    visits = ThemeVisits()
    report.theme = visits
    for number in range(1, config.theme_pages_max + 1):
        if limit() is not None:
            visits.cut_short = True
            return
        if _buddy_cap_reached(run, visits):
            return
        run.pacing.before_lookup()
        try:
            posts = run.driver.theme_posts(number)
        except (RuntimeError, PlaywrightError) as exc:
            visits.error = f"주제별 보기 {number}쪽 목록을 읽지 못해 이웃 찾기를 멈췄습니다 — {exc}"
            run.run_log.event("comment", "theme_failed", page=number, reason=visits.error)
            return
        visits.pages = number
        run.run_log.event("comment", "theme_page", page=number, posts=len(posts))
        owner, below = run.settings.blog.blog_id, config.existing_comments_below
        for post in theme_candidates(posts, owner=owner, comments_below=below):
            if post.blog_id in done_blogs or comment_db.met_before(run.connection, post.blog_id):
                continue
            if _buddy_cap_reached(run, visits):
                return
            yield theme_target(post.blog_id, post.log_no)


def _buddy_cap_reached(run: _Run, visits: ThemeVisits) -> bool:
    cap = run.settings.comment.buddy_daily_limit
    midnight = run.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if buddy_db.count_clicks_since(run.connection, iso(midnight)) < cap:
        return False
    visits.buddy_cap = cap
    run.run_log.event("comment", "buddy_cap", cap=cap)
    return True


def _reply_targets(run: _Run, report: CommentReport) -> list[Target]:
    days = run.settings.comment.reply_visit_days
    if days == 0:
        return []
    try:
        commenters = run.driver.recent_commenters(run.settings.blog.blog_id, run.now() - timedelta(days=days))
    except (RuntimeError, PlaywrightError) as exc:
        error = f"관리 화면의 댓글 목록을 읽지 못해 답방을 건너뛰었습니다 — {exc}"
        report.reply = ReplyVisits(days=days, error=error)
        run.run_log.event("comment", "reply_failed", reason=error)
        return []
    report.reply = ReplyVisits(days=days, commenters=len(commenters))
    run.run_log.event("comment", "replies", days=days, commenters=len(commenters))
    return [reply_target(commenter.blog_id) for commenter in commenters]


def _counted_skip(target: Target, outcome: CommentOutcome) -> SkipKind | None:
    if target.source == "REPLY" or outcome.skip_kind in UNCOUNTED_SKIPS:
        return None
    return outcome.skip_kind


def _one(run: _Run, target: Target, index: int) -> CommentOutcome:
    record = _Record(run, target)
    log_no = target.log_no
    title: str | None = None
    text: str | None = None
    message: str | None = None
    try:
        if log_no is None:
            run.pacing.before_lookup()
            log_no = run.driver.latest_log_no(target.blog_id)
        if log_no is None:
            raise _Skip("no_latest", "블로그의 최신 글을 찾지 못했습니다 — 블로그 ID 를 확인하세요")
        if comment_db.clicked_before(run.connection, target.blog_id, log_no):
            raise _Skip("clicked_before", "이미 댓글을 단 글입니다 (댓글 기록)")
        shots_dir = run.run_log.run_dir / COMMENT_DIR_NAME / f"{index:02d}-{target.blog_id}-{log_no}"
        run.pacing.before_open()
        view = run.driver.open_post(target.blog_id, log_no, shots_dir=shots_dir)
        title = view.title
        record.set_post(log_no, title)
        _check_post(view, run.settings.comment)
        if target.source == "THEME":
            _check_buddy(view.buddy_label, target)
        run.driver.dwell(read_seconds(run.settings.comment, len(view.body), run.rng))
        comments = run.driver.open_comments()
        if comments.mine:
            raise _Skip("mine", "이미 내 댓글이 있는 글입니다")
        text, message = _draft(run, view, shots_dir, buddy=target.source == "THEME")
        drafted_text = text
        posted = run.driver.post_comment(
            text,
            shots_dir=shots_dir,
            before_click=lambda: record.clicked(drafted_text),
            after_posted=record.posted,
        )
    except _Skip as skip:
        skipped = _outcome(target, log_no, title, "SKIPPED", reason=str(skip), skip_kind=skip.kind)
        return record.finish(replace(skipped, warning=skip.warning))
    except CommentStop as stop:
        stop.outcome = record.finish(_outcome(target, log_no, title, "STOPPED", reason=str(stop), comment=text))
        raise
    except AgentStepError as exc:
        if exc.kind in AI_STOP_KINDS:
            stop = CommentStop(exc.kind, f"댓글 쓰기 AI 를 부르지 못해 멈췄습니다 — {exc}")
            stop.outcome = record.finish(_outcome(target, log_no, title, "STOPPED", reason=str(exc)))
            raise stop from exc
        return record.finish(_outcome(target, log_no, title, "FAILED", reason=str(exc)))
    except BillingGuardError:
        raise
    except Exception as exc:
        return record.finish(
            _outcome(target, log_no, title, "FAILED", reason=f"{type(exc).__name__}: {exc}", comment=text)
        )
    outcome = _outcome(target, log_no, title, "COMMENTED", comment=text, liked=posted.liked, notes=posted.notes)
    if target.source == "THEME":
        outcome = _request_buddy(run, record, outcome, message, shots_dir)
    return record.finish(outcome)


def _request_buddy(
    run: _Run, record: "_Record", outcome: CommentOutcome, message: str | None, shots_dir: Path
) -> CommentOutcome:
    if message is None:
        raise RuntimeError(f"내부 불변조건 위반: 이웃 찾기 댓글에 서로이웃 메시지가 없음 ({outcome.address})")
    outcome = replace(outcome, buddy_message=message)
    request = _BuddyRecord(run, record.comment_id, outcome.blog_id, message)
    try:
        result = run.driver.request_buddy(message, shots_dir=shots_dir, before_click=request.clicked)
    except CommentStop as stop:
        request.finish("FAILED", str(stop))
        stop.outcome = record.finish(replace(outcome, buddy="FAILED", buddy_reason=str(stop)))
        raise
    except BillingGuardError:
        raise
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"
        request.finish("FAILED", reason)
        return replace(outcome, buddy="FAILED", buddy_reason=reason)
    request.finish(result.state, result.detail)
    warning = None
    if result.state == "UNKNOWN":
        warning = f"서로이웃 신청 — {result.detail} ({outcome.address})"
    return replace(outcome, buddy=result.state, buddy_reason=result.detail, warning=warning)


def _check_post(view: PostView, config: CommentConfig) -> None:
    comments_below = config.existing_comments_below
    if not view.readable:
        raise RuntimeError("본문을 읽지 못했습니다 — 옛 에디터 · 비공개 · 지운 글이거나 화면이 바뀌었을 수 있습니다")
    if view.like == "none":
        raise _Skip("no_like", "공감 버튼이 없는 글입니다")
    if view.like == "on":
        raise _Skip("liked", "이미 공감한 글입니다 — 댓글을 단 글로 봅니다")
    if view.like == "unknown":
        raise RuntimeError("공감 버튼의 상태를 읽지 못했습니다 — 화면이 바뀌었을 수 있습니다")
    if view.comment_count is None:
        raise RuntimeError(
            "「댓글」 버튼에서 댓글 수를 읽지 못했습니다 — 댓글을 막은 글이거나 화면이 바뀌었을 수 있습니다"
        )
    if view.comment_count >= comments_below:
        raise _Skip(
            "crowded",
            f"댓글이 이미 {view.comment_count}개인 글입니다"
            f" — {comments_below}개 이상이면 달지 않습니다 (설정 [comment] existing_comments_below)",
        )
    chars = body_chars(view.body)
    if chars < config.body_chars_min:
        raise _Skip(
            "short",
            f"본문 글자가 {chars}자인 글입니다 — {config.body_chars_min}자보다 적으면 달지 않습니다"
            " (설정 [comment] body_chars_min, 공백 · 해시태그만 있는 줄은 세지 않음)",
        )


def _check_buddy(label: str | None, target: Target) -> None:
    if label == BUDDY_ADD:
        return
    if label == BUDDY_MUTUAL:
        raise _Skip("mutual", "이미 서로이웃인 블로거입니다")
    if label == BUDDY_ONE_WAY:
        raise _Skip("neighbor", "이미 내 이웃인 블로거입니다 (한쪽 이웃 — 서로이웃 변경은 사람이 직접)")
    if label is None:
        reason = "글 화면의 이웃 버튼이 보이지 않아 건너뜁니다 — 예상한 화면과 다릅니다"
    else:
        reason = f"글 화면의 이웃 버튼이 「{label}」이라 건너뜁니다 — 처음 보는 버튼 글자입니다"
    raise _Skip("buddy_unknown", reason, warning=f"{reason} ({target.address})")


def _draft(run: _Run, view: PostView, shots_dir: Path, *, buddy: bool) -> tuple[str, str | None]:
    config = run.settings.comment
    recent = list(
        dict.fromkeys([*reversed(run.drafted), *comment_db.recent_comments(run.connection, config.recent_count)])
    )
    drafted = draft_comment(
        run.caller,
        run.settings,
        PostText(title=view.title, body=view.body),
        recent=recent[: config.recent_count],
        rules=run.rules,
        raw_dir=shots_dir / "raw",
        buddy_rules=run.buddy_rules if buddy else None,
    )
    if drafted.skip_reason is not None:
        kind, label = AI_SKIPS[drafted.skip_reason]
        raise _Skip(kind, f"AI 가 쓰지 않기로 했습니다 — {label}")
    if drafted.comment is None:
        raise _Skip("checks_failed", "댓글이 자동 검사에 두 번 걸렸습니다 — " + " / ".join(drafted.problems))
    run.drafted.append(drafted.comment)
    return drafted.comment, drafted.buddy_message


def read_seconds(config: CommentConfig, body_chars: int, rng: random.Random) -> float:
    base = body_chars / config.read_chars_per_minute * 60 * rng.uniform(1 - READ_JITTER, 1 + READ_JITTER)
    return min(max(base, config.read_seconds_min), config.read_seconds_max)


def _clicks_today(connection: sqlite3.Connection, now: Callable[[], datetime]) -> int:
    midnight = now().replace(hour=0, minute=0, second=0, microsecond=0)
    return comment_db.count_clicks_since(connection, iso(midnight))


def _outcome(
    target: Target,
    log_no: str | None,
    title: str | None,
    result: Result,
    *,
    reason: str | None = None,
    comment: str | None = None,
    liked: bool | None = None,
    notes: tuple[str, ...] = (),
    skip_kind: SkipKind | None = None,
) -> CommentOutcome:
    return CommentOutcome(
        address=target.address,
        blog_id=target.blog_id,
        log_no=log_no,
        title=title,
        result=result,
        reason=reason,
        comment=comment,
        liked=liked,
        notes=notes,
        skip_kind=skip_kind,
        source=target.source,
    )


class _Record:
    def __init__(self, run: _Run, target: Target) -> None:
        self._run = run
        self.was_clicked = False
        self.was_posted = False
        self._id = comment_db.start_comment(
            run.connection,
            run_id=run.run_id,
            target_line=target.address,
            blog_id=target.blog_id,
            log_no=target.log_no,
            started_at=iso(run.now()),
            source=target.source,
        )
        run.run_log.event(
            "comment",
            "target_start",
            comment_id=self._id,
            blog_id=target.blog_id,
            log_no=target.log_no,
            source=target.source,
        )

    @property
    def comment_id(self) -> int:
        return self._id

    def set_post(self, log_no: str, title: str | None) -> None:
        comment_db.set_post(self._run.connection, self._id, log_no=log_no, title=title)

    def clicked(self, text: str) -> None:
        comment_db.mark_clicked(self._run.connection, self._id, clicked_at=iso(self._run.now()), comment=text)
        self.was_clicked = True

    def posted(self) -> None:
        self.was_posted = True

    def finish(self, outcome: CommentOutcome) -> CommentOutcome:
        outcome = replace(outcome, clicked=self.was_clicked, posted=self.was_posted)
        comment_db.finish_comment(
            self._run.connection,
            self._id,
            finished_at=iso(self._run.now()),
            result=outcome.result,
            reason=outcome.reason,
            liked=outcome.liked,
            comment=outcome.comment,
        )
        self._run.run_log.event(
            "comment",
            "target_end",
            comment_id=self._id,
            blog_id=outcome.blog_id,
            log_no=outcome.log_no,
            result=outcome.result,
            reason=outcome.reason,
            liked=outcome.liked,
        )
        return outcome


class _BuddyRecord:
    def __init__(self, run: _Run, comment_id: int, blog_id: str, message: str) -> None:
        self._run = run
        self._id = buddy_db.start_request(
            run.connection,
            run_id=run.run_id,
            comment_id=comment_id,
            blog_id=blog_id,
            message=message,
            started_at=iso(run.now()),
        )
        run.run_log.event("comment", "buddy_start", request_id=self._id, comment_id=comment_id, blog_id=blog_id)

    def clicked(self) -> None:
        buddy_db.mark_clicked(self._run.connection, self._id, clicked_at=iso(self._run.now()))

    def finish(self, result: BuddyState, reason: str | None) -> None:
        buddy_db.finish_request(
            self._run.connection, self._id, finished_at=iso(self._run.now()), result=result, reason=reason
        )
        self._run.run_log.event("comment", "buddy_end", request_id=self._id, result=result, reason=reason)
