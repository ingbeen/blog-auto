import json
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Annotated, get_args

import typer
from rich.console import Console
from rich.table import Column, Table
from rich.text import Text

from blog_auto import doctor as doctor_checks
from blog_auto.agent.accounts import AccountError, account_overview, active_account, list_accounts, use_account
from blog_auto.agent.billing_guard import BillingGuardError
from blog_auto.agent.isolation import probe_isolation
from blog_auto.browser import chrome
from blog_auto.clock import now_kst
from blog_auto.collector.command import CollectOutcome, require_collect_keys, run_collect
from blog_auto.commenter.command import run_comment
from blog_auto.commenter.flow import BUDDY_LABELS, CommentReport
from blog_auto.config import DEFAULT_ENV_FILE, ConfigError, Settings, Topic, as_topic, load_settings
from blog_auto.db.connection import DatabaseError, connect, open_existing
from blog_auto.db.keywords import TrendRow, query_trends
from blog_auto.db.maintenance import backup as backup_db
from blog_auto.db.maintenance import backup_path, export_table
from blog_auto.db.runs import AgentCallUsage, Trigger
from blog_auto.lock import LockError, lock_path, run_lock
from blog_auto.masking import mask_secrets
from blog_auto.notify.message import (
    Alert,
    collect_failures,
    comment_failures,
    comment_run_message,
    crash_failure,
    failure_alert,
    fetched_summary,
    refusal_message,
    reply_line,
    scrape_failures,
    season_failures,
    theme_line,
    trial_message,
    write_failures,
)
from blog_auto.notify.quiet import quiet_window
from blog_auto.notify.telegram import NotifyError, deliver_alert, telegram_sender
from blog_auto.publisher.command import run_save
from blog_auto.publisher.save import SaveReport
from blog_auto.run import RunOutcome, RunRequest, run_pipeline
from blog_auto.schedule import (
    COMMENT_JOB,
    RUN_JOB,
    SCRAPE_JOB,
    Job,
    ScheduleError,
    ScheduleStatus,
    build_plist,
    gui_domain,
    launch_agents_dir,
    run_command,
    schedule_paths,
    window_end,
)
from blog_auto.schedule import install as install_schedule
from blog_auto.schedule import remove as remove_schedule
from blog_auto.schedule import status as schedule_status
from blog_auto.scrape.command import ScrapeOutcome, run_scrape
from blog_auto.season.board import ORIGIN_LABELS, STATE_LABELS, SeasonBoard
from blog_auto.season.command import SeasonRefreshOutcome, run_season_refresh, season_status
from blog_auto.season.refresh import SeasonDue
from blog_auto.style.command import ExtractRequest, run_analyze, run_extract, run_sticker_check
from blog_auto.style_packs import STYLE_PACKS_DIR
from blog_auto.writer.command import WriteOutcome, WriteRequest, run_write
from blog_auto.writer.rewrite import RewriteSourceError, load_rewrite_source, run_rewrite

app = typer.Typer(no_args_is_help=True, add_completion=False)
chrome_app = typer.Typer(no_args_is_help=True, help="블로그 전용 크롬 프로필")
app.add_typer(chrome_app, name="chrome")
db_app = typer.Typer(no_args_is_help=True, help="DB 백업 · 내보내기")
app.add_typer(db_app, name="db")
style_app = typer.Typer(no_args_is_help=True, help="스타일 팩 — 남의 글 추출 · 분석")
app.add_typer(style_app, name="style")
notify_app = typer.Typer(no_args_is_help=True, help="텔레그램 알림")
app.add_typer(notify_app, name="notify")
schedule_app = typer.Typer(
    no_args_is_help=True,
    help=(
        "launchd 예약 실행 — 매일 설정의 run.post_schedule_time 에 글(blog post)."
        " --comment 면 댓글(blog comment)을 run.comment_schedule_time,"
        " --scrape 면 뉴스 홈 스크래핑을 scrape.schedule_time"
    ),
)
app.add_typer(schedule_app, name="schedule")
account_app = typer.Typer(no_args_is_help=True, help="Claude 계정 — 계정마다 토큰을 저장해 두고 바꿔 쓴다")
app.add_typer(account_app, name="account")
RATE_STATUS = {"allowed": "허용", "allowed_warning": "경고 — 한도에 가까움", "rejected": "막힘 — 지금은 호출이 거부됨"}

TOPICS = get_args(Topic)
STATUSES = ("NEW", "USED", "SKIPPED", "EXCLUDED", "ALL")
EXPORT_FORMATS = ("csv", "json")
TRIGGERS = ("manual", "schedule")

_STATUS_STYLES = {
    doctor_checks.Status.OK: "green",
    doctor_checks.Status.FAIL: "bold red",
    doctor_checks.Status.SKIPPED: "yellow",
}


@app.callback()
def main() -> None:
    """네이버 블로그 정보성 글 자동화 — 임시저장까지 (발행은 사람이 한다)."""


@contextmanager
def _exit_on(console: Console, *errors: type[Exception]) -> Iterator[None]:
    try:
        yield
    except errors as exc:
        console.print(Text(str(exc)))
        raise typer.Exit(code=1) from exc


@contextmanager
def _alert_on_crash(
    console: Console,
    settings: Settings,
    command: str,
    *,
    ignore: tuple[type[Exception], ...] = (),
    trigger: Trigger = "MANUAL",
) -> Iterator[None]:
    try:
        yield
    except Exception as exc:
        if not isinstance(exc, ignore):
            error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
            alert = crash_failure(error, settings.paths.runs_dir)
            _alert(console, settings, command, alert, usage=None, run_dir=None, trigger=trigger)
        raise


def _alert(
    console: Console,
    settings: Settings,
    command: str,
    alert: Alert,
    *,
    usage: Sequence[AgentCallUsage] | None,
    run_dir: Path | None,
    trigger: Trigger = "MANUAL",
) -> None:
    if not alert.lines:
        return
    moment = now_kst()
    error = deliver_alert(
        settings,
        telegram_sender,
        lambda: failure_alert(
            command=command, moment=moment, alert=alert, usage=usage, run_dir=run_dir, trigger=trigger
        ),
        now_kst,
    )
    if error is not None:
        console.print(Text(f"[알림] {error}"))


@app.command()
def doctor() -> None:
    """환경을 점검한다. 하나라도 정상이 아니면 종료 코드 1."""
    results = doctor_checks.run_checks(
        environ=os.environ,
        load_settings=load_settings,
        env_file=DEFAULT_ENV_FILE,
        read_version=partial(doctor_checks.read_claude_version, environ=os.environ),
        probe_isolation=lambda settings: probe_isolation(
            settings.agent, environ=os.environ, known_secrets=settings.secret_values()
        ),
    )
    table = Table("점검", "결과", "내용")
    for result in results:
        table.add_row(result.name, Text(result.status, style=_STATUS_STYLES[result.status]), Text(result.detail))
    console = Console()
    console.print(table)
    not_ok = [result for result in results if result.status is not doctor_checks.Status.OK]
    if not_ok:
        console.print(f"정상이 아닌 항목 {len(not_ok)}건 — 위 「내용」대로 고친 뒤 다시 실행하세요")
        raise typer.Exit(code=1)


