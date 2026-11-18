"""`blog` 명령 (DESIGN §7.9)."""

import json
import os
from dataclasses import asdict
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Column, Table
from rich.text import Text

from blog_auto import doctor as doctor_checks
from blog_auto.agent.isolation import probe_isolation
from blog_auto.browser import chrome
from blog_auto.clock import now_kst
from blog_auto.collector.command import run_collect
from blog_auto.config import DEFAULT_ENV_FILE, ConfigError, load_settings
from blog_auto.db.connection import DatabaseError, connect
from blog_auto.db.keywords import TrendRow, query_trends
from blog_auto.db.maintenance import backup as backup_db
from blog_auto.db.maintenance import export_table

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
        connection = connect(settings.paths.db_file)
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
        connection = connect(settings.paths.db_file)
        try:
            count = export_table(connection, table, "csv" if export_format == "csv" else "json", target)
        finally:
            connection.close()
    except (ConfigError, DatabaseError) as exc:
        console.print(Text(str(exc)))
        raise typer.Exit(code=1) from exc
    console.print(Text(f"{count}행을 내보냈습니다: {target}"))
