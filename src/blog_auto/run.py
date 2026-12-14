import random
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from blog_auto.agent.accounts import AccountError, account_tokens
from blog_auto.agent.billing_guard import BillingGuardError, ensure_no_api_key
from blog_auto.browser.chrome import quit_running
from blog_auto.clock import iso, now_kst
from blog_auto.collector.command import AgentFactory, collect_in_run, require_collect_keys
from blog_auto.collector.phrases import PhraseExtractor
from blog_auto.collector.pipeline import PhraseSource
from blog_auto.commenter.command import comment_exit_code, comment_in_run, comment_summary
from blog_auto.commenter.flow import DriverFactory as CommentDriverFactory
from blog_auto.config import ConfigError, Settings
from blog_auto.db.connection import DatabaseError, connect
from blog_auto.db.maintenance import backup, backup_path, has_backup_on
from blog_auto.db.runs import Trigger, finish_run, run_agent_calls, start_run
from blog_auto.doctor import Status, check_key_file
from blog_auto.images.photo import PhotoMakerFactory
from blog_auto.lock import LockError, lock_path, run_lock
from blog_auto.masking import mask_secrets
from blog_auto.notify.message import (
    CollectReport,
    RunComments,
    RunReport,
    crash_message,
    refusal_message,
    summary_message,
)
from blog_auto.notify.telegram import NotifyError, Sender, SenderFactory, deliver, telegram_sender
from blog_auto.publisher.save import ChromeQuitter, DriverFactory
from blog_auto.runlog import RunLog, new_run_key
from blog_auto.season.measure import measure_in_run
from blog_auto.season.refresh import SeasonReport, refresh_in_run
from blog_auto.writer.command import (
    CallerFactory,
    PainterFactory,
    WriteOutcome,
    WriteRequest,
    write_exit_code,
    write_in_run,
    write_summary,
)

COMMAND_RUN = "RUN"
COMMAND_POST = "POST"
NOT_SAVING = "임시저장하지 않는 실행"
COMMENTS_INTERRUPTED = "댓글을 다는 중에 끊겼습니다"
SeasonRefresher = Callable[[Settings, sqlite3.Connection, int, RunLog], SeasonReport]


@dataclass(frozen=True)
class RunRequest:
    post_count: int | None
    comment_count: int | None
    save: bool
    trigger: Trigger
    comments: bool


@dataclass(frozen=True)
class Refusal:
    reason: str
    paused: bool = False


@dataclass(frozen=True)
class RunDeps:
    now: Callable[[], datetime] = now_kst
    sender_factory: SenderFactory = telegram_sender
    collect_transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    phrase_source: Callable[[], PhraseSource] = PhraseExtractor
    keyword_agent_factory: AgentFactory | None = None
    caller_factory: CallerFactory | None = None
    painter_factory: PainterFactory | None = None
    photo_factory: PhotoMakerFactory | None = None
    driver_factory: DriverFactory | None = None
    comment_driver_factory: CommentDriverFactory | None = None
    chrome_quitter: ChromeQuitter = quit_running
    link_transport: httpx.BaseTransport | None = None
    rng: random.Random | None = None
    season_refresher: SeasonRefresher | None = None


@dataclass
class RunOutcome:
    exit_code: int
    refused: str | None = None
    run_key: str | None = None
    run_dir: Path | None = None
    collect: CollectReport | None = None
    season: SeasonReport | None = None
    write: WriteOutcome | None = None
    comments: RunComments | None = None
    backup: Path | None = None
    warnings: list[str] = field(default_factory=list)
    notify_error: str | None = None


def run_pipeline(
    settings: Settings, request: RunRequest, *, environ: Mapping[str, str], deps: RunDeps | None = None
) -> RunOutcome:
    used = deps or RunDeps()
    try:
        sender = used.sender_factory(settings)
    except NotifyError as exc:
        return RunOutcome(exit_code=1, refused=str(exc))
    count = settings.run.daily_posts if request.post_count is None else request.post_count
    refusal = _preflight(settings, request, environ, count)
    if refusal is not None:
        return _refuse(settings, request, sender, refusal, used.now)
    wait_seconds = settings.run.post_schedule_wait_minutes * 60 if request.trigger == "SCHEDULE" else 0
    try:
        with run_lock(lock_path(settings.paths.home_dir), wait_seconds=wait_seconds, sleep=used.sleep):
            return _run(settings, request, count, sender, used)
    except LockError as exc:
        return _refuse(settings, request, sender, Refusal(str(exc)), used.now)