@app.command()
def usage(
    all_accounts: Annotated[bool, typer.Option("--all", help="저장된 계정마다 잰다 (계정마다 짧은 호출 1번)")] = False,
) -> None:
    """지금 계정의 5시간 · 7일 한도 사용률과 다시 차는 시각 — 짧은 실제 호출 1번."""
    console = Console()
    with _exit_on(console, ConfigError):
        settings = load_settings()
    token_file = settings.agent.token_file
    if all_accounts:
        accounts = list_accounts(token_file)
        if not accounts:
            console.print("저장된 계정이 없습니다 → docs/SETUP.md §3")
            raise typer.Exit(code=1)
        targets = [(account.name + (" (지금 계정)" if account.active else ""), account.path) for account in accounts]
    else:
        name = active_account(token_file)
        targets = [(f"{name} (지금 계정)" if name else f"키 파일 {token_file}", token_file)]
    measured = [_print_usage(console, label, settings, path) for label, path in targets]
    if not all(measured):
        raise typer.Exit(code=1)


@account_app.command("list")
def account_list() -> None:
    """우선순위(설정의 agent.accounts) · 쉬는 계정 · 지금 계정 — 우선순위에 문제가 있으면 종료 코드 1."""
    console = Console()
    with _exit_on(console, ConfigError):
        settings = load_settings()
    token_file = settings.agent.token_file
    overview = account_overview(token_file, settings.agent.accounts)
    if overview.order:
        console.print(Text("우선순위 (설정 [agent] accounts)"))
        for number, account in enumerate(overview.order, 1):
            problem = "" if account.problem is None else f"  [문제] {account.problem}"
            console.print(Text(f"  {number}. {account.name}{problem}"))
        console.print(Text(f"쉬는 계정 (토큰은 있고 우선순위에 없음): {', '.join(overview.resting) or '없음'}"))
    else:
        console.print(Text("우선순위 (설정 [agent] accounts): 비어 있음 — 실행은 지금 계정 하나로 한다"))
        console.print(Text(f"저장된 계정: {', '.join(overview.resting) or '없음 → docs/SETUP.md §3'}"))
    console.print(Text(f"지금 계정 (doctor · usage): {overview.active or '없음'}"))
    if overview.active is None and token_file.exists():
        console.print(Text(f"[주의] 키 파일이 계정 링크가 아닙니다: {token_file} → docs/SETUP.md §3"))
    if any(account.problem is not None for account in overview.order):
        console.print(Text("이대로면 blog run · blog post 가 시작을 거부합니다 → 위 [문제] 를 고치세요"))
        raise typer.Exit(code=1)


@account_app.command("use")
def account_use(name: Annotated[str, typer.Argument(help="계정 이름 — blog account list")]) -> None:
    """키 파일을 그 계정의 토큰으로 바꾸고 사용률을 잰다 — 다음 호출부터 그 계정을 쓴다. 실행 중에는 바꾸지 않는다."""
    console = Console()
    with _exit_on(console, ConfigError, LockError, AccountError):
        settings = load_settings()
        with run_lock(lock_path(settings.paths.home_dir)):
            use_account(settings.agent.token_file, name)
    console.print(Text(f"지금 계정: {name}"))
    if not _print_usage(console, f"{name} (지금 계정)", settings, settings.agent.token_file):
        raise typer.Exit(code=1)


def _print_usage(console: Console, label: str, settings: Settings, token_file: Path) -> bool:
    agent = settings.agent.model_copy(update={"token_file": token_file})
    console.print(Text(label))
    try:
        report = probe_isolation(agent, environ=os.environ, known_secrets=settings.secret_values())
    except BillingGuardError as exc:
        console.print(Text(f"  [문제] {exc}"))
        return False
    rate = report.rate_limit
    if rate is None:
        for problem in report.problems or ("사용률을 받지 못했습니다",):
            console.print(Text(f"  [문제] {problem}"))
        return False
    console.print(Text(f"  5시간 {_percent(rate.five_hour_utilization)} — 다시 참 {_when(rate.five_hour_resets_at)}"))
    console.print(Text(f"  7일 {_percent(rate.seven_day_utilization)} — 다시 참 {_when(rate.seven_day_resets_at)}"))
    console.print(Text(f"  상태: {RATE_STATUS.get(rate.status or '', rate.status or '-')}"))
    return True


def _when(moment: datetime | None) -> str:
    return "-" if moment is None else f"{moment:%m-%d %H:%M}"


@chrome_app.command()
def login() -> None:
    """전용 프로필로 크롬을 연다 (디버깅 포트 없음). 네이버 로그인은 사람이 한다."""
    console = Console()
    with _exit_on(console, ConfigError, chrome.ChromeError):
        chrome.open_for_login(load_settings().browser)
    console.print(
        "전용 프로필로 크롬을 열었습니다 → 네이버에 로그인(「로그인 상태 유지」 선택)한 뒤 ⌘Q 로 크롬을 종료하세요. "
        "창만 닫으면 크롬이 남아 임시저장 · 스티커 확인이 크롬을 띄우지 못합니다"
    )


@app.command()
def collect() -> None:
    """트렌드 후보 키워드와 지표를 수집해 DB 에 쌓는다. 호출 원문은 runs/<RUN_KEY>/ 에 남는다."""
    console = Console()
    with _exit_on(console, ConfigError, DatabaseError, LockError, AccountError):
        settings = load_settings()
        with run_lock(lock_path(settings.paths.home_dir)), _alert_on_crash(console, settings, "blog collect"):
            outcome = run_collect(settings, trigger_type="MANUAL")
    if outcome.summary is not None:
        summary = outcome.summary
        table = Table(
            "주제",
            "뉴스 제목",
            "뉴스 키워드 후보",
            "고른 뉴스 키워드",
            "월간 검색수 확인",
            "후보",
            "제외",
            "뜨는 후보",
            "저장",
        )
        for topic, item in summary.topics.items():
            counts = (
                item.news_titles,
                item.news_pool,
                item.news_picked,
                item.news_hits,
                item.candidates,
                item.excluded,
                item.rising,
                item.stored,
            )
            table.add_row(topic, *(str(value) for value in counts))
        console.print(table)
        review = summary.review
        console.print(
            Text(
                f"뉴스 키워드 고르기: {summary.news_mode} · 후보 검토: {review.mode} (대상 {review.pool} · 이전 판정 "
                f"{review.cached} · 새로 물음 {review.asked} · 통과 {review.kept} · 제외 {review.rejected} · "
                f"주제 재분류 {review.topic_changed} · 응답 문제 {len(review.problems)})"
            )
        )
        console.print(Text(f"검색량 증가율을 잰 후보 {summary.trend_measured}개 · 지표 {summary.indicators}"))
        if summary.gov24 is not None:
            gov24 = summary.gov24
            console.print(
                Text(
                    f"정부24 서비스 {gov24.services}개 · 정규화한 이름 {gov24.names}개(이미 후보인 것 빼고 "
                    f"검색광고 확인 {gov24.asked}개) · 검색수가 있는 새 후보 {gov24.added}개"
                )
            )
        for warning in summary.warnings:
            console.print(Text(f"[경고] {warning}"))
    console.print(Text(f"API 호출: {outcome.calls} · AI 호출: {outcome.agent_calls} · 실행 폴더: {outcome.run_dir}"))
    failures = collect_failures(outcome.summary, outcome.error)
    _alert(console, settings, "blog collect", failures, usage=outcome.usage, run_dir=outcome.run_dir)
    if outcome.error is not None:
        console.print(Text(outcome.error))
        raise typer.Exit(code=outcome.exit_code)


