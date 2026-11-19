"""`blog` 명령 (DESIGN §7.9)."""

import json
import os
from dataclasses import asdict
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Annotated, get_args

import typer
from rich.console import Console
from rich.table import Column, Table
from rich.text import Text

from blog_auto import doctor as doctor_checks
from blog_auto.agent.isolation import probe_isolation
from blog_auto.browser import chrome
from blog_auto.clock import now_kst
from blog_auto.collector.command import run_collect
from blog_auto.config import DEFAULT_ENV_FILE, ConfigError, Topic, load_settings
from blog_auto.db.connection import DatabaseError, connect, open_existing
from blog_auto.db.keywords import TrendRow, query_trends
from blog_auto.db.maintenance import backup as backup_db
from blog_auto.db.maintenance import export_table
from blog_auto.publisher.command import run_save
from blog_auto.publisher.save import SaveReport
from blog_auto.writer.command import WriteOutcome, WriteRequest, run_write

app = typer.Typer(no_args_is_help=True, add_completion=False)
chrome_app = typer.Typer(no_args_is_help=True, help="블로그 전용 크롬 프로필")
app.add_typer(chrome_app, name="chrome")
db_app = typer.Typer(no_args_is_help=True, help="DB 백업 · 내보내기")
app.add_typer(db_app, name="db")

TOPICS = ("policy", "economy", "finance")
STATUSES = ("NEW", "USED", "SKIPPED", "EXCLUDED", "ALL")
EXPORT_FORMATS = ("csv", "json")

_STATUS_STYLES = {
    doctor_checks.Status.OK: "green",
    doctor_checks.Status.FAIL: "bold red",
    doctor_checks.Status.SKIPPED: "yellow",
}


# 명령이 하나뿐이면 typer 가 그 명령을 루트로 삼음 → callback 을 두어 `blog doctor` 꼴 유지
@app.callback()
def main() -> None:
    """네이버 블로그 정보성 글 자동화 — 임시저장까지 (발행은 사람이 한다)."""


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
        # 내용의 `[browser]` 같은 대괄호가 rich 마크업으로 읽혀 사라지지 않게 Text 로 넘김
        table.add_row(result.name, Text(result.status, style=_STATUS_STYLES[result.status]), Text(result.detail))
    console = Console()
    console.print(table)
    not_ok = [result for result in results if result.status is not doctor_checks.Status.OK]
    if not_ok:
        console.print(f"정상이 아닌 항목 {len(not_ok)}건 — 위 「내용」대로 고친 뒤 다시 실행하세요")
        raise typer.Exit(code=1)


@chrome_app.command()
def login() -> None:
    """전용 프로필로 크롬을 연다 (디버깅 포트 없음). 네이버 로그인은 사람이 한다."""
    console = Console()
    try:
        chrome.open_for_login(load_settings().browser)
    except (ConfigError, chrome.ChromeError) as exc:
        console.print(Text(str(exc)))
        raise typer.Exit(code=1) from exc
    console.print(
        "전용 프로필로 크롬을 열었습니다 → 네이버에 로그인(「로그인 상태 유지」 선택)한 뒤 ⌘Q 로 크롬을 종료하세요. "
        "창만 닫으면 크롬이 남아 임시저장 · PoC 가 크롬을 띄우지 못합니다"
    )


@app.command()
def collect() -> None:
    """트렌드 후보 키워드와 지표를 수집해 DB 에 쌓는다. 호출 원문은 runs/<RUN_KEY>/ 에 남는다."""
    console = Console()
    try:
        outcome = run_collect(load_settings(), trigger_type="MANUAL")
    except (ConfigError, DatabaseError) as exc:
        console.print(Text(str(exc)))
        raise typer.Exit(code=1) from exc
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
            "블로그 문서 수 조회",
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
                item.doc_counted,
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
        for warning in summary.warnings:
            console.print(Text(f"[경고] {warning}"))
    console.print(Text(f"API 호출: {outcome.calls} · AI 호출: {outcome.agent_calls} · 실행 폴더: {outcome.run_dir}"))
    if outcome.error is not None:
        console.print(Text(outcome.error))
        raise typer.Exit(code=outcome.exit_code)


