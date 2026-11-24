"""임시저장 — 글 패키지를 에디터에 쓰고 대조한 뒤 「저장」을 누르고 확인한다 (DESIGN §7.6 · §9, D100 ~ D105).

브라우저에서 무엇이든 실패하면 남은 글을 멈춘다 — 실패한 탭을 두고 다음 글로 넘어가는 흐름은 실제 브라우저에서
시험하지 않았고, 실패가 글 하나 탓인지 전체 탓인지 아직 모른다. 잃는 것은 하루 1편, 알림이 `blog save` 를 준다 (D109).
「저장」을 누르기 직전에 누른 시각을 커밋해 하루 상한에 센다 (D103).
확인은 글 수 +1 · 목록 항목 · 스크린샷까지 — 저장한 글을 불러와 다시 대조하지 않는다 (D104).
"""

import json
import random
import re
import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, Protocol

from playwright.sync_api import BrowserContext, Dialog, Page, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from pydantic import ValidationError

from blog_auto.agent.failures import FailureKind
from blog_auto.browser import chrome
from blog_auto.clock import iso, now_kst
from blog_auto.config import BrowserConfig, Settings
from blog_auto.db.posts import STATUS_SAVED, find_post_by_dir, mark_post_save_failed, mark_post_saved
from blog_auto.db.saves import (
    RESULT_DECLINED,
    RESULT_FAILED,
    RESULT_SAVED,
    attempt_covers,
    count_clicks_since,
    finish_save,
    mark_clicked,
    start_save,
)
from blog_auto.fileio import write_bytes_atomic, write_text_atomic
from blog_auto.gates.structure import check_editor_shape, check_tags
from blog_auto.models import ImageBlock, PostPackage, StickerBlock
from blog_auto.publisher.editor import (
    PACK_TAB_STRIP,
    Editor,
    EditorError,
    capture_editor,
    draft_count,
    publish_layer_closed,
    wait_for_match,
)
from blog_auto.publisher.guard import PublishGuardError, safe_click
from blog_auto.publisher.plan import TITLE_CARD_KEY, plan_editor
from blog_auto.publisher.session import (
    RESUME_POPUP,
    Entry,
    editor_url,
    logged_in,
    open_editor,
    parse_resume_time,
    read_resume_text,
)
from blog_auto.runlog import RunLog
from blog_auto.writer.drafting import StickerChoice, load_sticker_map

SAVE_DIR_NAME = "save"
STICKERS_FILE = "stickers.json"
SAVE_LABEL = "저장"
RESUME_CANCEL = "취소"
RESUME_CANCEL_SETTLE_SECONDS = 2
LIST_CLOSE = "팝업닫기"  # 임시저장 목록 창의 닫기 — 스티커 패널(「팝업 닫기」)과 띄어쓰기가 다르다 (P7)
SAVE_TIMEOUT_SECONDS = 20
LIST_TIMEOUT_SECONDS = 10
POLL_SECONDS = 0.5
ENTRY_TIME_FORMAT = "%Y.%m.%d %H:%M"

Result = Literal["SAVED", "FAILED", "DECLINED", "NOT_STARTED"]
# 누르기 직전 사람 확인 (D105) — 요약을 받아 누를지 돌려준다
Confirm = Callable[[str], bool]


class TargetError(Exception):
    """글 패키지를 저장할 수 없음 — 브라우저를 띄우기 전에 걸린다. 메시지를 사용자에게 그대로 보여 준다."""


@dataclass(frozen=True)
class SaveTarget:
    post_dir: Path
    package: PostPackage
    post_id: int | None  # posts 행 — DB 에 없는 패키지(손으로 만든 시험 패키지 등)면 None
    stored_dir: str  # saves.POST_DIR — runs/ 안이면 runs/ 기준, 밖이면 절대 경로
    already_saved: bool