@app.command()
def scrape(trigger: Annotated[str, typer.Option(hidden=True)] = "manual") -> None:
    """뉴스 홈 화면의 제목에서 키워드를 뽑아 수집과 같은 검토 · 검색광고 · 데이터랩으로 잰다 — 선정에 넣지 않는 측정.

    결과는 runs/<RUN_KEY>/scrape.json. 설정 [scrape] collect 가 true 면 이어서 수집(blog collect)도 돈다.
    [scrape] last_day 가 지나면 시작하지 않는다.
    """
    console = Console()
    trigger_type = _trigger_type(console, trigger)
    with _exit_on(console, ConfigError, DatabaseError, AccountError):
        settings = load_settings()
        last_day = settings.scrape.last_day
        if now_kst().date() > last_day:
            console.print(
                Text(
                    f"측정 기간({last_day} 까지)이 끝나 시작하지 않습니다"
                    " → 예약은 blog schedule remove --scrape 로 해제하세요"
                )
            )
            return
        try:
            with run_lock(lock_path(settings.paths.home_dir)):
                exit_code = _scrape_then_collect(console, settings, trigger_type)
        except LockError as exc:
            console.print(Text(str(exc)))
            if trigger_type == "SCHEDULE":
                _refusal_alert(console, settings, "blog scrape", str(exc))
            raise typer.Exit(code=1) from exc
    raise typer.Exit(code=exit_code)


def _trigger_type(console: Console, trigger: str) -> Trigger:
    if trigger.lower() not in TRIGGERS:
        console.print(Text(f"--trigger 는 {' · '.join(TRIGGERS)} 중 하나여야 합니다 (받은 값: {trigger})"))
        raise typer.Exit(code=2)
    return "SCHEDULE" if trigger.lower() == "schedule" else "MANUAL"


def _scrape_then_collect(console: Console, settings: Settings, trigger: Trigger) -> int:
    with _alert_on_crash(console, settings, "blog scrape", trigger=trigger):
        require_collect_keys(settings)
    scraped: ScrapeOutcome | None = None
    crash: Exception | None = None
    try:
        with _alert_on_crash(console, settings, "blog scrape", trigger=trigger):
            scraped = run_scrape(settings, trigger_type=trigger)
    except Exception as exc:
        crash = exc
        error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
        then = " — 수집은 이어서 돕니다" if settings.scrape.collect else ""
        console.print(Text(f"[스크래핑 예외] {error}{then}"))
    if scraped is not None:
        _print_scrape(console, scraped)
        failures = scrape_failures(scraped.summary, scraped.error)
        _alert(
            console, settings, "blog scrape", failures, usage=scraped.usage, run_dir=scraped.run_dir, trigger=trigger
        )
    collected: CollectOutcome | None = None
    if settings.scrape.collect:
        with _alert_on_crash(console, settings, "blog collect", trigger=trigger):
            collected = run_collect(settings, trigger_type=trigger)
        summary = collected.summary
        stored = "-" if summary is None else str(sum(item.stored for item in summary.topics.values()))
        console.print(Text(f"수집: 저장 {stored} · 실행 폴더 {collected.run_dir}"))
        for warning in [] if summary is None else summary.warnings:
            console.print(Text(f"  [경고] {warning}"))
        if collected.error is not None:
            console.print(Text(f"[수집 실패] {collected.error}"))
        failures = collect_failures(collected.summary, collected.error)
        _alert(
            console,
            settings,
            "blog collect",
            failures,
            usage=collected.usage,
            run_dir=collected.run_dir,
            trigger=trigger,
        )
    if crash is not None:
        raise crash
    if scraped is None:
        raise RuntimeError("내부 불변조건 위반: 예외 없이 끝난 스크래핑의 결과가 없음")
    collect_code = 0 if collected is None else collected.exit_code
    return 0 if scraped.exit_code == 0 and collect_code == 0 else 1


def _print_scrape(console: Console, outcome: ScrapeOutcome) -> None:
    summary = outcome.summary
    if summary is not None:
        for screen_id, value in summary.screens.items():
            shown = f"제목 줄 {value}" if isinstance(value, int) else f"[건너뜀] {value}"
            console.print(Text(f"화면 {screen_id}: {shown}"))
        console.print(
            Text(
                f"고른 키워드 {summary.picked} · 검색광고 있음 {summary.searchad_hits} · 검토 {summary.review_mode}"
                f" (이전 판정 {summary.review_cached} · 새로 물음 {summary.review_asked}) · 통과 {summary.kept}"
                f" · 검색량 증가율을 잰 것 {summary.trend_measured} · 뜨는 후보 {summary.rising}"
            )
        )
        for warning in summary.warnings:
            console.print(Text(f"[경고] {warning}"))
    console.print(Text(f"API 호출: {outcome.calls} · AI 호출: {outcome.agent_calls} · 실행 폴더: {outcome.run_dir}"))
    if outcome.error is not None:
        console.print(Text(outcome.error))


def _refusal_alert(console: Console, settings: Settings, command: str, reason: str) -> None:
    error = deliver_alert(
        settings,
        telegram_sender,
        lambda: refusal_message("SCHEDULE", now_kst(), reason, paused=False, command=command),
        now_kst,
    )
    if error is not None:
        console.print(Text(f"[알림] {error}"))


@app.command()
def write(
    keyword: Annotated[
        str | None, typer.Option(help="이 키워드 하나로 쓴다 (형식 · 검색 의도는 선정 단계가 정함)")
    ] = None,
    pick: Annotated[int | None, typer.Option(min=1, help="수집된 후보에서 선정 단계가 N편을 고른다")] = None,
    fmt: Annotated[str | None, typer.Option("--format", help=f"{' · '.join(TOPICS)} (--keyword 와 함께)")] = None,
    tone: Annotated[str | None, typer.Option(help="말투 팩 이름 — style_packs/<이름>/ (없으면 설정값)")] = None,
    no_save: Annotated[bool, typer.Option("--no-save", help="임시저장하지 않고 글 패키지만 만든다")] = False,
) -> None:
    """글 패키지(post.json · 이미지)를 만들고, 다 쓴 뒤 한 번에 임시저장한다 (--no-save 면 저장 안 함).

    결과는 runs/<RUN_KEY>/post-NN-k<ID>/ 에, 임시저장 화면은 그 아래 save/<시각>/ 에 남는다.
    """
    console = Console()
    if (keyword is None) == (pick is None):
        console.print("--keyword 와 --pick 중 하나만 주세요 (예: blog write --keyword 근로장려금)")
        raise typer.Exit(code=2)
    if fmt is not None and (keyword is None or fmt.lower() not in TOPICS):
        console.print(Text(f"--format 은 --keyword 와 함께 {' · '.join(TOPICS)} 중 하나로 주세요 (받은 값: {fmt})"))
        raise typer.Exit(code=2)
    request = WriteRequest(
        keyword=keyword,
        pick=pick or 1,
        fmt=None if fmt is None else as_topic(fmt),
        tone=tone,
        save=not no_save,
    )
    with _exit_on(console, ConfigError, DatabaseError, LockError, AccountError):
        settings = load_settings()
        with run_lock(lock_path(settings.paths.home_dir)), _alert_on_crash(console, settings, "blog write"):
            outcome = run_write(settings, request, trigger_type="MANUAL")
    _print_write(console, outcome)
    failures = write_failures(outcome, save=request.save, categories=settings.blog.categories)
    _alert(console, settings, "blog write", failures, usage=outcome.usage, run_dir=outcome.run_dir)
    raise typer.Exit(code=outcome.exit_code)


