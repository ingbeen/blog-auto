import os
import random
import sqlite3
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from blog_auto.agent.calls import AgentStepError, StepCaller
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.pool import step_caller
from blog_auto.agent.prompts import render_prompt, topic_policy
from blog_auto.clock import iso, now_kst
from blog_auto.config import Settings, Topic
from blog_auto.db.connection import connect
from blog_auto.db.keywords import ensure_keyword
from blog_auto.db.posts import STATUS_DRAFTED, recent_posts
from blog_auto.db.runs import AgentCallUsage, Trigger, finish_run, run_agent_calls, start_run
from blog_auto.fileio import write_json
from blog_auto.gates.banned import load_banned_rules
from blog_auto.gates.sources import LINK_CHECK_AGENT, UrlChecker
from blog_auto.images.photo import PhotoMakerFactory, cloudflare_photo_maker
from blog_auto.masking import mask_secrets
from blog_auto.models import SelectResult
from blog_auto.publisher.save import (
    ChromeQuitter,
    DriverFactory,
    SaveOutcome,
    SaveReport,
    SaveTarget,
    TargetError,
    load_target,
    save_posts,
)
from blog_auto.runlog import RunLog, new_run_key
from blog_auto.season.board import load_board
from blog_auto.season.refresh import due_sources
from blog_auto.style.sample import load_reference_texts
from blog_auto.style_packs import STYLE_PACKS_DIR
from blog_auto.writer.assemble import ChromePainter, Painter
from blog_auto.writer.caller import call_with_retry
from blog_auto.writer.drafting import chart_series_info, load_style
from blog_auto.writer.post import STOP_KINDS, PostOutcome, WriteRun, write_post
from blog_auto.writer.recent import load_recent
from blog_auto.writer.select import (
    STEP_SELECT,
    TOPICS,
    Candidate,
    Pick,
    accept_selection,
    candidate_pool,
    manual_candidate,
    season_pool,
    select_variables,
)
from blog_auto.writer.titles import blog_title_search

COMMAND_WRITE = "WRITE"
CallerFactory = Callable[[sqlite3.Connection, int, RunLog], StepCaller]
PainterFactory = Callable[[Settings, sqlite3.Connection], Painter]


@dataclass(frozen=True)
class WriteRequest:
    keyword: str | None
    pick: int
    fmt: Topic | None
    tone: str | None
    save: bool


@dataclass
class WriteOutcome:
    run_key: str
    run_dir: Path
    exit_code: int = 1
    posts: list[PostOutcome] = field(default_factory=list)
    select_problems: list[str] = field(default_factory=list)
    season_due: list[str] = field(default_factory=list)
    not_started: list[str] = field(default_factory=list)
    usage: list[AgentCallUsage] = field(default_factory=list)
    saves: SaveReport | None = None
    error: str | None = None
    stop_kind: FailureKind | None = None


def run_write(
    settings: Settings,
    request: WriteRequest,
    *,
    trigger_type: Trigger,
    caller_factory: CallerFactory | None = None,
    painter_factory: PainterFactory | None = None,
    photo_factory: PhotoMakerFactory | None = None,
    driver_factory: DriverFactory | None = None,
    transport: httpx.BaseTransport | None = None,
    api_transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    rng: random.Random | None = None,
    exclude_recent: Collection[str] = (),
) -> WriteOutcome:
    if request.keyword is None and request.pick < 1:
        raise ValueError(f"--pick 은 1 이상이어야 합니다 (받은 값: {request.pick})")
    secrets = settings.secret_values()
    connection = connect(settings.paths.db_file)
    try:
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=secrets, now=now)
        run_id = start_run(
            connection,
            run_key=run_key,
            command=COMMAND_WRITE,
            trigger_type=trigger_type,
            started_at=iso(started),
        )
        outcome = WriteOutcome(run_key=run_key, run_dir=run_log.run_dir)
        run_log.event("write", "start", request=asdict(request), trigger_type=trigger_type)
        try:
            write_in_run(
                settings,
                request,
                connection,
                run_id,
                run_log,
                outcome,
                caller_factory=caller_factory,
                painter_factory=painter_factory,
                photo_factory=photo_factory,
                driver_factory=driver_factory,
                transport=transport,
                api_transport=api_transport,
                now=now,
                rng=rng,
                exclude_recent=exclude_recent,
            )
        except BaseException as exc:
            outcome.error = mask_secrets(f"{type(exc).__name__}: {exc}", secrets)
            run_log.event("write", "crashed", error=outcome.error)
            raise
        finally:
            outcome.usage = run_agent_calls(connection, run_id)
            outcome.exit_code = write_exit_code(outcome, save=request.save)
            summary = write_summary(outcome, settings.paths.runs_dir)
            finish_run(connection, run_id, finished_at=iso(now()), exit_code=outcome.exit_code, summary=summary)
            run_log.event("write", "finish", exit_code=outcome.exit_code, error=outcome.error)
        return outcome
    finally:
        connection.close()