@dataclass(frozen=True)
class SaveOutcome:
    post_dir: Path
    title: str
    result: Result
    failure: FailureKind | None = None
    reason: str | None = None
    shots_dir: Path | None = None
    notes: tuple[str, ...] = ()
    # 「취소」 뒤에도 이어쓰기 팝업이 남음 — 사람이 정리하기 전에는 다음 실행도 멈춤 (알림의 「조치 필요」)
    blocks_next_run: bool = False
    # 글 수 +1 을 본 뒤 확인하다 멈춤 — 다시 저장하면 임시저장 글이 둘이 될 수 있음
    maybe_saved: bool = False


@dataclass
class SaveReport:
    outcomes: list[SaveOutcome] = field(default_factory=list)
    error: str | None = None  # 크롬을 띄우거나 닫지 못한 것처럼 글 하나에 속하지 않는 실패
    # 사람이 켜 둔 전용 크롬을 끄고 저장함 (D119) — 그 창의 저장 안 한 수정은 사라졌을 수 있음
    closed_chrome: bool = False

    @property
    def all_saved(self) -> bool:
        return bool(self.outcomes) and all(outcome.result == "SAVED" for outcome in self.outcomes)


class SaveStop(Exception):
    """이 글을 저장하지 못함 — 남은 글도 멈춘다. input_started 면 에디터에 저장 안 된 글이 남았다."""

    def __init__(
        self,
        kind: FailureKind,
        message: str,
        *,
        input_started: bool,
        blocks_next_run: bool = False,
        maybe_saved: bool = False,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.input_started = input_started
        self.blocks_next_run = blocks_next_run
        self.maybe_saved = maybe_saved


@dataclass(frozen=True)
class DriverResult:
    declined: bool
    draft_count_before: int | None
    draft_count_after: int | None
    notes: tuple[str, ...]


class PostDriver(Protocol):
    """브라우저 쪽 — 실제는 전용 크롬, 테스트는 가짜."""

    def save(
        self,
        target: SaveTarget,
        *,
        shots_dir: Path,
        before_click: Callable[[int], None],
        confirm: Confirm | None,
        own_resume: Callable[[datetime], bool],
    ) -> DriverResult: ...


DriverFactory = Callable[[Settings], AbstractContextManager[PostDriver]]
# 켜져 있는 전용 크롬을 끄고 그 프로세스 번호를 돌려줌 — 실제는 chrome.quit_running, 테스트는 가짜
ChromeQuitter = Callable[[BrowserConfig], int]


# ---------------------------------------------------------------- 브라우저 전 검사


def load_target(post_dir: Path, *, runs_dir: Path, connection: sqlite3.Connection) -> SaveTarget:
    """post.json · 이미지 파일 · 에디터에 넣을 수 있는 모양인지 — 하나라도 걸리면 TargetError."""
    post_file = post_dir / "post.json"
    try:
        package = PostPackage.model_validate_json(post_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise TargetError(f"글 패키지를 읽지 못했습니다: {post_file} → 경로를 확인하세요 ({exc})") from exc
    except ValidationError as exc:
        raise TargetError(f"post.json 이 글 패키지 모양이 아닙니다: {post_file}\n→ {exc}") from exc
    problems = check_editor_shape(package.blocks)
    problems += check_tags(package.tags)
    problems += _missing_images(package, post_dir)
    if problems:
        listed = "\n".join(f"- {problem}" for problem in problems)
        raise TargetError(
            f"에디터에 넣을 수 없는 글 패키지입니다: {post_dir}\n{listed}\n→ post.json 을 고친 뒤 다시 저장하세요"
        )
    resolved = post_dir.resolve()
    try:
        stored = resolved.relative_to(runs_dir.resolve()).as_posix()
    except ValueError:
        stored = str(resolved)
    row = find_post_by_dir(connection, stored)
    return SaveTarget(
        post_dir=resolved,
        package=package,
        post_id=None if row is None else row.post_id,
        stored_dir=stored,
        already_saved=row is not None and row.status == STATUS_SAVED,
    )


def _missing_images(package: PostPackage, post_dir: Path) -> list[str]:
    keys = [TITLE_CARD_KEY] + [
        str(index) for index, block in enumerate(package.blocks) if isinstance(block, ImageBlock)
    ]
    problems = []
    for key in keys:
        relative = package.images.get(key)
        if relative is None:
            problems.append(f"images 에 「{key}」 그림이 없습니다")
        elif not (post_dir / relative).is_file():
            problems.append(f"그림 파일이 없습니다: {post_dir / relative}")
    return problems


# ---------------------------------------------------------------- 여러 편 — 기록 · 상한 · 멈춤


def save_posts(
    settings: Settings,
    connection: sqlite3.Connection,
    *,
    run_id: int,
    run_log: RunLog,
    targets: Sequence[SaveTarget],
    confirm: Confirm | None,
    driver_factory: DriverFactory | None = None,
    now: Callable[[], datetime] = now_kst,
    chrome_quitter: ChromeQuitter | None = None,
) -> SaveReport:
    """chrome_quitter — 사람이 켜 둔 전용 크롬을 끌 함수. 예약 실행만 넘기고, None 이면 켜져 있을 때 멈춘다 (D119)."""
    report = SaveReport()
    if not targets:
        return report
    limit = settings.publisher.daily_save_limit
    if _clicks_today(connection, now) >= limit:
        _not_started(report, targets, FailureKind.LIMIT, _limit_reason(limit))
        return report
    try:
        if chrome_quitter is not None and chrome.profile_in_use(settings.browser.profile_dir):
            pid = chrome_quitter(settings.browser)
            report.closed_chrome = True
            run_log.event("save", "closed_running_chrome", pid=pid)
        with (driver_factory or chrome_driver)(settings) as driver:
            for target in targets:
                if _clicks_today(connection, now) >= limit:
                    break
                outcome = _save_one(settings, connection, driver, target, run_id, run_log, confirm, now)
                report.outcomes.append(outcome)
                if outcome.result != "SAVED":
                    break
    except (chrome.ChromeError, PlaywrightError) as exc:
        # 크롬을 띄우거나 붙거나 닫지 못함 — 글 하나에 속하지 않는 실패
        report.error = str(exc)
        run_log.event("save", "browser_error", error=report.error)
    attempted = len(report.outcomes)
    if attempted < len(targets):
        kind, reason = _why_stopped(report, connection, now, limit)
        _not_started(report, targets[attempted:], kind, reason)
    return report


def _why_stopped(
    report: SaveReport, connection: sqlite3.Connection, now: Callable[[], datetime], limit: int
) -> tuple[FailureKind, str]:
    if report.error is not None:
        return FailureKind.OTHER, f"브라우저 문제로 저장하지 않았습니다 — {report.error}"
    if report.outcomes and report.outcomes[-1].result != "SAVED":
        return FailureKind.OTHER, "앞 글에서 멈춰 저장하지 않았습니다"
    if _clicks_today(connection, now) >= limit:
        return FailureKind.LIMIT, _limit_reason(limit)
    raise RuntimeError("내부 불변조건 위반: 시도하지 않은 글이 있는데 멈춘 까닭이 없음")


def _limit_reason(limit: int) -> str:
    return f"오늘 임시저장 상한({limit}번)에 닿아 저장하지 않았습니다 → 내일 blog save 로 저장하세요"


def _not_started(report: SaveReport, targets: Sequence[SaveTarget], kind: FailureKind, reason: str) -> None:
    report.outcomes += [
        SaveOutcome(
            post_dir=target.post_dir, title=target.package.title, result="NOT_STARTED", failure=kind, reason=reason
        )
        for target in targets
    ]


def _clicks_today(connection: sqlite3.Connection, now: Callable[[], datetime]) -> int:
    midnight = now().replace(hour=0, minute=0, second=0, microsecond=0)
    return count_clicks_since(connection, iso(midnight))


def _save_one(
    settings: Settings,
    connection: sqlite3.Connection,
    driver: PostDriver,
    target: SaveTarget,
    run_id: int,
    run_log: RunLog,
    confirm: Confirm | None,
    now: Callable[[], datetime],
) -> SaveOutcome:
    started = now()
    title = target.package.title
    save_id = start_save(
        connection,
        run_id=run_id,
        post_id=target.post_id,
        post_dir=target.stored_dir,
        title=title,
        started_at=iso(started),
    )
    shots_dir = target.post_dir / SAVE_DIR_NAME / started.strftime("%Y%m%d-%H%M%S")
    run_log.event("save", "post_start", save_id=save_id, post_dir=target.stored_dir, title=title)

    def before_click(count_before: int) -> None:
        mark_clicked(connection, save_id, clicked_at=iso(now()), draft_count_before=count_before)

    def fail(
        kind: FailureKind, reason: str, input_started: bool, blocks_next_run: bool = False, maybe_saved: bool = False
    ) -> SaveOutcome:
        finish_save(
            connection,
            save_id,
            finished_at=iso(now()),
            result=RESULT_FAILED,
            failure_kind=kind,
            detail=reason,
            draft_count_after=None,
            shots_dir=_relative(shots_dir, target),
        )
        if input_started and target.post_id is not None:
            mark_post_save_failed(connection, target.post_id, reason=reason)
        run_log.event("save", "post_failed", save_id=save_id, kind=kind, reason=reason, input_started=input_started)
        return SaveOutcome(
            target.post_dir,
            title,
            "FAILED",
            failure=kind,
            reason=reason,
            shots_dir=shots_dir,
            blocks_next_run=blocks_next_run,
            maybe_saved=maybe_saved,
        )

    try:
        result = driver.save(
            target,
            shots_dir=shots_dir,
            before_click=before_click,
            confirm=confirm,
            # 지금 시도는 빼고 — 사람이 크롬을 닫은 직후 같은 분에 시작했을 수 있다
            own_resume=lambda moment: attempt_covers(connection, moment, exclude=save_id),
        )
    except SaveStop as stop:
        return fail(stop.kind, str(stop), stop.input_started, stop.blocks_next_run, stop.maybe_saved)
    except Exception as exc:
        # 모르는 실패 — 에디터에 글이 남았는지 몰라 남았다고 본다 (사람이 확인하게)
        return fail(FailureKind.OTHER, f"{type(exc).__name__}: {exc}", True)
    except BaseException:
        finish_save(
            connection,
            save_id,
            finished_at=iso(now()),
            result=RESULT_FAILED,
            failure_kind=FailureKind.OTHER,
            detail="중단됨",
            draft_count_after=None,
            shots_dir=_relative(shots_dir, target),
        )
        raise
    if result.declined:
        finish_save(
            connection,
            save_id,
            finished_at=iso(now()),
            result=RESULT_DECLINED,
            failure_kind=None,
            detail="사람이 누르지 않기로 함",
            draft_count_after=None,
            shots_dir=_relative(shots_dir, target),
        )
        run_log.event("save", "post_declined", save_id=save_id)
        reason = "누르지 않기로 해 저장하지 않았습니다 — 에디터에 글이 남아 다음 진입에 이어쓰기 팝업이 뜰 수 있습니다"
        return SaveOutcome(target.post_dir, title, "DECLINED", reason=reason, shots_dir=shots_dir, notes=result.notes)
    finish_save(
        connection,
        save_id,
        finished_at=iso(now()),
        result=RESULT_SAVED,
        failure_kind=None,
        detail=None,
        draft_count_after=result.draft_count_after,
        shots_dir=_relative(shots_dir, target),
    )
    if target.post_id is not None:
        mark_post_saved(connection, target.post_id, saved_at=iso(now()))
    run_log.event(
        "save", "post_saved", save_id=save_id, before=result.draft_count_before, after=result.draft_count_after
    )
    return SaveOutcome(target.post_dir, title, "SAVED", shots_dir=shots_dir, notes=result.notes)


def _relative(shots_dir: Path, target: SaveTarget) -> str:
    return shots_dir.relative_to(target.post_dir).as_posix()


# ---------------------------------------------------------------- 전용 크롬


@contextmanager
def chrome_driver(settings: Settings) -> Iterator[PostDriver]:
    """전용 크롬은 저장하는 동안만 띄운다 — 디버깅 포트가 열린 시간을 줄인다 (D102, DESIGN §7.6)."""
    with sync_playwright() as playwright, chrome.chrome_session(playwright, settings.browser) as browser:
        yield ChromeDriver(browser.contexts[0], settings, random.Random())


class ChromeDriver:
    def __init__(self, context: BrowserContext, settings: Settings, rng: random.Random) -> None:
        self._context = context
        self._settings = settings
        self._rng = rng

    def save(
        self,
        target: SaveTarget,
        *,
        shots_dir: Path,
        before_click: Callable[[int], None],
        confirm: Confirm | None,
        own_resume: Callable[[datetime], bool],
    ) -> DriverResult:
        package = target.package
        rules = self._settings.publisher
        blog = self._settings.blog
        # 카테고리는 글쓰기 주소의 번호로 정하고 발행 창에서 이름으로 대조한다 (P19 · D137)
        category_no, category = blog.category_numbers[package.format], blog.categories[package.format]
        dialogs: list[str] = []
        page: Page | None = None
        input_started = False
        counted = False
        try:
            # 매핑 파일 문제는 에디터를 열기 전에 — 아무것도 입력하지 않은 실패로 남게
            chosen, notes = self._choose_stickers(package)
        except ValueError as exc:
            raise SaveStop(FailureKind.OTHER, str(exc), input_started=False) from exc
        # 무작위로 고른 스티커 — 넣다 멈추면 어느 팩이었는지 가릴 근거 ([실측] 2026-11-19 기록이 없어 못 가림)
        _write_json(
            shots_dir / STICKERS_FILE,
            {str(block): {"pack": choice.pack, "item": choice.item} for block, choice in chosen.items()},
        )
        try:
            page, entry = self._open(dialogs, category_no)
            if entry is Entry.RESUME:
                page, entry = self._cancel_resume(page, own_resume, dialogs, notes, category_no)
            _check_entry(entry, page)
            editor = Editor(page, rules, self._pause)
            missing = editor.check_stickers(chosen)
            notes += [
                f"블록 {block}: 스티커 {chosen[block].item} 를 패널에서 찾지 못해 뺐습니다" for block in sorted(missing)
            ]
            skip = {index for index, block in enumerate(package.blocks) if isinstance(block, StickerBlock)}
            skip -= set(chosen) - missing
            plan = plan_editor(package.title, package.blocks, skip=skip)
            if plan.expected is None:
                raise SaveStop(FailureKind.QUALITY, f"에디터에 넣을 수 없는 모양: {plan.problems}", input_started=False)
            images = {key: target.post_dir / relative for key, relative in package.images.items()}
            input_started = True
            editor.write(plan, images, {block: choice for block, choice in chosen.items() if block not in missing})
            differences = wait_for_match(page, plan.expected)
            _write_json(shots_dir / "compare.json", {"differences": differences, "notes": notes})
            capture_editor(page, shots_dir)
            if differences:
                raise SaveStop(
                    FailureKind.OTHER, "저장 전 대조가 다릅니다 — " + " / ".join(differences), input_started=True
                )
            # 태그는 발행 창에만 칸이 있다 — 창을 여는 것만 허용, 창 안은 누르지 않음 (D137)
            layer = editor.fill_publish_layer(category, package.tags)
            _write_json(
                shots_dir / "compare.json",
                {"differences": differences, "notes": notes, "category": layer.category, "tags": list(layer.tags)},
            )
            if confirm is not None and not confirm(_summary(package.title, shots_dir, notes)):
                return DriverResult(declined=True, draft_count_before=None, draft_count_after=None, notes=tuple(notes))
            # 누르기 직전 — 로그인 · 주소 · 대조를 다시 본다 (사람이 확인하는 동안 바뀌었을 수 있음)
            if not logged_in(self._context) or not page.url.startswith(editor_url(self._settings.blog.blog_id)):
                raise SaveStop(
                    FailureKind.AUTH, "누르기 직전 로그인이 풀렸거나 글쓰기 화면이 아닙니다", input_started=True
                )
            differences = wait_for_match(page, plan.expected)
            if differences:
                raise SaveStop(
                    FailureKind.OTHER, "누르기 직전 대조가 다릅니다 — " + " / ".join(differences), input_started=True
                )
            if not publish_layer_closed(page):
                raise SaveStop(
                    FailureKind.OTHER, "누르기 직전 발행 창이 열려 있어 저장하지 않았습니다", input_started=True
                )
            before = draft_count(page)
            before_click(before)
            clicked_at = now_kst()
            self._pause()
            safe_click(page, SAVE_LABEL, rules)
            try:
                after = _wait_for_count(page, before)
            finally:
                _check_still_writing(page, blog.blog_id)
            counted = True
            write_bytes_atomic(shots_dir / "after-save.png", page.screenshot())
            entries = self._read_list(page, after, package.title)
            write_bytes_atomic(shots_dir / "list.png", page.screenshot())
            _write_json(
                shots_dir / "save.json", {"before": before, "after": after, "entries": entries, "dialogs": dialogs}
            )
            self._pause()
            safe_click(page, LIST_CLOSE, rules)
            if not _entry_near(entries, package.title, clicked_at):
                raise SaveStop(
                    FailureKind.OTHER,
                    f"「저장」을 눌렀지만 목록에서 이 글(누른 시각 {clicked_at:%H:%M})을 찾지 못했습니다"
                    f" — 임시저장 목록을 사람이 확인하세요 (목록: {entries})",
                    input_started=True,
                    maybe_saved=True,
                )
            # 임시저장한 직후라 닫아도 이어쓰기 보관이 남지 않는다 (P7)
            page.close(run_before_unload=False)
            return DriverResult(declined=False, draft_count_before=before, draft_count_after=after, notes=tuple(notes))
        except PublishGuardError as exc:
            raise SaveStop(
                FailureKind.AUTH, f"클릭 가드가 막았습니다 — {exc}", input_started=input_started, maybe_saved=counted
            ) from exc
        except (EditorError, PlaywrightError) as exc:
            raise SaveStop(FailureKind.OTHER, str(exc), input_started=input_started, maybe_saved=counted) from exc
        finally:
            if page is not None and not page.is_closed():
                _keep_last_state(page, shots_dir, notes)

    def _open(self, dialogs: list[str], category_no: int | None) -> tuple[Page, Entry]:
        page, entry = open_editor(self._context, blog_id=self._settings.blog.blog_id, category_no=category_no)
        page.on("dialog", lambda dialog: _dismiss(dialog, dialogs))
        return page, entry

    def _cancel_resume(
        self,
        page: Page,
        own_resume: Callable[[datetime], bool],
        dialogs: list[str],
        notes: list[str],
        category_no: int | None,
    ) -> tuple[Page, Entry]:
        """이어쓰기 팝업은 누구의 보관이든 「취소」하고 새 탭으로 다시 들어간다 (D118).

        보관은 계정에 남아 사람이 어느 브라우저에서 글을 열었다 닫아도 뜬다 — 멈추면 그날 저장을 잃는다.
        사람의 보관이면 저장하지 않은 수정이 사라졌을 수 있다고 알린다.
        """
        text = read_resume_text(page)
        moment = None if text is None else parse_resume_time(text, now_kst())
        ours = moment is not None and own_resume(moment)
        self._pause()
        safe_click(page, RESUME_CANCEL, self._settings.publisher)
        # 누르자마자 탭을 닫으면 「취소」가 반영되지 않아 새 탭에 팝업이 또 떴다 ([실측] 2026-11-19)
        # — P7 처럼 팝업이 사라진 뒤 2초 기다린다
        popup = page.get_by_text(RESUME_POPUP).filter(visible=True)
        deadline = time.monotonic() + LIST_TIMEOUT_SECONDS
        while popup.count() > 0 and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
        time.sleep(RESUME_CANCEL_SETTLE_SECONDS)
        notes.append(resume_note(moment, ours=ours))
        # 아무것도 입력하지 않은 탭 — 닫아도 보관 내용이 생기지 않는다
        page.close(run_before_unload=False)
        return self._open(dialogs, category_no)

    def _choose_stickers(self, package: PostPackage) -> tuple[dict[int, StickerChoice], list[str]]:
        stickers = load_sticker_map(package.tone)
        chosen: dict[int, StickerChoice] = {}
        notes: list[str] = []
        for index, block in enumerate(package.blocks):
            if not isinstance(block, StickerBlock):
                continue
            options = stickers.choices.get(block.emotion, ())
            if not options:
                # 매핑 없는 감정은 그 스티커만 뺀다
                notes.append(f"블록 {index}: 감정 「{block.emotion}」의 스티커 매핑이 없어 뺐습니다")
                continue
            chosen[index] = self._rng.choice(options)
        return chosen, notes

    def _read_list(self, page: Page, count: int, title: str) -> list[str]:
        self._pause()
        safe_click(page, f"임시저장된 글 보기, {count}개", self._settings.publisher)
        deadline = time.monotonic() + LIST_TIMEOUT_SECONDS
        entries = _entries(page, title)
        while not entries and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
            entries = _entries(page, title)
        return entries

    def _pause(self) -> None:
        browser = self._settings.browser
        time.sleep(self._rng.randint(browser.delay_ms_min, browser.delay_ms_max) / 1000)


def resume_note(moment: datetime | None, *, ours: bool) -> str:
    """「취소」한 이어쓰기 보관의 알림 — 이 프로그램의 앞선 시도인지 사람의 것인지 가른다 (D107 · D118)."""
    when = "시각을 읽지 못함" if moment is None else f"{moment:%m-%d %H:%M}"
    if ours:
        return f"앞선 저장 시도({when})가 남긴 이어쓰기 보관을 「취소」했습니다"
    return f"사람이 남긴 이어쓰기 보관({when})을 「취소」했습니다 — 저장하지 않은 수정이 있었다면 사라졌습니다"


def _check_entry(entry: Entry, page: Page) -> None:
    if entry is Entry.LOGIN:
        raise SaveStop(
            FailureKind.AUTH,
            "로그인 화면으로 넘어갔습니다 — 아무것도 입력하지 않았습니다. blog chrome login 으로 다시 로그인하세요",
            input_started=False,
        )
    if entry is Entry.UNKNOWN:
        raise SaveStop(
            FailureKind.AUTH,
            f"글쓰기 화면이 아닙니다(보안 확인일 수 있음): {page.url} — 아무것도 입력하지 않았습니다."
            " blog chrome login 으로 전용 크롬을 열어 확인하세요",
            input_started=False,
        )
    if entry is Entry.RESUME:
        raise SaveStop(
            FailureKind.OTHER,
            "「작성 중인 글이 있습니다」 팝업이 「취소」 뒤에도 떠 멈췄습니다"
            " — blog chrome login 으로 글쓰기 화면을 열어 확인하세요(임시저장 글은 지워지지 않음)",
            input_started=False,
            blocks_next_run=True,
        )


def _check_still_writing(page: Page, blog_id: str) -> None:
    """「저장」 뒤에도 글쓰기 화면인지 — 아니면 발행됐을 수 있다 (D137). 되돌리는 것은 사람이다."""
    if not page.url.startswith(editor_url(blog_id)):
        raise SaveStop(
            FailureKind.AUTH,
            f"[경고] 「저장」 뒤 글쓰기 화면이 아닌 곳({page.url})으로 넘어갔습니다 — 발행됐을 수 있습니다."
            " 블로그에서 이 글이 보이면 비공개로 돌리거나 지우세요. 원인을 확인하기 전까지 저장을 멈춥니다",
            input_started=True,
        )


def _wait_for_count(page: Page, before: int) -> int:
    deadline = time.monotonic() + SAVE_TIMEOUT_SECONDS
    after = draft_count(page)
    while after <= before and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        after = draft_count(page)
    if after <= before:
        raise SaveStop(
            FailureKind.OTHER,
            f"「저장」을 눌렀지만 임시저장 글 수가 {before} 그대로입니다 — 임시저장 목록을 사람이 확인하세요",
            input_started=True,
        )
    return after


def _entries(page: Page, title: str) -> list[str]:
    # 목록 항목 이름표 「<제목> <YYYY.MM.DD HH:MM>」 — 접근성 트리의 따옴표 · 역슬래시는 이스케이프되어 나온다 (P7)
    quoted = title.replace("\\", "\\\\").replace('"', '\\"')
    pattern = re.compile(r'button "(' + re.escape(quoted) + r' \d{4}\.\d{2}\.\d{2} \d{2}:\d{2})"')
    return pattern.findall(page.locator("body").aria_snapshot())


def _entry_near(entries: Sequence[str], title: str, clicked_at: datetime) -> bool:
    """누른 그 분이나 다음 분에 저장된 항목이 있는지 — 같은 제목의 예전 글과 가른다."""
    minutes = {clicked_at.replace(second=0, microsecond=0, tzinfo=None) + timedelta(minutes=step) for step in (0, 1)}
    for entry in entries:
        stamp = entry.removeprefix(title).strip()
        try:
            if datetime.strptime(stamp, ENTRY_TIME_FORMAT) in minutes:
                return True
        except ValueError:
            continue
    return False


def _summary(title: str, shots_dir: Path, notes: Sequence[str]) -> str:
    lines = [f"「{title}」 — 저장 전 대조 일치", f"에디터 화면: {shots_dir}"]
    lines += [f"[알림] {note}" for note in notes]
    return "\n".join(lines)


def _dismiss(dialog: Dialog, dialogs: list[str]) -> None:
    # 무엇을 묻는지 모른 채 수락하지 않는다 — 문구만 남기고 닫는다
    dialogs.append(f"{dialog.type}: {dialog.message}")
    dialog.dismiss()


def _keep_last_state(page: Page, shots_dir: Path, notes: Sequence[str]) -> None:
    """끝난 그 순간의 화면 · 에디터 HTML · 알림 — 실패 원인을 가릴 근거 ([실측] 2026-11-19 화면만으로 못 가림)."""
    try:
        write_bytes_atomic(shots_dir / "last-screen.png", page.screenshot())
        article = page.locator("article.se-components-wrap")
        if article.count() == 1:
            write_text_atomic(shots_dir / "last-article.html", article.evaluate("el => el.outerHTML"))
        # 팩 탭 줄의 넘긴 위치 · 꺼진 화살표 · 고른 탭 — 스티커 패널이 열려 있을 때만
        tabs = page.locator(PACK_TAB_STRIP)
        if tabs.count() == 1:
            write_text_atomic(shots_dir / "last-sticker-tabs.html", tabs.evaluate("el => el.outerHTML"))
        _write_json(shots_dir / "last-notes.json", list(notes))
    except PlaywrightError:
        pass  # 남기는 것은 덤 — 원래 실패를 가리지 않게


def _write_json(path: Path, value: object) -> None:
    write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")