def _preflight(settings: Settings, request: RunRequest, environ: Mapping[str, str], count: int) -> Refusal | None:
    try:
        ensure_no_api_key(environ)
    except BillingGuardError as exc:
        return Refusal(str(exc))
    if settings.agent.accounts:
        try:
            account_tokens(settings.agent.token_file, settings.agent.accounts)
        except AccountError as exc:
            return Refusal(f"Claude 계정 — {exc}")
    else:
        status, detail = check_key_file(settings.agent.token_file)
        if status is not Status.OK:
            return Refusal(f"Claude 키 파일 — {detail}")
    if request.trigger == "SCHEDULE" and settings.run.daily_posts == 0:
        return Refusal(
            "설정의 daily_posts 가 0 이라 글 예약을 하지 않습니다"
            " → 켜려면 config/config.toml 의 [run] daily_posts 를 1 이상으로",
            paused=True,
        )
    if count < 1:
        return Refusal(
            "쓸 편수가 0 입니다 → --post-count N 을 주거나 config/config.toml 의 [run] daily_posts 를 1 이상으로"
        )
    return None


def _refuse(
    settings: Settings, request: RunRequest, sender: Sender | None, refusal: Refusal, now: Callable[[], datetime]
) -> RunOutcome:
    notify_error = None
    if request.trigger == "SCHEDULE":
        notify_error = deliver(
            sender,
            settings,
            lambda: refusal_message(request.trigger, now(), refusal.reason, paused=refusal.paused, command="blog post"),
            now,
        )
    return RunOutcome(exit_code=1, refused=refusal.reason, notify_error=notify_error)


def _run(settings: Settings, request: RunRequest, count: int, sender: Sender | None, deps: RunDeps) -> RunOutcome:
    now = deps.now
    secrets = settings.secret_values()
    connection = connect(settings.paths.db_file)
    try:
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=secrets, now=now)
        run_id = start_run(
            connection,
            run_key=run_key,
            command=COMMAND_RUN if request.comments else COMMAND_POST,
            trigger_type=request.trigger,
            started_at=iso(started),
        )
        run_log.event(
            "run",
            "start",
            count=count,
            comment_count=request.comment_count,
            save=request.save,
            trigger_type=request.trigger,
            comments=request.comments,
        )
        outcome = RunOutcome(exit_code=1, run_key=run_key, run_dir=run_log.run_dir)
        write = WriteOutcome(run_key=run_key, run_dir=run_log.run_dir)
        crash: str | None = None
        try:
            outcome.backup = _weekly_backup(settings, connection, started, run_log, outcome.warnings)
            outcome.collect = _collect(settings, connection, run_id, run_log, deps)
            outcome.season = _season(settings, connection, run_id, run_log, deps)
            write_in_run(
                settings,
                WriteRequest(keyword=None, pick=count, fmt=None, tone=None, save=request.save),
                connection,
                run_id,
                run_log,
                write,
                caller_factory=deps.caller_factory,
                painter_factory=deps.painter_factory,
                photo_factory=deps.photo_factory,
                driver_factory=deps.driver_factory,
                transport=deps.link_transport,
                api_transport=deps.collect_transport,
                now=now,
                rng=deps.rng,
                chrome_quitter=deps.chrome_quitter if request.trigger == "SCHEDULE" else None,
            )
            outcome.write = write
            if request.comments:
                not_run = _comments_not_run(write, count=count, save=request.save)
                if not_run is None:
                    outcome.comments = RunComments(error=COMMENTS_INTERRUPTED)
                    outcome.comments = _comment(settings, connection, run_id, run_log, deps, request.comment_count)
                else:
                    outcome.comments = RunComments(not_run=not_run)
                    run_log.event("run", "comments_not_run", reason=not_run)
        except Exception as exc:
            crash = mask_secrets(f"{type(exc).__name__}: {exc}", secrets)
            run_log.event("run", "crashed", error=crash)
            raise
        finally:
            write.usage = run_agent_calls(connection, run_id)
            collect = outcome.collect
            if outcome.write is not None and collect is not None:
                written = write_exit_code(write, save=request.save) == 0
                commented = not request.comments or _comments_passed(outcome.comments)
                outcome.exit_code = 0 if collect.error is None and written and commented else 1
                report = RunReport(
                    run_key=run_key,
                    run_dir=run_log.run_dir,
                    trigger=request.trigger,
                    started_at=started,
                    count=count,
                    save=request.save,
                    collect=collect,
                    write=write,
                    usage=write.usage,
                    backup=outcome.backup,
                    warnings=tuple(outcome.warnings),
                    categories=settings.blog.categories,
                    comments=outcome.comments,
                    season=outcome.season,
                )
                outcome.notify_error = deliver(sender, settings, lambda: summary_message(report), now)
            elif crash is not None:
                error = crash
                outcome.notify_error = deliver(
                    sender, settings, lambda: crash_message(request.trigger, started, error, run_log.run_dir), now
                )
            finish_run(
                connection,
                run_id,
                finished_at=iso(now()),
                exit_code=outcome.exit_code,
                summary=_run_summary(outcome, write, settings, count, request, crash),
            )
            run_log.event("run", "finish", exit_code=outcome.exit_code, notify_error=outcome.notify_error)
        return outcome
    finally:
        connection.close()