@app.command()
def rewrite(
    post_dir: Annotated[
        Path,
        typer.Option(
            "--post-dir", help="다시 쓸 글 폴더 — research.json 과 post.json(조립 전에 멈춘 글은 실행의 select.json)"
        ),
    ],
    tone: Annotated[str | None, typer.Option(help="말투 팩 이름 — style_packs/<이름>/ (없으면 설정값)")] = None,
    no_save: Annotated[bool, typer.Option("--no-save", help="임시저장하지 않고 글 패키지만 만든다")] = False,
    keep_draft: Annotated[
        bool,
        typer.Option(
            "--keep-draft",
            help="저장된 원고에서 출발 — 작성 없이 검증 · 검토 재작성만. 조립 전에 멈춘 글은 마지막 원고",
        ),
    ] = False,
) -> None:
    """글 폴더에 남은 선정 · 리서치로 작성부터 다시 하고, 다 쓴 뒤 임시저장한다 (--no-save 면 저장 안 함).

    리서치를 다시 하지 않아 사용량을 아낀다 — 말투 · 구성을 다시 볼 때, 한도로 멈춘 글을 이어 쓸 때.
    결과는 새 실행 폴더에 남는다.
    """
    console = Console()
    with _exit_on(console, ConfigError, RewriteSourceError, DatabaseError, LockError, AccountError):
        settings = load_settings()
        source = load_rewrite_source(post_dir, settings.paths.runs_dir)
        with (
            run_lock(lock_path(settings.paths.home_dir)),
            _alert_on_crash(console, settings, "blog rewrite", ignore=(RewriteSourceError,)),
        ):
            outcome = run_rewrite(settings, source, tone=tone, save=not no_save, keep_draft=keep_draft)
    _print_write(console, outcome)
    failures = write_failures(outcome, save=not no_save, categories=settings.blog.categories)
    _alert(console, settings, "blog rewrite", failures, usage=outcome.usage, run_dir=outcome.run_dir)
    raise typer.Exit(code=outcome.exit_code)


def _print_write(console: Console, outcome: WriteOutcome) -> None:
    posts = Table("번호", "키워드", "형식", "상태", "재작성", "제목 · 사유")
    for post in outcome.posts:
        detail = post.title if post.reason is None else post.reason
        posts.add_row(
            *(
                Text(cell)
                for cell in (
                    str(post.number),
                    post.keyword,
                    post.format,
                    post.status,
                    str(post.rewrites),
                    detail or "-",
                )
            )
        )
    console.print(posts)
    for post in outcome.posts:
        if post.revised_reviews:
            console.print(Text(f"  재작성에 넘긴 검토 {post.revised_reviews}건"))
        if post.fixed_findings or post.kept_reviews:
            counts = f"고친 지적 {post.fixed_findings}건 · 그대로 둔 검토 {post.kept_reviews}건"
            console.print(Text(f"  AI 마무리 — {counts} (gate.json)"))
        for item in post.notes:
            console.print(Text(f"  [알림] {item}"))
    numbers = {post.post_id: post.number for post in outcome.posts}
    usage = Table("글", "단계", "계정", "모델 · effort", "비용(USD)", "시간(초)", "5시간 · 7일 사용률", "실패")
    for call in outcome.usage:
        rates = " · ".join(_percent(value) for value in (call.five_hour_utilization, call.seven_day_utilization))
        cells = (
            "-" if call.post_id is None else str(numbers.get(call.post_id, call.post_id)),
            call.step,
            call.account or "-",
            f"{call.model} · {call.effort}",
            "-" if call.cost_usd is None else f"{call.cost_usd:.4f}",
            "-" if call.elapsed_seconds is None else f"{call.elapsed_seconds:.0f}",
            rates,
            call.failure_kind or "-",
        )
        usage.add_row(*(Text(cell) for cell in cells))
    console.print(usage)
    total = sum(call.cost_usd or 0.0 for call in outcome.usage)
    console.print(Text(f"비용 합계(추정) {total:.4f} USD · 실행 폴더: {outcome.run_dir}"))
    for problem in outcome.select_problems:
        console.print(Text(f"[선정] {problem}"))
    if outcome.season_due:
        console.print(
            Text(f"[시즌] 받을 때가 된 출처: {' · '.join(outcome.season_due)} → uv run blog season --refresh")
        )
    if outcome.not_started:
        console.print(Text(f"[중단] 쓰지 못한 키워드: {', '.join(outcome.not_started)}"))
    if outcome.saves is not None:
        _print_saves(console, outcome.saves)
    if outcome.error is not None:
        console.print(Text(outcome.error))


SAVE_RESULTS = {"SAVED": "임시저장", "FAILED": "실패", "DECLINED": "누르지 않음", "NOT_STARTED": "시작 안 함"}


def _print_saves(console: Console, report: SaveReport) -> None:
    table = Table("제목", "임시저장", "갈래", "사유", "화면 폴더")
    for saved in report.outcomes:
        cells = (
            saved.title,
            SAVE_RESULTS[saved.result],
            saved.failure or "-",
            saved.reason or "-",
            "-" if saved.shots_dir is None else str(saved.shots_dir),
        )
        table.add_row(*(Text(cell) for cell in cells))
    console.print(table)
    for saved in report.outcomes:
        for note in saved.notes:
            console.print(Text(f"  [알림] {saved.title}: {note}"))
    if report.error is not None:
        console.print(Text(f"[브라우저] {report.error}"))
    if any(saved.result == "SAVED" for saved in report.outcomes):
        console.print(
            "발행은 사람이 합니다 — 에디터 「임시저장된 글 보기」에서 글을 열어 발행 창의 카테고리 · 태그를 확인한 뒤"
            " 「발행」하세요"
        )


@app.command()
def save(
    post_dir: Annotated[Path, typer.Option("--post-dir", help="글 패키지 폴더 — post.json 이 있는 곳")],
    confirm: Annotated[
        bool, typer.Option("--confirm", help="「저장」을 누르기 직전 대조 결과 · 화면 폴더를 보이고 y 를 받아야 누른다")
    ] = False,
) -> None:
    """글 패키지 하나를 임시저장한다 (발행하지 않는다). 화면은 <글 폴더>/save/<시각>/ 에 남는다."""
    console = Console()
    with _exit_on(console, ConfigError, DatabaseError, LockError):
        settings = load_settings()
        with run_lock(lock_path(settings.paths.home_dir)):
            outcome = run_save(settings, post_dir, confirm=_ask_in_terminal if confirm else None, trigger_type="MANUAL")
    if outcome.error is not None:
        console.print(Text(outcome.error))
        raise typer.Exit(code=outcome.exit_code)
    if outcome.report is not None:
        _print_saves(console, outcome.report)
    if outcome.target is not None and outcome.target.already_saved:
        console.print("[알림] 이미 임시저장한 적 있는 글입니다 — 저장했다면 임시저장 목록에 하나 더 생겼습니다")
    console.print(Text(f"실행 폴더: {outcome.run_dir}"))
    raise typer.Exit(code=outcome.exit_code)