def write_in_run(
    settings: Settings,
    request: WriteRequest,
    connection: sqlite3.Connection,
    run_id: int,
    run_log: RunLog,
    outcome: WriteOutcome,
    *,
    caller_factory: CallerFactory | None = None,
    painter_factory: PainterFactory | None = None,
    photo_factory: PhotoMakerFactory | None = None,
    driver_factory: DriverFactory | None = None,
    transport: httpx.BaseTransport | None = None,
    api_transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    rng: random.Random | None = None,
    chrome_quitter: ChromeQuitter | None = None,
    exclude_recent: Collection[str] = (),
) -> None:
    make_caller = caller_factory or claude_caller(settings)
    try:
        painter = (painter_factory or ChromePainter)(settings, connection)
        try:
            _write(
                settings,
                request,
                outcome,
                connection=connection,
                run_id=run_id,
                run_log=run_log,
                make_caller=make_caller,
                painter=painter,
                photo_factory=photo_factory or cloudflare_photo_maker,
                transport=transport,
                api_transport=api_transport,
                now=now,
                rng=rng,
                exclude_recent=exclude_recent,
            )
        finally:
            painter.close()
        if request.save:
            outcome.saves = _save_drafted(
                settings, connection, run_id, run_log, outcome.posts, driver_factory, now, chrome_quitter
            )
    except AgentStepError as exc:
        outcome.error = mask_secrets(f"선정 단계 실패({exc.kind}) — {exc}", settings.secret_values())
        outcome.stop_kind = exc.kind


def write_exit_code(outcome: WriteOutcome, *, save: bool) -> int:
    drafted = sum(post.status == STATUS_DRAFTED for post in outcome.posts)
    saved = not save or (outcome.saves is not None and outcome.saves.all_saved)
    written = outcome.error is None and drafted == len(outcome.posts) > 0
    return 0 if written and saved else 1


def write_summary(outcome: WriteOutcome, runs_dir: Path) -> dict[str, Any]:
    return {
        "posts": [_post_summary(post, runs_dir) for post in outcome.posts],
        "select_problems": outcome.select_problems,
        "season_due": outcome.season_due,
        "not_started": outcome.not_started,
        "saves": None if outcome.saves is None else _saves_summary(outcome.saves),
        "error": outcome.error,
        "stop_kind": outcome.stop_kind,
    }


