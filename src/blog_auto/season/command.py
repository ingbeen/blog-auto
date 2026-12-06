import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from blog_auto.clock import iso, now_kst
from blog_auto.config import Settings
from blog_auto.db.connection import connect
from blog_auto.db.runs import AgentCallUsage, Trigger, finish_run, run_agent_calls, start_run
from blog_auto.masking import mask_secrets
from blog_auto.runlog import RunLog, new_run_key
from blog_auto.season.ai import SeasonAgentFactory, TermAgentFactory
from blog_auto.season.board import SeasonBoard, load_board
from blog_auto.season.measure import measure_in_run
from blog_auto.season.refresh import SeasonDue, SeasonReport, due_sources, refresh_in_run

COMMAND_SEASON = "SEASON"


@dataclass(frozen=True)
class SeasonRefreshOutcome:
    run_key: str
    run_dir: Path
    exit_code: int
    report: SeasonReport
    usage: tuple[AgentCallUsage, ...] = ()


def run_season_refresh(
    settings: Settings,
    *,
    trigger_type: Trigger,
    transport: httpx.BaseTransport | None = None,
    link_transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    sleep: Callable[[float], None] = time.sleep,
    agent_factory: SeasonAgentFactory | None = None,
    term_agent_factory: TermAgentFactory | None = None,
) -> SeasonRefreshOutcome:
    secrets = settings.secret_values()
    connection = connect(settings.paths.db_file)
    try:
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=secrets, now=now)
        run_id = start_run(
            connection, run_key=run_key, command=COMMAND_SEASON, trigger_type=trigger_type, started_at=iso(started)
        )
        report = SeasonReport()
        exit_code = 1
        try:
            report = refresh_in_run(
                settings,
                connection,
                run_id,
                run_log,
                transport=transport,
                link_transport=link_transport,
                now=now,
                sleep=sleep,
                agent_factory=agent_factory,
            )
            measure_in_run(
                settings,
                connection,
                run_id,
                run_log,
                report,
                transport=transport,
                now=now,
                sleep=sleep,
                agent_factory=term_agent_factory,
            )
            exit_code = 0 if not report.warnings else 1
        except BaseException as exc:
            report.warnings.append(mask_secrets(f"{type(exc).__name__}: {exc}", secrets))
            run_log.event("season", "crashed", error=report.warnings[-1])
            raise
        finally:
            usage = tuple(run_agent_calls(connection, run_id))
            finish_run(
                connection, run_id, finished_at=iso(now()), exit_code=exit_code, summary={"season": report.as_dict()}
            )
        return SeasonRefreshOutcome(
            run_key=run_key, run_dir=run_log.run_dir, exit_code=exit_code, report=report, usage=usage
        )
    finally:
        connection.close()


def season_status(settings: Settings, *, now: Callable[[], datetime] = now_kst) -> tuple[SeasonBoard, SeasonDue]:
    moment = now()
    connection = connect(settings.paths.db_file)
    try:
        board = load_board(
            connection,
            settings.season,
            today=moment.date(),
            recent_since=iso(moment - timedelta(days=settings.writer.select_recent_days)),
        )
        return board, due_sources(connection, settings.season, today=moment.date())
    finally:
        connection.close()