@app.command()
def write(
    keyword: Annotated[
        str | None, typer.Option(help="이 키워드 하나로 쓴다 (형식 · 검색 의도는 선정 단계가 정함)")
    ] = None,
    pick: Annotated[int | None, typer.Option(min=1, help="수집된 후보에서 선정 단계가 N편을 고른다")] = None,
    fmt: Annotated[str | None, typer.Option("--format", help="policy · economy · finance (--keyword 와 함께)")] = None,
    tone: Annotated[str | None, typer.Option(help="말투 팩 이름 — style_packs/<이름>/ (없으면 설정값)")] = None,
    no_save: Annotated[bool, typer.Option("--no-save", help="임시저장하지 않고 글 패키지만 만든다")] = False,
) -> None:
    """글 패키지(post.json · preview.html · 이미지)를 만들고, 다 쓴 뒤 한 번에 임시저장한다 (--no-save 면 저장 안 함).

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
        fmt=None if fmt is None else _topic(fmt),
        tone=tone,
        save=not no_save,
    )
    try:
        outcome = run_write(load_settings(), request, trigger_type="MANUAL")
    except (ConfigError, DatabaseError) as exc:
        console.print(Text(str(exc)))
        raise typer.Exit(code=1) from exc
    _print_write(console, outcome)
    raise typer.Exit(code=outcome.exit_code)


def _topic(value: str) -> Topic:
    for topic in get_args(Topic):
        if topic == value.lower():
            return topic
    raise ValueError(f"내부 불변조건 위반: 확인한 형식이 Topic 이 아님 ({value})")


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
        preview = post.post_dir / "preview.html"
        if preview.is_file():
            console.print(Text(f"미리보기 {post.number}: {preview}"))
        for item in post.should_fix:
            console.print(Text(f"  [검토] {item}"))
        for item in post.notes:
            console.print(Text(f"  [알림] {item}"))
    numbers = {post.post_id: post.number for post in outcome.posts}
    usage = Table("글", "단계", "모델 · effort", "비용(USD)", "시간(초)", "5시간 · 7일 사용률", "실패")
    for call in outcome.usage:
        rates = " · ".join(_percent(value) for value in (call.five_hour_utilization, call.seven_day_utilization))
        cells = (
            "-" if call.post_id is None else str(numbers.get(call.post_id, call.post_id)),
            call.step,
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
        console.print("발행은 사람이 합니다 — 태그 · 카테고리는 발행 창에서 넣으세요 (미리보기의 태그)")


@app.command()
def save(
    post_dir: Annotated[Path, typer.Option("--post-dir", help="글 패키지 폴더 — post.json 이 있는 곳")],
    confirm: Annotated[
        bool, typer.Option("--confirm", help="「저장」을 누르기 직전 대조 결과 · 화면 폴더를 보이고 y 를 받아야 누른다")
    ] = False,
) -> None:
    """글 패키지 하나를 임시저장한다 (발행하지 않는다). 화면은 <글 폴더>/save/<시각>/ 에 남는다."""
    console = Console()
    try:
        outcome = run_save(
            load_settings(), post_dir, confirm=_ask_in_terminal if confirm else None, trigger_type="MANUAL"
        )
    except (ConfigError, DatabaseError) as exc:
        console.print(Text(str(exc)))
        raise typer.Exit(code=1) from exc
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
    # 입력이 없거나(EOF) y 가 아니면 누르지 않는다 (D105)
    Console().print(Text(summary))
    try:
        answer = input("「저장」을 누를까요? y 를 입력하면 누릅니다 [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() == "y"


def _percent(value: float | None) -> str:
    # 사용률은 0 ~ 1 — 사람에게는 %
    return "-" if value is None else f"{value * 100:.0f}%"


@app.command()
def trends(
    topic: Annotated[str | None, typer.Option(help="policy · economy · finance (없으면 전체)")] = None,
    days: Annotated[int, typer.Option(min=1, help="오늘 포함 최근 며칠의 수집 결과")] = 7,
    status: Annotated[str, typer.Option(help="NEW · USED · SKIPPED · EXCLUDED · ALL")] = "NEW",
    limit: Annotated[int, typer.Option(min=1, help="최대 행 수")] = 30,
    as_json: Annotated[bool, typer.Option("--json", help="표 대신 JSON 으로")] = False,
) -> None:
    """쌓인 후보를 키워드마다 가장 최근 스냅샷으로, 점수 높은 순으로 보여 준다."""
    console = Console()
    if topic is not None and topic.lower() not in TOPICS:
        console.print(Text(f"--topic 은 {' · '.join(TOPICS)} 중 하나여야 합니다 (받은 값: {topic})"))
        raise typer.Exit(code=2)
    if status.upper() not in STATUSES:
        console.print(Text(f"--status 는 {' · '.join(STATUSES)} 중 하나여야 합니다 (받은 값: {status})"))
        raise typer.Exit(code=2)
    since = (now_kst().date() - timedelta(days=days - 1)).isoformat()
    try:
        connection = connect(load_settings().paths.db_file)
    except (ConfigError, DatabaseError) as exc:
        console.print(Text(str(exc)))
        raise typer.Exit(code=1) from exc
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
        "주제", "상태", "출처", "월간 PC", "월간 모바일", "경쟁 정도", "블로그 문서 수", "증가율", "점수", "수집일"
    )
    # 좁은 터미널에서 다른 칸이 줄더라도 키워드는 줄바꿈 · 생략 없이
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
        "-" if row.doc_count is None else f"{row.doc_count:,}",
        _growth(row.trend_multiple),
        "-" if row.score is None else f"{row.score:.2f}",
        row.collected_on,
    )


def _growth(multiple: float | None) -> str:
    # 저장 값은 배수(1.24) — 사람에게는 검색량 증가율(+24%)로 보임
    return "-" if multiple is None else f"{(multiple - 1) * 100:+.0f}%"


def _count(value: int | None) -> str:
    # NULL = 검색광고가 '< 10' 으로 준 값 (D77)
    return "< 10" if value is None else f"{value:,}"


@db_app.command("backup")
def db_backup(
    out: Annotated[Path | None, typer.Option(help="백업 파일 경로 (기본: data/backups/blog-<시각>.db)")] = None,
) -> None:
    """실행 중에도 일관된 DB 사본을 만든다 (VACUUM INTO). 복원은 이 사본으로 한다."""
    console = Console()
    try:
        settings = load_settings()
        target = out or settings.paths.data_dir / "backups" / f"blog-{now_kst():%Y%m%d-%H%M%S}.db"
        # 마이그레이션 없이 — 스키마를 올리기 전의 사본을 뜰 수 있게
        connection = open_existing(settings.paths.db_file)
        try:
            backup_db(connection, target)
        finally:
            connection.close()
    except (ConfigError, DatabaseError) as exc:
        console.print(Text(str(exc)))
        raise typer.Exit(code=1) from exc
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
    try:
        settings = load_settings()
        target = out or settings.paths.data_dir / "exports" / f"{table}-{now_kst():%Y%m%d-%H%M%S}.{export_format}"
        connection = open_existing(settings.paths.db_file)
        try:
            count = export_table(connection, table, "csv" if export_format == "csv" else "json", target)
        finally:
            connection.close()
    except (ConfigError, DatabaseError) as exc:
        console.print(Text(str(exc)))
        raise typer.Exit(code=1) from exc
    console.print(Text(f"{count}행을 내보냈습니다: {target}"))