def _write(
    settings: Settings,
    request: WriteRequest,
    outcome: WriteOutcome,
    *,
    connection: sqlite3.Connection,
    run_id: int,
    run_log: RunLog,
    make_caller: CallerFactory,
    painter: Painter,
    photo_factory: PhotoMakerFactory,
    transport: httpx.BaseTransport | None,
    api_transport: httpx.BaseTransport | None,
    now: Callable[[], datetime],
    rng: random.Random | None,
    exclude_recent: Collection[str],
) -> None:
    caller = make_caller(connection, run_id, run_log)
    try:
        style = load_style(tone=request.tone or settings.style.tone, format_pack=settings.style.format_pack)
        rules = load_banned_rules()
    except ValueError as exc:
        outcome.error = str(exc)
        return
    policy = topic_policy()
    moment = now()
    today = moment.date()
    picks = _select(settings, request, connection, run_log, caller, policy, moment, outcome)
    if not picks:
        return
    since = iso(moment - timedelta(days=settings.gates.similarity_recent_days))
    recent = [post for post in recent_posts(connection, since=since) if post.post_dir not in exclude_recent]
    texts, problems = load_recent(settings.paths.runs_dir, recent)
    for problem in problems:
        run_log.event("write", "recent_unreadable", problem=problem)
    references, reference_problems = load_reference_texts(STYLE_PACKS_DIR)
    for problem in reference_problems:
        run_log.event("write", "reference_unreadable", problem=problem)
    with (
        httpx.Client(
            follow_redirects=True,
            timeout=settings.gates.url_timeout_seconds,
            headers={"User-Agent": LINK_CHECK_AGENT},
            transport=transport,
        ) as client,
        httpx.Client(timeout=settings.collector.request_timeout_seconds, transport=api_transport) as api_client,
    ):
        run = WriteRun(
            settings=settings,
            connection=connection,
            run_id=run_id,
            run_log=run_log,
            caller=caller,
            url_checker=UrlChecker(client),
            today=today,
            now=now,
            rng=rng or random.Random(),
            style=style,
            rules=rules,
            charts=chart_series_info(connection, settings.collector.ecos_series),
            recent=texts,
            references=references,
            topic_policy=policy,
            painter=painter,
            title_search=blog_title_search(
                settings, api_client, connection=connection, run_id=run_id, run_log=run_log, now=now
            ),
            photo_maker=photo_factory(settings, connection, run_id, run_log, now),
        )
        for number, pick in enumerate(picks, start=1):
            keyword_id = pick.candidate.keyword_id or ensure_keyword(
                connection, keyword=pick.candidate.keyword, topic=pick.format.upper(), now=iso(now())
            )
            post = write_post(run, pick, keyword_id, number)
            outcome.posts.append(post)
            if post.failure in STOP_KINDS:
                outcome.not_started = [later.candidate.keyword for later in picks[number:]]
                outcome.error = f"{post.failure} 실패로 남은 글을 멈췄습니다 — {post.reason}"
                outcome.stop_kind = post.failure
                return


def _select(
    settings: Settings,
    request: WriteRequest,
    connection: sqlite3.Connection,
    run_log: RunLog,
    caller: StepCaller,
    policy: str,
    moment: datetime,
    outcome: WriteOutcome,
) -> list[Pick]:
    today = moment.date()
    recent_since = iso(moment - timedelta(days=settings.writer.select_recent_days))
    season_max = money_max = 0
    if request.keyword is not None:
        candidates: list[Candidate] = [manual_candidate(connection, request.keyword.strip(), request.fmt)]
        count = 1
    else:
        candidates = candidate_pool(
            connection,
            topics=settings.collector.topics,
            per_topic=request.pick * settings.writer.candidate_multiplier,
            today=today,
            days=settings.writer.select_candidate_days,
            evergreen_topics=settings.writer.evergreen_topics,
            skip_terms=settings.writer.evergreen_skip_terms,
        )
        count = request.pick
        season_max = min(settings.writer.season_posts_max, count)
        money_max = min(settings.writer.money_posts_max, count)
        if season_max or money_max:
            board = load_board(connection, settings.season, today=today, recent_since=recent_since)
            candidates += season_pool(
                board,
                window_max=count * settings.writer.candidate_multiplier,
                season_max=season_max,
                money_max=money_max,
            )
            outcome.season_due = due_sources(connection, settings.season, today=today).labels()
    if not candidates:
        days = settings.writer.select_candidate_days
        outcome.error = (
            f"최근 {days}일 수집에 NEW 후보가 없고 쓸 시즌 글감도 없습니다"
            " → blog collect · blog season --refresh 로 먼저 받으세요"
        )
        return []
    choosable = TOPICS if request.keyword is not None else settings.collector.topics
    recent = recent_posts(connection, since=recent_since)
    prompt = render_prompt(
        "select.md",
        **select_variables(
            candidates,
            count=count,
            today=today,
            recent=recent,
            topic_policy=policy,
            formats=settings.formats,
            themes=settings.blog.themes,
            fixed_format=request.fmt,
            choosable=choosable,
            season_max=season_max,
            money_max=money_max,
        ),
    )
    result, session_id = call_with_retry(
        caller,
        STEP_SELECT,
        settings.agent.steps.select,
        prompt,
        SelectResult,
        raw_dir=run_log.run_dir / "raw" / "agent",
        post_id=None,
        max_retries=settings.writer.other_max_retries,
        log=run_log,
    )
    picks, problems = accept_selection(
        result,
        candidates,
        count=count,
        fixed_format=request.fmt,
        choosable=choosable,
        season_max=season_max,
        money_max=money_max,
        themes=settings.blog.themes,
    )
    outcome.select_problems = problems
    write_json(
        run_log.run_dir / "select.json",
        {
            "session_id": session_id,
            "candidates": [asdict(candidate) for candidate in candidates],
            "result": result.model_dump(mode="json"),
            "picks": [asdict(pick) for pick in picks],
            "problems": problems,
        },
    )
    run_log.event("write", "selected", picks=[pick.candidate.keyword for pick in picks], problems=problems)
    if not picks:
        rejected = "; ".join(f"{entry.id} {entry.reason} — {entry.note}" for entry in result.rejected)
        outcome.error = f"선정 단계가 고른 글이 없습니다 — {rejected or '사유 없음'}"
    return picks