def _ask_in_terminal(summary: str) -> bool:
    Console().print(Text(summary))
    return _confirm("「저장」을 누를까요? y 를 입력하면 누릅니다 [y/N] ")


COMMENT_RESULTS = {
    "COMMENTED": "등록",
    "SKIPPED": "건너뜀",
    "FAILED": "실패",
    "STOPPED": "멈춤",
}
SOURCE_MARKS = {"REPLY": "[답방]", "THEME": "[이웃 찾기]"}
COMMENT_COUNT_HELP = (
    "이 실행에서 「등록」을 누를 최대 수 — 하루 상한(설정의 comment.daily_limit)이 먼저 차면 거기까지"
    " (없으면 하루 상한까지)"
)


@app.command()
def comment(
    comment_count: Annotated[int | None, typer.Option(min=1, help=COMMENT_COUNT_HELP)] = None,
    trigger: Annotated[str, typer.Option(hidden=True)] = "manual",
) -> None:
    """답방(최근 내 글에 댓글을 단 사람의 최신 글) 다음 이웃 찾기(주제별 보기의 글)에 댓글을 달고 공감을 누른다.
    이웃 찾기 블로거에게는 이어서 서로이웃을 신청한다.

    답방 기간 · 이웃 찾기 쪽 수 · 하루 상한 · 간격은 설정의 comment 아래 값(reply_visit_days · theme_pages_max 등).
    """
    console = Console()
    trigger_type = _trigger_type(console, trigger)
    scheduled = trigger_type == "SCHEDULE"
    with _exit_on(console, ConfigError, DatabaseError, BillingGuardError, AccountError, NotifyError):
        settings = load_settings()
        deadline: datetime | None = None
        wait_seconds = 0
        if scheduled:
            telegram_sender(settings)
            deadline, wait_seconds = _comment_window(console, settings)
        try:
            with (
                run_lock(lock_path(settings.paths.home_dir), wait_seconds=wait_seconds),
                _alert_on_crash(console, settings, "blog comment", trigger=trigger_type),
            ):
                outcome = run_comment(
                    settings,
                    run_limit=comment_count,
                    trigger_type=trigger_type,
                    environ=os.environ,
                    chrome_quitter=chrome.quit_running if scheduled else None,
                    deadline=deadline,
                )
        except LockError as exc:
            console.print(Text(str(exc)))
            if scheduled:
                _refusal_alert(console, settings, "blog comment", str(exc))
            raise typer.Exit(code=1) from exc
    _print_comments(console, outcome.report)
    console.print(Text(f"실행 폴더: {outcome.run_dir}"))
    if scheduled:
        error = deliver_alert(
            settings,
            telegram_sender,
            lambda: comment_run_message(
                trigger=trigger_type,
                started_at=outcome.started_at,
                report=outcome.report,
                usage=outcome.usage,
                run_dir=outcome.run_dir,
                closed_chrome=outcome.closed_chrome,
            ),
            now_kst,
        )
        if error is not None:
            console.print(Text(f"[알림] {error}"))
    else:
        failures = comment_failures(outcome.report, exit_code=outcome.exit_code)
        _alert(console, settings, "blog comment", failures, usage=outcome.usage, run_dir=outcome.run_dir)
    raise typer.Exit(code=outcome.exit_code)


def _comment_window(console: Console, settings: Settings) -> tuple[datetime, int]:
    moment = now_kst()
    start, end = settings.run.comment_schedule_time, settings.run.comment_end_time
    deadline = window_end(moment, start, end)
    if deadline is None:
        reason = (
            f"지금({moment:%H:%M})이 댓글 예약 시각 {start:%H:%M} ~ 종료 시각 {end:%H:%M} 밖입니다"
            " → 맥이 잠들어 늦게 떴는지, 시각을 바꾸고 다시 등록하지 않았는지"
            " (uv run blog schedule status --comment) 확인하세요"
        )
        console.print(Text(f"[시작 안 함] {reason}"))
        _refusal_alert(console, settings, "blog comment", reason)
        raise typer.Exit(code=1)
    return deadline, (deadline - moment) // timedelta(minutes=1) * 60


def _print_comments(console: Console, report: CommentReport) -> None:
    for line in (reply_line(report), theme_line(report)):
        if line is not None:
            console.print(Text(line))
    table = Table("블로그 · 글", "결과", "제목", Column("댓글 · 사유", overflow="fold"))
    for outcome in report.outcomes:
        detail = outcome.comment if outcome.result == "COMMENTED" else outcome.reason
        if outcome.result == "COMMENTED" and not outcome.liked:
            detail = f"{detail} (공감은 눌림 표시를 확인하지 못함)"
        label = COMMENT_RESULTS[outcome.result]
        if outcome.clicked and outcome.result != "COMMENTED":
            label = f"{label} · {'등록됨' if outcome.posted else '등록 확인 못 함'}"
            detail = "\n".join(part for part in (outcome.comment, outcome.reason) if part)
        if outcome.buddy is not None:
            label = f"{label} · {BUDDY_LABELS[outcome.buddy]}"
            buddy = (
                f"[서로이웃] {outcome.buddy_message}",
                outcome.buddy_reason if outcome.buddy != "REQUESTED" else None,
            )
            detail = "\n".join(part for part in (detail, *buddy) if part)
        where = f"{SOURCE_MARKS[outcome.source]} {outcome.blog_id}/{outcome.log_no or '-'}"
        cells = (where, label, outcome.title or "-")
        table.add_row(*(Text(cell) for cell in (*cells, detail or "-")))
    console.print(table)
    for outcome in report.outcomes:
        if outcome.warning:
            console.print(Text(f"[경고] {outcome.warning}"))
    if report.stopped is not None:
        console.print(Text(f"[멈춤] {report.stopped}"))


