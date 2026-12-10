import os
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import httpx
from pydantic import SecretStr

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import iso, now_kst
from blog_auto.collector.ai import ClaudeKeywordAgent
from blog_auto.collector.apihub import ApiHubAuth
from blog_auto.collector.calllog import DbCallLog
from blog_auto.collector.datalab import DatalabClient
from blog_auto.collector.ecos import EcosClient
from blog_auto.collector.gov24 import Gov24Client
from blog_auto.collector.http import Api, ApiCaller, CallLimit, CollectorError
from blog_auto.collector.naver_search import NaverSearchClient
from blog_auto.collector.phrases import PhraseExtractor
from blog_auto.collector.pipeline import Collector, CollectSummary, KeywordAgent, PhraseSource, Sources
from blog_auto.collector.searchad import SearchAdClient
from blog_auto.config import CollectorLimitsConfig, ConfigError, Settings, Topic
from blog_auto.db.connection import connect
from blog_auto.db.runs import AgentCallUsage, Trigger, finish_run, run_agent_calls, start_run
from blog_auto.db.season import events_starting
from blog_auto.masking import mask_secrets
from blog_auto.runlog import RunLog, new_run_key
from blog_auto.season.table import horizon_last_day

COMMAND_COLLECT = "COLLECT"
REQUIRED_ENV_KEYS = (
    "naver_client_id",
    "naver_client_secret",
    "naver_ad_customer_id",
    "naver_ad_api_key",
    "naver_ad_secret_key",
)
AgentFactory = Callable[[sqlite3.Connection, int, RunLog], KeywordAgent | None]


@dataclass(frozen=True)
class CollectOutcome:
    run_key: str
    run_dir: Path
    exit_code: int
    summary: CollectSummary | None
    calls: dict[str, int]
    agent_calls: dict[str, int]
    error: str | None
    usage: tuple[AgentCallUsage, ...] = ()


def claude_agent_factory(settings: Settings) -> AgentFactory:
    def build(connection: sqlite3.Connection, run_id: int, run_log: RunLog) -> KeywordAgent:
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


def call_limits(limits: CollectorLimitsConfig) -> dict[Api, CallLimit]:
    return {
        Api.SEARCH: CallLimit(per_day=limits.search_per_day, per_month=limits.search_per_month),
        Api.DATALAB: CallLimit(per_day=limits.datalab_per_day, per_month=limits.datalab_per_month),
        Api.SEARCHAD: CallLimit(per_day=limits.searchad_per_day, per_month=None),
        Api.ECOS: CallLimit(per_day=limits.ecos_per_day, per_month=None),
        Api.DATA_GO_KR: CallLimit(per_day=limits.datago_per_day, per_month=None),
        Api.SCREEN: CallLimit(per_day=limits.screen_per_day, per_month=None),
    }


def require_collect_keys(settings: Settings) -> None:
    missing = [name.upper() for name in REQUIRED_ENV_KEYS if getattr(settings, name) is None]
    if missing:
        raise ConfigError(
            f".env 에 값이 없습니다: {', '.join(missing)}\n→ docs/SETUP.md §7 ~ 9 대로 발급해 .env 에 넣으세요"
        )