def _save_drafted(
    settings: Settings,
    connection: sqlite3.Connection,
    run_id: int,
    run_log: RunLog,
    posts: list[PostOutcome],
    driver_factory: DriverFactory | None,
    now: Callable[[], datetime],
    chrome_quitter: ChromeQuitter | None,
) -> SaveReport:
    targets: list[SaveTarget] = []
    refused: list[SaveOutcome] = []
    for post in posts:
        if post.status != STATUS_DRAFTED:
            continue
        try:
            targets.append(load_target(post.post_dir, runs_dir=settings.paths.runs_dir, connection=connection))
        except TargetError as exc:
            refused.append(
                SaveOutcome(
                    post.post_dir, post.title or post.keyword, "FAILED", failure=FailureKind.QUALITY, reason=str(exc)
                )
            )
            run_log.event("save", "refused", post_id=post.post_id, reason=str(exc))
    report = save_posts(
        settings,
        connection,
        run_id=run_id,
        run_log=run_log,
        targets=targets,
        confirm=None,
        driver_factory=driver_factory,
        now=now,
        chrome_quitter=chrome_quitter,
    )
    report.outcomes = refused + report.outcomes
    return report


def _saves_summary(report: SaveReport) -> dict[str, Any]:
    return {
        "error": report.error,
        "closed_chrome": report.closed_chrome,
        "outcomes": [
            {"title": outcome.title, "result": outcome.result, "failure": outcome.failure, "reason": outcome.reason}
            for outcome in report.outcomes
        ],
    }


def claude_caller(settings: Settings, *, five_hour_max: float | None = None) -> CallerFactory:
    def build(connection: sqlite3.Connection, run_id: int, run_log: RunLog) -> StepCaller:
        return step_caller(
            settings.agent,
            connection=connection,
            run_id=run_id,
            run_log=run_log,
            environ=os.environ,
            known_secrets=settings.secret_values(),
            now=now_kst,
            five_hour_max=five_hour_max,
        )

    return build


def _post_summary(post: PostOutcome, runs_dir: Path) -> dict[str, Any]:
    return {
        "post_id": post.post_id,
        "keyword": post.keyword,
        "format": post.format,
        "status": post.status,
        "reason": post.reason,
        "title": post.title,
        "rewrites": post.rewrites,
        "post_dir": post.post_dir.relative_to(runs_dir).as_posix(),
        "revised_reviews": post.revised_reviews,
        "fixed_findings": post.fixed_findings,
        "kept_reviews": post.kept_reviews,
    }