def _percent(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


POST_COUNT_HELP = "쓸 편수 (없으면 설정의 run.daily_posts)"
NO_SAVE_HELP = "임시저장하지 않고 글 패키지만 만든다"


@app.command()
def run(
    post_count: Annotated[int | None, typer.Option(min=1, help=POST_COUNT_HELP)] = None,
    comment_count: Annotated[int | None, typer.Option(min=1, help=COMMENT_COUNT_HELP)] = None,
    no_save: Annotated[bool, typer.Option("--no-save", help=f"{NO_SAVE_HELP} — 댓글도 달지 않는다")] = False,
) -> None:
    """글(blog post) 뒤에 이웃 글 댓글(blog comment)까지 한 번에 — 글이 편수만큼 임시저장됐을 때만 댓글을 단다.

    텔레그램 요약은 끝에 한 번. 발행하지 않는다. 글만은 blog post, 댓글만은 blog comment.
    """
    request = RunRequest(
        post_count=post_count, comment_count=comment_count, save=not no_save, trigger="MANUAL", comments=True
    )
    _run_pipeline(Console(), request)


@app.command("post")
def post_only(
    post_count: Annotated[int | None, typer.Option(min=1, help=POST_COUNT_HELP)] = None,
    no_save: Annotated[bool, typer.Option("--no-save", help=NO_SAVE_HELP)] = False,
    trigger: Annotated[str, typer.Option(hidden=True)] = "manual",
) -> None:
    """수집 → 선정 → 글마다 작성 · 검사 · 조립 → 다 쓴 뒤 임시저장 → 텔레그램 요약까지 한 번에 (발행하지 않는다)."""
    console = Console()
    trigger_type = _trigger_type(console, trigger)
    request = RunRequest(
        post_count=post_count, comment_count=None, save=not no_save, trigger=trigger_type, comments=False
    )
    _run_pipeline(console, request)


def _run_pipeline(console: Console, request: RunRequest) -> None:
    with _exit_on(console, ConfigError, DatabaseError):
        outcome = run_pipeline(load_settings(), request, environ=os.environ)
    _print_run(console, outcome)
    raise typer.Exit(code=outcome.exit_code)


def _print_run(console: Console, outcome: RunOutcome) -> None:
    if outcome.refused is not None:
        console.print(Text(f"[시작 안 함] {outcome.refused}"))
    collect = outcome.collect
    if collect is not None:
        if collect.error is not None:
            console.print(Text(f"[수집 실패] {collect.error} — 이전에 수집한 후보로 이어서 썼습니다"))
        else:
            console.print(Text(f"수집: 후보 {collect.stored}개 저장 · 경고 {len(collect.warnings)}"))
        for warning in collect.warnings:
            console.print(Text(f"  [경고] {warning}"))
    if outcome.write is not None:
        _print_write(console, outcome.write)
    comments = outcome.comments
    if comments is not None and comments.report is not None:
        _print_comments(console, comments.report)
    elif comments is not None and comments.not_run is not None:
        console.print(Text(f"댓글 안 함 — {comments.not_run}"))
    elif comments is not None:
        console.print(Text(f"[댓글 오류] {comments.error}"))
    if outcome.backup is not None:
        console.print(Text(f"DB 백업: {outcome.backup}"))
    for warning in outcome.warnings:
        console.print(Text(f"[경고] {warning}"))
    if outcome.notify_error is not None:
        console.print(Text(f"[알림 실패] {outcome.notify_error}"))


@notify_app.command("test")
def notify_test() -> None:
    """텔레그램으로 시험 메시지 한 통을 보낸다 — 지금이 무음 시간인지와 그 까닭도 보여 준다."""
    console = Console()
    with _exit_on(console, ConfigError, NotifyError):
        settings = load_settings()
        sender = telegram_sender(settings)
    moment = now_kst()
    window = quiet_window(moment, settings.notify)
    console.print(Text(f"지금 {moment:%Y-%m-%d %H:%M} — {window.describe()}"))
    if sender is None:
        console.print("config.toml 의 [notify] enabled = false 라 보내지 않았습니다")
        raise typer.Exit(code=1)
    with _exit_on(console, NotifyError):
        sender.send(trial_message(moment, window.describe()), silent=window.quiet)
    console.print("보냈습니다 — 텔레그램에서 받았는지 확인하세요")


SCRAPE_JOB_HELP = "글 예약 대신 뉴스 홈 스크래핑(blog scrape, 설정 scrape.schedule_time) 예약"
COMMENT_JOB_HELP = "글 예약 대신 댓글 예약(blog comment, 설정 run.comment_schedule_time)"
ScrapeJobOption = Annotated[bool, typer.Option("--scrape", help=SCRAPE_JOB_HELP)]
CommentJobOption = Annotated[bool, typer.Option("--comment", help=COMMENT_JOB_HELP)]


def _job(console: Console, scrape_job: bool, comment_job: bool) -> Job:
    if scrape_job and comment_job:
        console.print("--scrape 와 --comment 는 함께 쓸 수 없습니다 → 예약을 하나씩 다루세요")
        raise typer.Exit(code=2)
    if scrape_job:
        return SCRAPE_JOB
    return COMMENT_JOB if comment_job else RUN_JOB


@schedule_app.command("install")
def schedule_install(scrape_job: ScrapeJobOption = False, comment_job: CommentJobOption = False) -> None:
    """plist 내용을 보여 주고 y 를 받아야 쓰고 등록한다 — 등록돼 있으면 내리고 다시. 등록만으로는 실행하지 않는다."""
    console = Console()
    job = _job(console, scrape_job, comment_job)
    with _exit_on(console, ConfigError, ScheduleError):
        settings = load_settings()
        paths = schedule_paths(settings, agents_dir=launch_agents_dir(), environ=os.environ, job=job)
    at = job.schedule_time(settings)
    content = build_plist(at, paths, job)
    console.print(Text(f"매일 {at:%H:%M}(KST) 실행 — {paths.plist} 에 쓸 내용:"), soft_wrap=True)
    typer.echo(content.decode("utf-8"))
    if paths.plist.exists():
        console.print("[알림] 이미 있는 plist 를 이 내용으로 바꿉니다")
    if not _confirm("이 내용으로 등록할까요? y 를 입력하면 등록합니다 [y/N] "):
        console.print("등록하지 않았습니다")
        raise typer.Exit(code=1)
    with _exit_on(console, ScheduleError):
        install_schedule(content, paths, runner=run_command, domain=gui_domain(), job=job)
    console.print("등록했습니다")
    result = schedule_status(paths.plist, settings, runner=run_command, domain=gui_domain(), job=job)
    _print_schedule(console, result, settings.paths.log_dir, job)
    raise typer.Exit(code=1 if result.problems else 0)


@schedule_app.command("status")
def schedule_status_command(scrape_job: ScrapeJobOption = False, comment_job: CommentJobOption = False) -> None:
    """지금 로드됐는지(print) · 재부팅 뒤 켜지는지(print-disabled) · plist 의 시각 · 명령이 설정 · 코드와 같은지.

    문제면 종료 코드 1.
    """
    console = Console()
    job = _job(console, scrape_job, comment_job)
    with _exit_on(console, ConfigError):
        settings = load_settings()
    plist = launch_agents_dir() / job.plist_name
    result = schedule_status(plist, settings, runner=run_command, domain=gui_domain(), job=job)
    _print_schedule(console, result, settings.paths.log_dir, job)
    raise typer.Exit(code=1 if result.problems else 0)


@schedule_app.command("remove")
def schedule_remove(scrape_job: ScrapeJobOption = False, comment_job: CommentJobOption = False) -> None:
    """예약 실행을 해제한다 — bootout(지금) · disable(재부팅 뒤) · plist 삭제 셋 다."""
    console = Console()
    job = _job(console, scrape_job, comment_job)
    with _exit_on(console, ScheduleError):
        remove_schedule(launch_agents_dir() / job.plist_name, runner=run_command, domain=gui_domain(), job=job)
    console.print("해제했습니다 — bootout · disable · plist 삭제")


def _print_schedule(console: Console, result: ScheduleStatus, log_dir: Path, job: Job) -> None:
    plist_time = "-" if result.plist_time is None else f"{result.plist_time:%H:%M}"
    fields = " · ".join(f"{name} = {value}" for name, value in result.fields.items()) or "-"
    console.print(Text(f"plist: {result.plist} (매일 {plist_time})"))
    console.print(Text(f"지금 로드됨: {'예' if result.loaded else '아니오'} ({fields})"))
    console.print(Text(f"재부팅 뒤: {result.disabled or '기록 없음 (켜짐)'}"))
    console.print(Text(f"로그: {log_dir / job.stdout_log} · {log_dir / job.stderr_log}"))
    for problem in result.problems:
        console.print(Text(f"[문제] {problem}"))


def _confirm(question: str) -> bool:
    try:
        answer = input(question)
    except EOFError:
        return False
    return answer.strip().lower() == "y"


@app.command()
def trends(
    topic: Annotated[str | None, typer.Option(help=f"{' · '.join(TOPICS)} (없으면 전체)")] = None,
    days: Annotated[int, typer.Option(min=1, help="오늘 포함 최근 며칠의 수집 결과")] = 7,
    status: Annotated[str, typer.Option(help="NEW · USED · SKIPPED · EXCLUDED · ALL")] = "NEW",
    limit: Annotated[int, typer.Option(min=1, help="최대 행 수")] = 30,
    as_json: Annotated[bool, typer.Option("--json", help="표 대신 JSON 으로")] = False,
) -> None:
    """쌓인 후보를 키워드마다 가장 최근 스냅샷으로, 뜨는 후보 먼저 늘어난 검색수가 큰 순으로 보여 준다."""
    console = Console()
    if topic is not None and topic.lower() not in TOPICS:
        console.print(Text(f"--topic 은 {' · '.join(TOPICS)} 중 하나여야 합니다 (받은 값: {topic})"))
        raise typer.Exit(code=2)
    if status.upper() not in STATUSES:
        console.print(Text(f"--status 는 {' · '.join(STATUSES)} 중 하나여야 합니다 (받은 값: {status})"))
        raise typer.Exit(code=2)
    since = (now_kst().date() - timedelta(days=days - 1)).isoformat()
    with _exit_on(console, ConfigError, DatabaseError):
        connection = connect(load_settings().paths.db_file)
    try:
        rows = query_trends(
            connection,
            since=since,
            topic=None if topic is None else topic.upper(),
            status=None if status.upper() == "ALL" else status.upper(),
            limit=limit,
        )
    finally:
        connection.close()
    if as_json:
        typer.echo(json.dumps([asdict(row) for row in rows], ensure_ascii=False, indent=2))
        return
    if not rows:
        console.print(f"{since} 이후 조건에 맞는 후보가 없습니다 — blog collect 로 먼저 수집하세요")
        return
    table = Table(
        "주제", "상태", "출처", "월간 PC", "월간 모바일", "경쟁 정도", "증가율", "늘어난 검색수", "뜨는 후보", "수집일"
    )
    table.columns.insert(0, Column("키워드", no_wrap=True, min_width=12))
    for row in rows:
        table.add_row(*(Text(cell) for cell in _trend_cells(row)))
    console.print(table)


def _trend_cells(row: TrendRow) -> tuple[str, ...]:
    status = row.status if row.status_reason is None else f"{row.status} ({row.status_reason})"
    return (
        row.keyword,
        row.topic.lower(),
        status,
        row.origin,
        _count(row.monthly_pc),
        _count(row.monthly_mobile),
        row.comp_idx or "-",
        _growth(row.trend_multiple),
        "-" if row.search_increase is None else f"{round(row.search_increase):+,}",
        "예" if row.rising else "",
        row.collected_on,
    )


@app.command()
def season(
    refresh: Annotated[
        bool,
        typer.Option(
            "--refresh",
            help="받을 때가 된 출처(특일 · 관광정보 · 뉴스 일정 · 연례 행사 · 재테크 · 정책 일정)만 받고"
            " 잴 때가 된 일정의 검색수를 잰다"
            " — 뉴스 · 연례 행사 · 재테크 · 정책 일정 · 처음 보는 일정의 검색어는 AI 비용",
        ),
    ] = False,
) -> None:
    """시즌 후보 표 — 볼 기간 안에 시작하는 일정을 늦어도 임시저장 날짜 순으로 상태(급함 · 작성됨 등)와 보여 준다."""
    console = Console()
    exit_code = 0
    with _exit_on(console, ConfigError, DatabaseError, LockError, AccountError):
        settings = load_settings()
        if refresh:
            with (
                run_lock(lock_path(settings.paths.home_dir)),
                _alert_on_crash(console, settings, "blog season --refresh"),
            ):
                outcome = run_season_refresh(settings, trigger_type="MANUAL")
            exit_code = outcome.exit_code
            _print_season_refresh(console, outcome)
            failures = season_failures(outcome.report)
            _alert(console, settings, "blog season --refresh", failures, usage=outcome.usage, run_dir=outcome.run_dir)
        board, due = season_status(settings, now=now_kst)
    _print_board(console, board, due)
    raise typer.Exit(code=exit_code)


def _print_season_refresh(console: Console, outcome: SeasonRefreshOutcome) -> None:
    report = outcome.report
    console.print(Text(f"받음: {fetched_summary(report)}"))
    for warning in report.warnings:
        console.print(Text(f"[경고] {warning}"))
    for problem in report.problems:
        console.print(Text(f"[문제] {problem}"))
    console.print(Text(f"실행 폴더: {outcome.run_dir}"))


def _print_board(console: Console, board: SeasonBoard, due: SeasonDue) -> None:
    if board.lines:
        table = Table("상태", "늦어도", "시작", "일정", "형식", "발행 권장", "출처", "키워드", "검색수", "검색어")
        for line in board.lines:
            event, row, measure = line.row.event, line.row, line.measure
            window = f"{row.publish_from:%m-%d} ~ {row.publish_to:%m-%d}{' 늦음' if row.late else ''}"
            span = f"{event.start:%m-%d}" if event.end == event.start else f"{event.start:%m-%d} ~ {event.end:%m-%d}"
            score = None if measure is None else measure.score
            cells = (
                STATE_LABELS[line.state],
                f"{line.deadline:%m-%d}",
                span,
                event.name,
                event.kind,
                window,
                ORIGIN_LABELS[line.origin],
                line.keyword or "",
                "" if score is None else f"{score:,}",
                "" if measure is None or measure.term is None else measure.term,
            )
            table.add_row(*(Text(cell) for cell in cells))
        console.print(table)
    else:
        console.print("볼 기간 안에 시작하는 시즌 일정이 없습니다")
    for problem in board.problems:
        console.print(Text(f"[특일] {problem}"))
    if not due.nothing:
        console.print(Text(f"받을 때가 된 출처: {' · '.join(due.labels())} → uv run blog season --refresh"))


def _growth(multiple: float | None) -> str:
    return "-" if multiple is None else f"{round((multiple - 1) * 100):+}%"


def _count(value: int | None) -> str:
    return "< 10" if value is None else f"{value:,}"


@style_app.command("extract")
def style_extract(
    name: Annotated[str, typer.Option(help="팩 이름 — 샘플은 style_packs/<이름>/samples/ (git 제외)")],
    blog_id: Annotated[str | None, typer.Option(help="이 블로그 RSS 의 최근 글 (--count 와 함께)")] = None,
    count: Annotated[int | None, typer.Option(min=1, help="최근 몇 편 — 이미 샘플이 있는 글은 다시 읽지 않음")] = None,
    urls: Annotated[Path | None, typer.Option(help="글 주소 파일 — 한 줄에 하나, # 은 주석")] = None,
    screenshot: Annotated[bool, typer.Option("--screenshot", help="글마다 전체 화면 스크린샷도 남김")] = False,
) -> None:
    """남의 블로그 글을 읽기만 해서 본문을 블록 순서대로 샘플로 남긴다 — 로그인 없는 임시 프로필 크롬, 글 사이 대기."""
    console = Console()
    if (blog_id is None) == (urls is None) or (blog_id is None) != (count is None):
        console.print(
            "--blog-id 와 --count 를 함께 주거나, --urls 만 주세요 (예: blog style extract --name casual "
            "--blog-id <블로그 ID> --count 30)"
        )
        raise typer.Exit(code=2)
    request = ExtractRequest(name=name, blog_id=blog_id, count=count or 0, urls_file=urls)
    with _exit_on(console, ConfigError, DatabaseError):
        outcome = run_extract(
            load_settings(), request, packs_dir=STYLE_PACKS_DIR, screenshot=screenshot, trigger_type="MANUAL"
        )
    report = outcome.report
    if report is not None:
        console.print(
            Text(
                f"새로 남김 {len(report.saved)} · 이미 있음 {len(report.existing)} · 건너뜀 {len(report.skipped)}"
                f" — 샘플: {outcome.samples_dir}"
            )
        )
        for log_no, reason in report.skipped:
            console.print(Text(f"  [건너뜀] {log_no}: {reason}"))
        if report.stopped is not None:
            console.print(Text(f"[멈춤] {report.stopped}"))
    if outcome.error is not None:
        console.print(Text(outcome.error))
    if outcome.run_dir is not None:
        console.print(Text(f"실행 폴더: {outcome.run_dir}"))
    raise typer.Exit(code=outcome.exit_code)


@style_app.command("analyze")
def style_analyze(
    name: Annotated[str, typer.Option(help="팩 이름 — style_packs/<이름>/samples/ 의 샘플을 잰다")],
) -> None:
    """샘플에서 말투 · 가독성 · 스티커 수치를 재 profile.json 에 쓴다 (원문 문장은 넣지 않음)."""
    console = Console()
    with _exit_on(console, ValueError):
        outcome = run_analyze(name, packs_dir=STYLE_PACKS_DIR)
    profile = outcome.profile
    endings = " · ".join(f"{kind} {item['share']:.0%}" for kind, item in profile["endings"]["classes"].items())
    lines, blocks, stickers = profile["lines"], profile["blocks"], profile["stickers"]
    console.print(Text(f"글 {profile['posts']['count']}편 · 문장 {profile['sentences']['count']}개 — 끝말: {endings}"))
    console.print(
        Text(
            f"줄 글자 수 중앙값 {lines['length_chars'].get('median')} · p90 {lines['length_chars'].get('p90')}"
            f" / 블록 줄 수 중앙값 {blocks['lines_summary'].get('median')} · p90 {blocks['lines_summary'].get('p90')}"
            f" / 스티커 글당 평균 {stickers['per_post'].get('mean')}"
        )
    )
    console.print(Text(f"profile: {outcome.profile_path}"))
    console.print(Text(f"스티커 앞뒤 줄(원문 — git 제외): {outcome.contexts_path}"))


@style_app.command("stickers")
def style_stickers(
    name: Annotated[str, typer.Option(help="팩 이름 — style_packs/<이름>/sticker_map.json 을 확인")],
) -> None:
    """매핑한 스티커가 내 에디터 패널에 있는지 보고 내 팩 목록을 남긴다 — 전용 크롬, 글은 쓰지 않음."""
    console = Console()
    with _exit_on(console, ConfigError, DatabaseError):
        outcome = run_sticker_check(load_settings(), name, packs_dir=STYLE_PACKS_DIR, trigger_type="MANUAL")
    report = outcome.report
    if report is not None:
        if report.entry != "ready":
            console.print(Text(f"[멈춤] 글쓰기 화면이 아닙니다({report.entry}) — 아무것도 누르지 않았습니다"))
        found = [item for item in outcome.mapped if item not in report.missing]
        console.print(Text(f"매핑한 스티커 {len(outcome.mapped)}개 중 패널에 있음 {len(found)}개"))
        for item in report.missing:
            console.print(Text(f"  [없음] {item} — sticker_map.json 에서 빼거나 내 패널에 있는 스티커로 바꾸세요"))
        packs = " · ".join(f"{pack}({count})" for pack, count in report.packs.items())
        console.print(Text(f"내 팩: {packs or '-'}"))
    if outcome.error is not None:
        console.print(Text(outcome.error))
    if outcome.run_dir is not None:
        console.print(Text(f"실행 폴더(팩마다 패널 화면): {outcome.run_dir}"))
    raise typer.Exit(code=outcome.exit_code)


@db_app.command("backup")
def db_backup(
    out: Annotated[Path | None, typer.Option(help="백업 파일 경로 (기본: data/backups/blog-<시각>.db)")] = None,
) -> None:
    """실행 중에도 일관된 DB 사본을 만든다 (VACUUM INTO). 복원은 이 사본으로 한다."""
    console = Console()
    with _exit_on(console, ConfigError, DatabaseError):
        settings = load_settings()
        target = out or backup_path(settings.paths.data_dir, now_kst())
        connection = open_existing(settings.paths.db_file)
        try:
            backup_db(connection, target)
        finally:
            connection.close()
    console.print(Text(f"백업했습니다: {target}"))


@db_app.command("export")
def db_export(
    table: Annotated[str, typer.Option(help="테이블 이름")],
    export_format: Annotated[str, typer.Option("--format", help="csv · json")] = "csv",
    out: Annotated[Path | None, typer.Option(help="파일 경로 (기본: data/exports/<테이블>-<시각>.<형식>)")] = None,
) -> None:
    """테이블을 파일로 내보낸다. CSV 는 utf-8-sig 이고 NULL 은 \\N 이다."""
    console = Console()
    if export_format not in EXPORT_FORMATS:
        console.print(Text(f"--format 은 {' · '.join(EXPORT_FORMATS)} 중 하나여야 합니다 (받은 값: {export_format})"))
        raise typer.Exit(code=2)
    with _exit_on(console, ConfigError, DatabaseError):
        settings = load_settings()
        target = out or settings.paths.data_dir / "exports" / f"{table}-{now_kst():%Y%m%d-%H%M%S}.{export_format}"
        connection = open_existing(settings.paths.db_file)
        try:
            count = export_table(connection, table, "csv" if export_format == "csv" else "json", target)
        finally:
            connection.close()
    console.print(Text(f"{count}행을 내보냈습니다: {target}"))
