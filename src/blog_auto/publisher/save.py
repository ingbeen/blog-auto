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
from blog_auto.config import NAVER_THEMES, BrowserConfig, Settings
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
from blog_auto.fileio import write_bytes_atomic, write_json, write_text_atomic
from blog_auto.gates.structure import check_editor_shape, check_tags
from blog_auto.models import TITLE_CARD_KEY, ImageBlock, PostPackage, StickerBlock
from blog_auto.publisher.editor import (
    PACK_TAB_STRIP,
    Editor,
    EditorError,
    capture_editor,
    draft_count,
    publish_layer_closed,
    read_body_fonts,
    wait_for_match,
)
from blog_auto.publisher.guard import PublishGuardError, safe_click
from blog_auto.publisher.plan import plan_editor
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
from blog_auto.style_packs import StickerChoice, load_sticker_map

SAVE_DIR_NAME = "save"
STICKERS_FILE = "stickers.json"
SAVE_LABEL = "저장"
RESUME_CANCEL = "취소"
RESUME_CANCEL_SETTLE_SECONDS = 2
OWN_RESUME_NOTE_HEAD = "앞선 저장 시도("
LIST_CLOSE = "팝업닫기"
SAVE_TIMEOUT_SECONDS = 20
LIST_TIMEOUT_SECONDS = 10
POLL_SECONDS = 0.5
ENTRY_TIME_FORMAT = "%Y.%m.%d %H:%M"
SNAPSHOT_ESCAPE = re.compile(r"\\(.)")

Result = Literal["SAVED", "FAILED", "DECLINED", "NOT_STARTED"]
Confirm = Callable[[str], bool]


class TargetError(Exception):
    pass


@dataclass(frozen=True)
class SaveTarget:
    post_dir: Path
    package: PostPackage
    post_id: int | None
    stored_dir: str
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
    blocks_next_run: bool = False
    maybe_saved: bool = False


@dataclass
class SaveReport:
    outcomes: list[SaveOutcome] = field(default_factory=list)
    error: str | None = None
    closed_chrome: bool = False

    @property
    def all_saved(self) -> bool:
        return bool(self.outcomes) and all(outcome.result == "SAVED" for outcome in self.outcomes)


class SaveStop(Exception):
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
ChromeQuitter = Callable[[BrowserConfig], int]


def load_target(post_dir: Path, *, runs_dir: Path, connection: sqlite3.Connection) -> SaveTarget:
    post_file = post_dir / "post.json"
    try:
        package = PostPackage.model_validate_json(post_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise TargetError(f"글 패키지를 읽지 못했습니다: {post_file} → 경로를 확인하세요 ({exc})") from exc
    except ValidationError as exc:
        raise TargetError(f"post.json 이 글 패키지 모양이 아닙니다: {post_file}\n→ {exc}") from exc
    problems = check_editor_shape(package.blocks)
    problems += check_tags(package.tags)
    problems += _theme_problems(package.theme)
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


def _theme_problems(theme: str | None) -> list[str]:
    if theme is None or theme in NAVER_THEMES:
        return []
    return [
        f"글 주제 「{theme}」는 네이버 글 주제가 아닙니다 → 발행 창 「주제 설정」의 글자 그대로"
        "(가운데점은 붙여 씀) 적거나 null 로 두세요"
    ]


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
            own_resume=lambda moment: attempt_covers(connection, moment, exclude=save_id),
        )
    except SaveStop as stop:
        return fail(stop.kind, str(stop), stop.input_started, stop.blocks_next_run, stop.maybe_saved)
    except Exception as exc:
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


