"""`blog run` 한 번 — 사전 점검 · 잠금 · 주 1회 백업 · 수집 · 선정 · 글마다 작성 · 다 쓴 뒤 임시저장 · 요약 알림
(DESIGN §7.9 · §9).

수집 · 작성은 `blog collect` · `blog write` 와 같은 본문을 실행 기록(runs) 하나 · 실행 폴더 하나 안에서 부른다.
수집이 실패해도 이전에 수집한 후보로 이어서 쓴다 — API 하나가 흔들린 날에도 그날 글을 지킨다 (D112).
"""

import random
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from blog_auto.agent.accounts import AccountError, account_tokens
from blog_auto.agent.billing_guard import BillingGuardError, ensure_no_api_key
from blog_auto.browser.chrome import quit_running
from blog_auto.clock import iso, now_kst
from blog_auto.collector.command import AgentFactory, collect_in_run, require_collect_keys
from blog_auto.collector.phrases import PhraseExtractor
from blog_auto.collector.pipeline import PhraseSource
from blog_auto.config import ConfigError, Settings
from blog_auto.db.connection import DatabaseError, connect
from blog_auto.db.maintenance import backup, backup_path, has_backup_on
from blog_auto.db.runs import finish_run, run_agent_calls, start_run
from blog_auto.doctor import Status, check_key_file
from blog_auto.lock import LockError, lock_path, run_lock
from blog_auto.masking import mask_secrets
from blog_auto.notify.message import CollectReport, RunReport, crash_message, refusal_message, summary_message
from blog_auto.notify.quiet import quiet_window
from blog_auto.notify.telegram import NotifyError, Sender, telegram_sender
from blog_auto.publisher.save import ChromeQuitter, DriverFactory
from blog_auto.runlog import RunLog, new_run_key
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
Trigger = Literal["MANUAL", "SCHEDULE"]
SenderFactory = Callable[[Settings], Sender | None]


@dataclass(frozen=True)
class RunRequest:
    count: int | None  # None 이면 설정의 daily_drafts
    save: bool
    trigger: Trigger


@dataclass(frozen=True)
class RunDeps:
    """바깥과 닿는 것 — 테스트는 가짜로 바꾼다. 기본값이 실제 호출."""

    now: Callable[[], datetime] = now_kst
    sender_factory: SenderFactory = telegram_sender
    collect_transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    phrase_source: Callable[[], PhraseSource] = PhraseExtractor
    keyword_agent_factory: AgentFactory | None = None
    caller_factory: CallerFactory | None = None
    painter_factory: PainterFactory | None = None
    driver_factory: DriverFactory | None = None
    chrome_quitter: ChromeQuitter = quit_running
    link_transport: httpx.BaseTransport | None = None
    rng: random.Random | None = None


@dataclass
class RunOutcome:
    exit_code: int
    refused: str | None = None  # 시작하지 않은 까닭 — 실행 기록도 없다
    run_key: str | None = None
    run_dir: Path | None = None
    collect: CollectReport | None = None
    write: WriteOutcome | None = None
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
        # 알림을 켰는데 값이 없음 — 거부를 알릴 길도 없어 화면 · launchd 로그에만 남는다
        return RunOutcome(exit_code=1, refused=str(exc))
    count = settings.run.daily_drafts if request.count is None else request.count
    refusal = _preflight(settings, request, environ, count)
    if refusal is not None:
        return _refuse(settings, request, sender, refusal, used.now)
    try:
        with run_lock(lock_path(settings.paths.home_dir)):
            return _run(settings, request, count, sender, used)
    except LockError as exc:
        return _refuse(settings, request, sender, str(exc), used.now)


def _preflight(settings: Settings, request: RunRequest, environ: Mapping[str, str], count: int) -> str | None:
    try:
        ensure_no_api_key(environ)
    except BillingGuardError as exc:
        return str(exc)
    if settings.agent.accounts:
        try:
            account_tokens(settings.agent.token_file, settings.agent.accounts)
        except AccountError as exc:
            return f"Claude 계정 — {exc}"
    else:
        status, detail = check_key_file(settings.agent.token_file)
        if status is not Status.OK:
            return f"Claude 키 파일 — {detail}"
    if request.trigger == "SCHEDULE" and settings.run.daily_drafts == 0:
        return (
            "설정의 daily_drafts 가 0 이라 예약 실행을 하지 않습니다"
            " → 켜려면 config/config.toml 의 [run] daily_drafts 를 1 이상으로"
        )
    if count < 1:
        return "쓸 편수가 0 입니다 → --count N 을 주거나 config/config.toml 의 [run] daily_drafts 를 1 이상으로"
    return None


