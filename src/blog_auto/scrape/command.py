import os
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx

from blog_auto.clock import iso, now_kst
from blog_auto.collector.ai import ClaudeKeywordAgent
from blog_auto.collector.apihub import ApiHubAuth
from blog_auto.collector.calllog import DbCallLog
from blog_auto.collector.command import call_limits, require_collect_keys
from blog_auto.collector.datalab import DatalabClient
from blog_auto.collector.http import ApiCaller
from blog_auto.collector.phrases import PhraseExtractor
from blog_auto.collector.pipeline import PhraseSource
from blog_auto.collector.searchad import SearchAdClient
from blog_auto.config import Settings
from blog_auto.db.connection import connect
from blog_auto.db.runs import AgentCallUsage, Trigger, finish_run, run_agent_calls, start_run
from blog_auto.fileio import write_json
from blog_auto.masking import mask_secrets
from blog_auto.runlog import RunLog, new_run_key
from blog_auto.scrape.measure import ScrapeAgent, Scraper, ScrapeResult, ScrapeSources, ScrapeSummary
from blog_auto.scrape.screens import fetch_screens

COMMAND_SCRAPE = "SCRAPE"
SCRAPE_FILE_NAME = "scrape.json"
AgentFactory = Callable[[sqlite3.Connection, int, RunLog], ScrapeAgent]


@dataclass(frozen=True)
class ScrapeOutcome:
    run_key: str
    run_dir: Path
    exit_code: int
    summary: ScrapeSummary | None
    calls: dict[str, int]
    agent_calls: dict[str, int]
    error: str | None
    usage: tuple[AgentCallUsage, ...] = ()


def claude_scrape_agent(settings: Settings) -> AgentFactory:
    def build(connection: sqlite3.Connection, run_id: int, run_log: RunLog) -> ScrapeAgent:
        return ClaudeKeywordAgent(
            agent=settings.agent,
            collect_topics=settings.collector.topics,
            connection=connection,
            run_id=run_id,
            run_log=run_log,
            environ=os.environ,
            known_secrets=settings.secret_values(),
            now=now_kst,
        )

    return build


def run_scrape(
    settings: Settings,
    *,
    trigger_type: Trigger,
    transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    sleep: Callable[[float], None] = time.sleep,
    phrase_source: Callable[[], PhraseSource] = PhraseExtractor,
    agent_factory: AgentFactory | None = None,
) -> ScrapeOutcome:
    require_collect_keys(settings)
    secrets = settings.secret_values()
    connection = connect(settings.paths.db_file)
    try:
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=secrets, now=now)
        run_id = start_run(
            connection, run_key=run_key, command=COMMAND_SCRAPE, trigger_type=trigger_type, started_at=iso(started)
        )
        run_log.event("scrape", "start", run_key=run_key, trigger_type=trigger_type)
        summary: ScrapeSummary | None = None
        error: str | None = None
        exit_code = 1
        try:
            result = _scrape_in_run(
                settings,
                connection,
                run_id,
                run_log,
                transport=transport,
                now=now,
                sleep=sleep,
                phrase_source=phrase_source,
                agent_factory=agent_factory,
            )
            write_json(run_log.run_dir / SCRAPE_FILE_NAME, result.as_json(run_key))
            summary, error = result.summary, result.error
            exit_code = 0 if error is None else 1
        except BaseException as exc:
            error = mask_secrets(f"{type(exc).__name__}: {exc}", secrets)
            run_log.event("scrape", "crashed", error=error)
            raise
        finally:
            calls = _count_by(connection, "SELECT API, COUNT(*) FROM api_calls WHERE RUN_ID = ? GROUP BY API", run_id)
            agent_calls = _count_by(
                connection, "SELECT STEP, COUNT(*) FROM agent_calls WHERE RUN_ID = ? GROUP BY STEP", run_id
            )
            usage = tuple(run_agent_calls(connection, run_id))
            finish_run(
                connection,
                run_id,
                finished_at=iso(now()),
                exit_code=exit_code,
                summary={
                    "scrape": None if summary is None else summary.as_dict(),
                    "calls": calls,
                    "agent_calls": agent_calls,
                    "error": error,
                },
            )
            run_log.event("scrape", "finish", exit_code=exit_code, calls=calls, agent_calls=agent_calls, error=error)
        return ScrapeOutcome(
            run_key=run_key,
            run_dir=run_log.run_dir,
            exit_code=exit_code,
            summary=summary,
            calls=calls,
            agent_calls=agent_calls,
            error=error,
            usage=usage,
        )
    finally:
        connection.close()


def _scrape_in_run(
    settings: Settings,
    connection: sqlite3.Connection,
    run_id: int,
    run_log: RunLog,
    *,
    transport: httpx.BaseTransport | None,
    now: Callable[[], datetime],
    sleep: Callable[[float], None],
    phrase_source: Callable[[], PhraseSource],
    agent_factory: AgentFactory | None,
) -> ScrapeResult:
    agent = (agent_factory or claude_scrape_agent(settings))(connection, run_id, run_log)
    config = settings.collector
    secrets = settings.secret_values()
    with httpx.Client(timeout=config.request_timeout_seconds, transport=transport) as client:
        caller = ApiCaller(
            client,
            DbCallLog(connection, run_id, run_log),
            call_limits(config.limits),
            now=now,
            known_secrets=secrets,
            sleep=sleep,
        )
        screens = fetch_screens(caller, settings.scrape.screens, line_chars_min=settings.scrape.line_chars_min)
        auth = ApiHubAuth(_required(settings.naver_client_id), _required(settings.naver_client_secret))
        sources = ScrapeSources(
            searchad=SearchAdClient(
                caller,
                customer_id=_required(settings.naver_ad_customer_id),
                api_key=_required(settings.naver_ad_api_key),
                secret_key=_required(settings.naver_ad_secret_key),
                interval_seconds=config.limits.searchad_interval_seconds,
                retry_wait_seconds=config.limits.searchad_retry_wait_seconds,
                sleep=sleep,
            ),
            datalab=DatalabClient(caller, auth),
            phrases=phrase_source(),
            agent=agent,
        )
        return Scraper(config, sources, connection, run_log, today=now().date(), now=now).run(screens)


def _required[T](value: T | None) -> T:
    if value is None:
        raise RuntimeError("내부 불변조건 위반: require_collect_keys 뒤에 키가 비어 있음")
    return value


def _count_by(connection: sqlite3.Connection, query: str, run_id: int) -> dict[str, int]:
    rows = connection.execute(query, (run_id,)).fetchall()
    return {str(row[0]): int(row[1]) for row in sorted(rows, key=lambda row: str(row[0]))}