@contextmanager
def chrome_driver(settings: Settings) -> Iterator[PostDriver]:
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
        category_no, category = blog.category_numbers[package.format], blog.categories[package.format]
        dialogs: list[str] = []
        page: Page | None = None
        input_started = False
        counted = False
        try:
            chosen, notes = self._choose_stickers(package)
        except ValueError as exc:
            raise SaveStop(FailureKind.OTHER, str(exc), input_started=False) from exc
        write_json(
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
            plan = plan_editor(
                package.title,
                package.blocks,
                accent_color=self._settings.writer.emphasis_accent_color,
                skip=skip,
            )
            if plan.expected is None:
                raise SaveStop(FailureKind.QUALITY, f"에디터에 넣을 수 없는 모양: {plan.problems}", input_started=False)
            images = {key: target.post_dir / relative for key, relative in package.images.items()}
            input_started = True
            editor.write(plan, images, {block: choice for block, choice in chosen.items() if block not in missing})
            differences = wait_for_match(page, plan.expected)
            fonts = read_body_fonts(page)
            write_json(shots_dir / "compare.json", {"differences": differences, "notes": notes, "fonts": fonts})
            capture_editor(page, shots_dir)
            if differences:
                raise SaveStop(
                    FailureKind.OTHER, "저장 전 대조가 다릅니다 — " + " / ".join(differences), input_started=True
                )
            layer = editor.fill_publish_layer(category, package.tags, package.theme)
            write_json(
                shots_dir / "compare.json",
                {
                    "differences": differences,
                    "notes": notes,
                    "fonts": fonts,
                    "category": layer.category,
                    "theme": layer.theme,
                    "tags": list(layer.tags),
                },
            )
            if confirm is not None and not confirm(_summary(package.title, shots_dir, notes)):
                return DriverResult(declined=True, draft_count_before=None, draft_count_after=None, notes=tuple(notes))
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
                check_still_writing(page, blog.blog_id)
            counted = True
            write_bytes_atomic(shots_dir / "after-save.png", page.screenshot())
            entries = self._read_list(page, after, package.title)
            write_bytes_atomic(shots_dir / "list.png", page.screenshot())
            write_json(
                shots_dir / "save.json", {"before": before, "after": after, "entries": entries, "dialogs": dialogs}
            )
            self._pause()
            safe_click(page, LIST_CLOSE, rules)
            if not entry_near(entries, package.title, clicked_at):
                raise SaveStop(
                    FailureKind.OTHER,
                    f"「저장」을 눌렀지만 목록에서 이 글(누른 시각 {clicked_at:%H:%M})을 찾지 못했습니다"
                    f" — 임시저장 목록을 사람이 확인하세요 (목록: {entries})",
                    input_started=True,
                    maybe_saved=True,
                )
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
        text = read_resume_text(page)
        moment = None if text is None else parse_resume_time(text, now_kst())
        ours = moment is not None and own_resume(moment)
        self._pause()
        safe_click(page, RESUME_CANCEL, self._settings.publisher)
        popup = page.get_by_text(RESUME_POPUP).filter(visible=True)
        deadline = time.monotonic() + LIST_TIMEOUT_SECONDS
        while popup.count() > 0 and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
        time.sleep(RESUME_CANCEL_SETTLE_SECONDS)
        notes.append(resume_note(moment, ours=ours))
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
                notes.append(f"블록 {index}: 감정 「{block.emotion}」의 스티커 매핑이 없어 뺐습니다")
                continue
            chosen[index] = self._rng.choice(options)
        return chosen, notes

    def _read_list(self, page: Page, count: int, title: str) -> list[str]:
        self._pause()
        safe_click(page, f"임시저장된 글 보기, {count}개", self._settings.publisher)
        deadline = time.monotonic() + LIST_TIMEOUT_SECONDS
        entries = list_entries(page, title)
        while not entries and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
            entries = list_entries(page, title)
        return entries

    def _pause(self) -> None:
        chrome.human_pause(self._settings.browser, self._rng)


def resume_note(moment: datetime | None, *, ours: bool) -> str:
    when = "시각을 읽지 못함" if moment is None else f"{moment:%m-%d %H:%M}"
    if ours:
        return f"{OWN_RESUME_NOTE_HEAD}{when})가 남긴 이어쓰기 보관을 「취소」했습니다"
    return f"사람이 남긴 이어쓰기 보관({when})을 「취소」했습니다 — 저장하지 않은 수정이 있었다면 사라졌습니다"


def is_own_resume_note(note: str) -> bool:
    return note.startswith(OWN_RESUME_NOTE_HEAD)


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


def check_still_writing(page: Page, blog_id: str) -> None:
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


def list_entries(page: Page, title: str) -> list[str]:
    quoted = title.replace("\\", "\\\\").replace('"', '\\"')
    pattern = re.compile(r'button "(' + re.escape(quoted) + r' \d{4}\.\d{2}\.\d{2} \d{2}:\d{2})"')
    return [SNAPSHOT_ESCAPE.sub(r"\1", entry) for entry in pattern.findall(page.locator("body").aria_snapshot())]


def entry_near(entries: Sequence[str], title: str, clicked_at: datetime) -> bool:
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
    dialogs.append(f"{dialog.type}: {dialog.message}")
    dialog.dismiss()


def _keep_last_state(page: Page, shots_dir: Path, notes: Sequence[str]) -> None:
    try:
        write_bytes_atomic(shots_dir / "last-screen.png", page.screenshot())
        article = page.locator("article.se-components-wrap")
        if article.count() == 1:
            write_text_atomic(shots_dir / "last-article.html", article.evaluate("el => el.outerHTML"))
        tabs = page.locator(PACK_TAB_STRIP)
        if tabs.count() == 1:
            write_text_atomic(shots_dir / "last-sticker-tabs.html", tabs.evaluate("el => el.outerHTML"))
        write_json(shots_dir / "last-notes.json", list(notes))
    except PlaywrightError:
        pass
