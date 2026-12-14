import random
import sqlite3
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from blog_auto.agent.billing_guard import ensure_no_api_key
from blog_auto.agent.failures import FailureKind
from blog_auto.browser import chrome
from blog_auto.clock import iso, now_kst
from blog_auto.commenter.flow import CommentDriver, CommentReport, DriverFactory, run_comments
from blog_auto.commenter.page import chrome_comment_driver
from blog_auto.config import Settings
from blog_auto.db.connection import connect
from blog_auto.db.runs import AgentCallUsage, Trigger, finish_run, run_agent_calls, start_run
from blog_auto.masking import mask_secrets
from blog_auto.publisher.save import ChromeQuitter
from blog_auto.runlog import RunLog, new_run_key
from blog_auto.writer.command import CallerFactory, claude_caller

COMMAND_COMMENT = "COMMENT"


@dataclass(frozen=True)
class CommentCommandOutcome:
    exit_code: int
    report: CommentReport
    run_dir: Path
    started_at: datetime
    usage: tuple[AgentCallUsage, ...] = ()
    closed_chrome: bool = False


def run_comment(
    settings: Settings,
    *,
    run_limit: int | None,
    trigger_type: Trigger,
    environ: Mapping[str, str],
    driver_factory: DriverFactory | None = None,
    caller_factory: CallerFactory | None = None,
    chrome_quitter: ChromeQuitter | None = None,
    deadline: datetime | None = None,
    now: Callable[[], datetime] = now_kst,
    rng: random.Random | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> CommentCommandOutcome:
    ensure_no_api_key(environ)
    connection = connect(settings.paths.db_file)
    try:
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=settings.secret_values(), now=now)
        run_id = start_run(
            connection, run_key=run_key, command=COMMAND_COMMENT, trigger_type=trigger_type, started_at=iso(started)
        )
        run_log.event("comment", "start", comment_count=run_limit)
        report = CommentReport()
        error: str | None = None
        closed: list[int] = []
        opener = driver_factory or chrome_comment_driver
        if chrome_quitter is not None:
            opener = _quitting_running_chrome(opener, chrome_quitter, run_log, closed)
        try:
            report = comment_in_run(
                settings,
                connection,
                run_id,
                run_log,
                run_limit=run_limit,
                driver_factory=opener,
                caller_factory=caller_factory,
                deadline=deadline,
                now=now,
                rng=rng,
                sleep=sleep,
            )
        except BaseException as exc:
            error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
            run_log.event("comment", "crashed", error=error)
            raise
        finally:
            exit_code = 1 if error is not None else comment_exit_code(report)
            usage = tuple(run_agent_calls(connection, run_id))
            finish_run(
                connection, run_id, finished_at=iso(now()), exit_code=exit_code, summary=comment_summary(report, error)
            )
            run_log.event("comment", "finish", exit_code=exit_code)
        return CommentCommandOutcome(
            exit_code=exit_code,
            report=report,
            run_dir=run_log.run_dir,
            started_at=started,
            usage=usage,
            closed_chrome=bool(closed),
        )
    finally:
        connection.close()


def _quitting_running_chrome(
    opener: DriverFactory, quitter: ChromeQuitter, run_log: RunLog, closed: list[int]
) -> DriverFactory:
    @contextmanager
    def open_after_quitting(settings: Settings) -> Iterator[CommentDriver]:
        if chrome.profile_in_use(settings.browser.profile_dir):
            pid = quitter(settings.browser)
            closed.append(pid)
            run_log.event("comment", "closed_running_chrome", pid=pid)
        with opener(settings) as driver:
            yield driver

    return open_after_quitting


def comment_in_run(
    settings: Settings,
    connection: sqlite3.Connection,
    run_id: int,
    run_log: RunLog,
    *,
    run_limit: int | None,
    driver_factory: DriverFactory | None = None,
    caller_factory: CallerFactory | None = None,
    deadline: datetime | None = None,
    now: Callable[[], datetime] = now_kst,
    rng: random.Random | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> CommentReport:
    return run_comments(
        settings,
        connection,
        run_id=run_id,
        run_log=run_log,
        caller=(caller_factory or claude_caller(settings, five_hour_max=settings.agent.comment_start_five_hour_max))(
            connection, run_id, run_log
        ),
        driver_factory=driver_factory or chrome_comment_driver,
        run_limit=run_limit,
        deadline=deadline,
        now=now,
        rng=rng,
        sleep=sleep,
    )


def comment_exit_code(report: CommentReport) -> int:
    if any(outcome.result in ("FAILED", "STOPPED") or outcome.buddy == "FAILED" for outcome in report.outcomes):
        return 1
    if report.reply is not None and report.reply.error is not None:
        return 1
    if report.theme is not None and report.theme.error is not None:
        return 1
    if report.stop_kind is not None and report.stop_kind is not FailureKind.LIMIT:
        return 1
    return 0


def comment_summary(report: CommentReport, error: str | None) -> dict[str, Any]:
    return {
        "stopped": report.stopped,
        "stop_kind": report.stop_kind,
        "reply": None if report.reply is None else asdict(report.reply),
        "theme": None if report.theme is None else asdict(report.theme),
        "outcomes": [
            {
                "source": outcome.source,
                "blog_id": outcome.blog_id,
                "log_no": outcome.log_no,
                "title": outcome.title,
                "result": outcome.result,
                "reason": outcome.reason,
                "comment": outcome.comment,
                "liked": outcome.liked,
                "clicked": outcome.clicked,
                "posted": outcome.posted,
                "warning": outcome.warning,
                "buddy": outcome.buddy,
                "buddy_reason": outcome.buddy_reason,
                "buddy_message": outcome.buddy_message,
            }
            for outcome in report.outcomes
        ],
        "error": error,
    }