def run_collect(
    settings: Settings,
    *,
    trigger_type: Trigger,
    transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    sleep: Callable[[float], None] = time.sleep,
    phrase_source: Callable[[], PhraseSource] = PhraseExtractor,
    agent_factory: AgentFactory | None = None,
) -> CollectOutcome:
    require_collect_keys(settings)
    secrets = settings.secret_values()
    connection = connect(settings.paths.db_file)
    try:
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=secrets, now=now)
        run_id = start_run(
            connection,
            run_key=run_key,
            command=COMMAND_COLLECT,
            trigger_type=trigger_type,
            started_at=iso(started),
        )
        run_log.event("collect", "start", run_key=run_key, trigger_type=trigger_type)
        summary: CollectSummary | None = None
        error: str | None = None
        exit_code = 1
        try:
            summary, error = collect_in_run(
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
            exit_code = 0 if error is None else 1
        except BaseException as exc:
            error = mask_secrets(f"{type(exc).__name__}: {exc}", secrets)
            run_log.event("collect", "crashed", error=error)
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
                    "collect": None if summary is None else summary.as_dict(),
                    "calls": calls,
                    "agent_calls": agent_calls,
                    "error": error,
                },
            )
            run_log.event("collect", "finish", exit_code=exit_code, calls=calls, agent_calls=agent_calls, error=error)
        return CollectOutcome(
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


def holiday_queries(
    connection: sqlite3.Connection,
    table: Mapping[Topic, Mapping[str, Sequence[str]]],
    *,
    today: date,
    horizon_days: int,
) -> dict[Topic, list[str]]:
    starting = events_starting(connection, start_from=today, start_to=horizon_last_day(today, horizon_days))
    names = [item.event.name for item in starting if item.event.kind == "holiday"]
    found: dict[Topic, list[str]] = {}
    for topic, by_holiday in table.items():
        queries = [
            query
            for holiday, listed in by_holiday.items()
            if any(holiday in name for name in names)
            for query in listed
        ]
        if queries:
            found[topic] = queries
    return found


def collect_in_run(
    settings: Settings,
    connection: sqlite3.Connection,
    run_id: int,
    run_log: RunLog,
    *,
    transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    sleep: Callable[[float], None] = time.sleep,
    phrase_source: Callable[[], PhraseSource] = PhraseExtractor,
    agent_factory: AgentFactory | None = None,
) -> tuple[CollectSummary | None, str | None]:
    agent = (agent_factory or claude_agent_factory(settings))(connection, run_id, run_log)
    config = settings.collector
    secrets = settings.secret_values()
    today = now().date()
    holidays = holiday_queries(
        connection, config.holiday_news_queries, today=today, horizon_days=settings.season.horizon_days
    )
    if holidays:
        run_log.event("collect", "holiday_queries", queries=holidays)
    with httpx.Client(timeout=config.request_timeout_seconds, transport=transport) as client:
        caller = ApiCaller(
            client,
            DbCallLog(connection, run_id, run_log),
            call_limits(config.limits),
            now=now,
            known_secrets=secrets,
            sleep=sleep,
        )
        auth = ApiHubAuth(_required(settings, "naver_client_id"), _required(settings, "naver_client_secret"))
        sources = Sources(
            searchad=SearchAdClient(
                caller,
                customer_id=_required(settings, "naver_ad_customer_id"),
                api_key=_required(settings, "naver_ad_api_key"),
                secret_key=_required(settings, "naver_ad_secret_key"),
                interval_seconds=config.limits.searchad_interval_seconds,
                retry_wait_seconds=config.limits.searchad_retry_wait_seconds,
                sleep=sleep,
            ),
            search=NaverSearchClient(caller, auth),
            datalab=DatalabClient(caller, auth),
            ecos=None if settings.ecos_api_key is None else EcosClient(caller, settings.ecos_api_key),
            phrases=phrase_source(),
            agent=agent,
            gov24=(
                None
                if settings.data_go_kr_service_key is None
                else Gov24Client(caller, settings.data_go_kr_service_key)
            ),
        )
        collector = Collector(
            config, sources, connection, run_log, today=today, now=now, run_id=run_id, holiday_queries=holidays
        )
        try:
            return collector.run(), None
        except CollectorError as exc:
            if exc.kind is not FailureKind.AUTH:
                raise RuntimeError(
                    f"내부 불변조건 위반: 인증 실패가 아닌 수집 오류가 흐름 밖으로 나옴 ({exc})"
                ) from exc
            return None, (
                f"인증에 실패해 수집을 멈췄습니다 — {exc}\n→ .env 의 키 값과 콘솔의 API 사용 설정을 확인하세요"
            )


def _required(settings: Settings, name: str) -> SecretStr:
    value = getattr(settings, name)
    if not isinstance(value, SecretStr):
        raise RuntimeError(f"내부 불변조건 위반: require_collect_keys 뒤에 {name} 이 비어 있음")
    return value


def _count_by(connection: sqlite3.Connection, query: str, run_id: int) -> dict[str, int]:
    rows = connection.execute(query, (run_id,)).fetchall()
    return {str(row[0]): int(row[1]) for row in sorted(rows, key=lambda row: str(row[0]))}