def _weekly_backup(
    settings: Settings, connection: sqlite3.Connection, moment: datetime, run_log: RunLog, warnings: list[str]
) -> Path | None:
    data_dir = settings.paths.data_dir
    if moment.isoweekday() != settings.run.backup_weekday or has_backup_on(data_dir, moment.date()):
        return None
    target = backup_path(data_dir, moment)
    try:
        backup(connection, target)
    except (sqlite3.Error, OSError, DatabaseError) as exc:
        warning = f"주간 DB 백업 실패 — {exc} → blog db backup 으로 직접 백업하세요"
        warnings.append(warning)
        run_log.event("run", "backup_failed", error=warning)
        return None
    run_log.event("run", "backup", path=str(target))
    return target


def _collect(
    settings: Settings, connection: sqlite3.Connection, run_id: int, run_log: RunLog, deps: RunDeps
) -> CollectReport:
    try:
        require_collect_keys(settings)
        summary, error = collect_in_run(
            settings,
            connection,
            run_id,
            run_log,
            transport=deps.collect_transport,
            now=deps.now,
            sleep=deps.sleep,
            phrase_source=deps.phrase_source,
            agent_factory=deps.keyword_agent_factory,
        )
    except ConfigError as exc:
        run_log.event("run", "collect_refused", error=str(exc))
        return CollectReport(stored=None, warnings=(), error=str(exc), urgent=True)
    except Exception as exc:
        error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
        run_log.event("run", "collect_crashed", error=error)
        return CollectReport(stored=None, warnings=(), error=error, urgent=False)
    if summary is None:
        return CollectReport(stored=None, warnings=(), error=error, urgent=True)
    stored = sum(topic.stored for topic in summary.topics.values())
    return CollectReport(stored=stored, warnings=tuple(summary.warnings), error=error, urgent=error is not None)


def _season(
    settings: Settings, connection: sqlite3.Connection, run_id: int, run_log: RunLog, deps: RunDeps
) -> SeasonReport:
    try:
        if deps.season_refresher is not None:
            return deps.season_refresher(settings, connection, run_id, run_log)
        report = refresh_in_run(
            settings,
            connection,
            run_id,
            run_log,
            transport=deps.collect_transport,
            link_transport=deps.link_transport,
            now=deps.now,
            sleep=deps.sleep,
        )
    except Exception as exc:
        error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
        run_log.event("run", "season_crashed", error=error)
        return SeasonReport(warnings=[f"시즌 갱신이 멈췄습니다 — {error} → 저장된 일정으로 이어서 썼습니다"])
    try:
        measure_in_run(
            settings,
            connection,
            run_id,
            run_log,
            report,
            transport=deps.collect_transport,
            now=deps.now,
            sleep=deps.sleep,
        )
    except Exception as exc:
        error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
        run_log.event("run", "season_measure_crashed", error=error)
        report.warnings.append(f"시즌 검색량 재기가 멈췄습니다 — {error} → 재지 않은 일정은 선정이 판단했습니다")
    return report


def _comments_not_run(write: WriteOutcome, *, count: int, save: bool) -> str | None:
    if not save:
        return NOT_SAVING
    saved = 0 if write.saves is None else sum(outcome.result == "SAVED" for outcome in write.saves.outcomes)
    return None if saved == count else f"{count}편 중 {saved}편 저장"


def _comment(
    settings: Settings,
    connection: sqlite3.Connection,
    run_id: int,
    run_log: RunLog,
    deps: RunDeps,
    run_limit: int | None,
) -> RunComments:
    try:
        report = comment_in_run(
            settings,
            connection,
            run_id,
            run_log,
            run_limit=run_limit,
            driver_factory=deps.comment_driver_factory,
            caller_factory=deps.caller_factory,
            now=deps.now,
            rng=deps.rng,
            sleep=deps.sleep,
        )
    except Exception as exc:
        error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
        run_log.event("run", "comments_crashed", error=error)
        return RunComments(error=error)
    return RunComments(report=report)


def _comments_passed(comments: RunComments | None) -> bool:
    return comments is not None and comments.report is not None and comment_exit_code(comments.report) == 0


def _comments_summary(comments: RunComments | None) -> dict[str, Any] | None:
    if comments is None:
        return None
    if comments.report is None:
        return {"not_run": comments.not_run, "error": comments.error}
    return {"not_run": None, **comment_summary(comments.report, comments.error)}


def _run_summary(
    outcome: RunOutcome, write: WriteOutcome, settings: Settings, count: int, request: RunRequest, crash: str | None
) -> dict[str, Any]:
    collect = outcome.collect
    return {
        "count": count,
        "comment_count": request.comment_count,
        "save": request.save,
        "backup": None if outcome.backup is None else str(outcome.backup),
        "warnings": outcome.warnings,
        "collect": None
        if collect is None
        else {"stored": collect.stored, "warnings": list(collect.warnings), "error": collect.error},
        "season": None if outcome.season is None else outcome.season.as_dict(),
        "write": write_summary(write, settings.paths.runs_dir),
        "comments": _comments_summary(outcome.comments),
        "notify_error": outcome.notify_error,
        "error": crash,
    }