def _refuse(
    settings: Settings, request: RunRequest, sender: Sender | None, reason: str, now: Callable[[], datetime]
) -> RunOutcome:
    # 예약 실행은 화면을 보는 사람이 없어 알린다. 수동 실행은 화면에 나온다
    notify_error = None
    if request.trigger == "SCHEDULE":
        notify_error = _notify(sender, settings, lambda: refusal_message(request.trigger, now(), reason), now)
    return RunOutcome(exit_code=1, refused=reason, notify_error=notify_error)


def _run(settings: Settings, request: RunRequest, count: int, sender: Sender | None, deps: RunDeps) -> RunOutcome:
    now = deps.now
    secrets = settings.secret_values()
    connection = connect(settings.paths.db_file)
    try:
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=secrets, now=now)
        run_id = start_run(
            connection, run_key=run_key, command=COMMAND_RUN, trigger_type=request.trigger, started_at=iso(started)
        )
        run_log.event("run", "start", count=count, save=request.save, trigger_type=request.trigger)
        outcome = RunOutcome(exit_code=1, run_key=run_key, run_dir=run_log.run_dir)
        write = WriteOutcome(run_key=run_key, run_dir=run_log.run_dir)
        crash: str | None = None
        try:
            outcome.backup = _weekly_backup(settings, connection, started, run_log, outcome.warnings)
            outcome.collect = _collect(settings, connection, run_id, run_log, deps)
            write_in_run(
                settings,
                WriteRequest(keyword=None, pick=count, fmt=None, tone=None, save=request.save),
                connection,
                run_id,
                run_log,
                write,
                caller_factory=deps.caller_factory,
                painter_factory=deps.painter_factory,
                driver_factory=deps.driver_factory,
                transport=deps.link_transport,
                now=now,
                rng=deps.rng,
                # 밤에는 사람이 창을 쓰지 않는다고 보고 켜 둔 전용 크롬을 끔 — 낮의 수동 실행은 멈춤 (D119)
                chrome_quitter=deps.chrome_quitter if request.trigger == "SCHEDULE" else None,
            )
            outcome.write = write
        except Exception as exc:
            crash = mask_secrets(f"{type(exc).__name__}: {exc}", secrets)
            run_log.event("run", "crashed", error=crash)
            raise
        finally:
            write.usage = run_agent_calls(connection, run_id)
            collect = outcome.collect
            if outcome.write is not None and collect is not None:
                written = write_exit_code(write, save=request.save) == 0
                outcome.exit_code = 0 if collect.error is None and written else 1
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
                )
                outcome.notify_error = _notify(sender, settings, lambda: summary_message(report), now)
            elif crash is not None:
                error = crash
                outcome.notify_error = _notify(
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
    """설정한 요일의 첫 실행에서만 — 그날 백업 파일이 이미 있으면(수동 `blog db backup` 포함) 건너뛴다."""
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
        # 수집이 무엇으로 멈춰도 이전 후보로 쓴다 (D112) — 까닭은 알림 · 실행 로그에
        error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
        run_log.event("run", "collect_crashed", error=error)
        return CollectReport(stored=None, warnings=(), error=error, urgent=False)
    if summary is None:
        # 돌려주는 오류는 API 인증 실패뿐이다 (collect_in_run)
        return CollectReport(stored=None, warnings=(), error=error, urgent=True)
    stored = sum(topic.stored for topic in summary.topics.values())
    return CollectReport(stored=stored, warnings=tuple(summary.warnings), error=error, urgent=error is not None)


def _notify(
    sender: Sender | None, settings: Settings, build: Callable[[], str], now: Callable[[], datetime]
) -> str | None:
    """보내지 못해도 실행 결과는 바꾸지 않는다 — 까닭을 돌려주면 실행 기록 · 화면에 남긴다.

    문구도 여기서 만든다 — 실행을 닫는 finally 안이라, 문구를 만들다 죽으면 끝 기록이 남지 않는다.
    """
    if sender is None:
        return None
    try:
        sender.send(build(), silent=quiet_window(now(), settings.notify).quiet)
    except Exception as exc:
        return mask_secrets(f"알림을 보내지 못했습니다 — {type(exc).__name__}: {exc}", settings.secret_values())
    return None


def _run_summary(
    outcome: RunOutcome, write: WriteOutcome, settings: Settings, count: int, request: RunRequest, crash: str | None
) -> dict[str, Any]:
    collect = outcome.collect
    return {
        "count": count,
        "save": request.save,
        "backup": None if outcome.backup is None else str(outcome.backup),
        "warnings": outcome.warnings,
        "collect": None
        if collect is None
        else {"stored": collect.stored, "warnings": list(collect.warnings), "error": collect.error},
        "write": write_summary(write, settings.paths.runs_dir),
        "notify_error": outcome.notify_error,
        "error": crash,
    }
