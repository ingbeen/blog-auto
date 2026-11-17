"""`blog` 명령 (DESIGN §7.9)."""

import os
from functools import partial

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from blog_auto import doctor as doctor_checks
from blog_auto.agent.isolation import probe_isolation
from blog_auto.browser import chrome
from blog_auto.config import DEFAULT_ENV_FILE, ConfigError, load_settings

app = typer.Typer(no_args_is_help=True, add_completion=False)
chrome_app = typer.Typer(no_args_is_help=True, help="블로그 전용 크롬 프로필")
app.add_typer(chrome_app, name="chrome")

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
