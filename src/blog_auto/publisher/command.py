"""`blog save` 한 번 — 글 패키지 하나를 다시 임시저장한다. 실행 기록 · 실행 폴더를 엮는다 (DESIGN §7.9)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from blog_auto.clock import iso, now_kst
from blog_auto.config import Settings
from blog_auto.db.connection import connect
from blog_auto.db.runs import Trigger, finish_run, start_run
from blog_auto.masking import mask_secrets
from blog_auto.publisher.save import (
    Confirm,
    DriverFactory,
    SaveReport,
    SaveTarget,
    TargetError,
    load_target,
    save_posts,
)
from blog_auto.runlog import RunLog, new_run_key

COMMAND_SAVE = "SAVE"


@dataclass(frozen=True)
class SaveCommandOutcome:
    exit_code: int
    target: SaveTarget | None
    report: SaveReport | None
    run_dir: Path | None
    error: str | None  # 브라우저를 띄우기 전에 걸린 까닭


def run_save(
    settings: Settings,
    post_dir: Path,
    *,
    confirm: Confirm | None,
    trigger_type: Trigger,
    driver_factory: DriverFactory | None = None,
    now: Callable[[], datetime] = now_kst,
) -> SaveCommandOutcome:
    connection = connect(settings.paths.db_file)
    try:
        try:
            target = load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=connection)
        except TargetError as exc:
            return SaveCommandOutcome(exit_code=1, target=None, report=None, run_dir=None, error=str(exc))
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=settings.secret_values(), now=now)
        run_id = start_run(
            connection, run_key=run_key, command=COMMAND_SAVE, trigger_type=trigger_type, started_at=iso(started)
        )
        run_log.event("save", "start", post_dir=target.stored_dir, already_saved=target.already_saved)
        report = SaveReport()
        try:
            report = save_posts(
                settings,
                connection,
                run_id=run_id,
                run_log=run_log,
                targets=[target],
                confirm=confirm,
                driver_factory=driver_factory,
                now=now,
            )
        except BaseException as exc:
            report.error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
            run_log.event("save", "crashed", error=report.error)
            raise
        finally:
            exit_code = 0 if report.all_saved and report.error is None else 1
            summary = {
                "post_dir": target.stored_dir,
                "outcomes": [
                    {"result": outcome.result, "failure": outcome.failure, "reason": outcome.reason}
                    for outcome in report.outcomes
                ],
                "error": report.error,
            }
            finish_run(connection, run_id, finished_at=iso(now()), exit_code=exit_code, summary=summary)
            run_log.event("save", "finish", exit_code=exit_code)
        return SaveCommandOutcome(
            exit_code=exit_code, target=target, report=report, run_dir=run_log.run_dir, error=None
        )
    finally:
        connection.close()
