"""`blog` 명령 — doctor 는 점검 결과대로 종료 코드를 내고, chrome login 은 전용 프로필 크롬을 연다.
trends 는 DB 의 후보를 보여 주고, db export 는 파일을 쓰고, collect 는 빠진 키를 알려 준다."""

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from blog_auto import cli, doctor
from blog_auto.browser import chrome
from blog_auto.clock import KST
from blog_auto.config import BrowserConfig, Settings, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.doctor import CheckResult, Status

runner = CliRunner()

WriteConfig = Callable[[dict[str, str]], Path]


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    loaded = load_settings(write_config({}), tmp_path / ".env")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)
    return loaded


def test_help_lists_doctor_command() -> None:
    """`blog --help` 에 doctor 하위 명령이 보인다.

    Given: blog 명령
    When: --help 로 부르면
    Then: 종료 코드 0, 출력에 doctor
    """
    result = runner.invoke(cli.app, ["--help"])

    assert result.exit_code == 0
    assert "doctor" in result.output


@pytest.mark.parametrize(("status", "exit_code"), [(Status.OK, 0), (Status.FAIL, 1), (Status.SKIPPED, 1)])
def test_doctor_exit_code_follows_results(monkeypatch: pytest.MonkeyPatch, status: Status, exit_code: int) -> None:
    """전부 정상일 때만 종료 코드 0 이다 — 건너뜀도 정상이 아니다.

    Given: 점검 결과가 한 줄인 doctor
    When: blog doctor 를 부르면
    Then: 정상이면 0, 실패 · 건너뜀이면 1
    """
    monkeypatch.setattr(doctor, "run_checks", lambda **_: [CheckResult("설정", status, "내용")])

    result = runner.invoke(cli.app, ["doctor"])

    assert result.exit_code == exit_code


def test_doctor_prints_brackets_literally(monkeypatch: pytest.MonkeyPatch) -> None:
    """내용의 대괄호(`[browser]`)가 rich 마크업으로 사라지지 않는다.

    Given: 내용에 "[browser] chrome_path" 가 든 결과
    When: blog doctor 를 부르면
    Then: 출력에 그 글자가 그대로 있다
    """
    detail = "config.toml 의 [browser] chrome_path 를 확인하세요"
    monkeypatch.setattr(doctor, "run_checks", lambda **_: [CheckResult("크롬", Status.FAIL, detail)])

    result = runner.invoke(cli.app, ["doctor"])

    assert "[browser] chrome_path" in result.output


def test_chrome_login_opens_profile(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    """`blog chrome login` 은 설정의 브라우저 값으로 로그인용 크롬을 한 번 연다.

    Given: 예시 설정
    When: blog chrome login 을 부르면
    Then: 종료 코드 0, 설정의 [browser] 로 한 번 열림
    """
    opened: list[BrowserConfig] = []
    monkeypatch.setattr(chrome, "open_for_login", opened.append)

    result = runner.invoke(cli.app, ["chrome", "login"])

    assert result.exit_code == 0
    assert opened == [settings.browser]


def test_chrome_login_reports_failure(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    """크롬을 열지 못하면 이유를 보여 주고 종료 코드 1 이다.

    Given: 실행에 실패하는 크롬
    When: blog chrome login 을 부르면
    Then: 종료 코드 1, 출력에 이유
    """

    def fail(_: BrowserConfig) -> None:
        raise chrome.ChromeError("크롬을 실행하지 못했습니다: [browser] chrome_path")

    monkeypatch.setattr(chrome, "open_for_login", fail)

    result = runner.invoke(cli.app, ["chrome", "login"])

    assert result.exit_code == 1
    assert "[browser] chrome_path" in result.output


NOW = datetime(2026, 11, 18, 9, 0, tzinfo=KST)


@pytest.fixture
def db_settings(write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """DB · 실행 폴더를 tmp_path 로 돌린 설정 — 실제 data/ 를 건드리지 않게. 오늘은 2026-11-18 로 고정."""
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
        }
    )
    loaded = load_settings(config_file, tmp_path / ".env")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)
    monkeypatch.setattr(cli, "now_kst", lambda: NOW)
    connection = connect(loaded.paths.db_file)
    keyword_id = save_keyword(
        connection, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW.isoformat()
    )
    upsert_snapshot(
        connection,
        Snapshot(
            keyword_id=keyword_id,
            collected_on="2026-11-18",
            origin="SEED",
            monthly_pc=None,
            monthly_mobile=21200,
            comp_idx="높음",
            doc_count=1000,
            trend_multiple=1.5,
            score=12.3,
            raw={},
        ),
    )
    connection.close()
    return loaded


def test_trends_json_lists_latest_candidates(db_settings: Settings) -> None:
    """`blog trends --json` 은 조건에 맞는 후보를 JSON 목록으로 낸다.

    Given: 오늘 수집된 POLICY 후보 하나
    When: blog trends --topic policy --json 을 부르면
    Then: 종료 코드 0, 그 키워드 한 행
    """
    result = runner.invoke(cli.app, ["trends", "--topic", "policy", "--json"])

    rows = json.loads(result.output)
    assert result.exit_code == 0
    assert [(row["keyword"], row["monthly_pc"], row["score"]) for row in rows] == [("연말정산", None, 12.3)]


def test_trends_table_shows_under_ten(db_settings: Settings) -> None:
    """표에서 NULL 월간 검색수는 「< 10」으로 보인다 (D77).

    Given: 월간 PC 검색수가 NULL 인 후보, 넓은 화면 (내용 확인용 — 좁으면 rich 가 칸을 줄임)
    When: blog trends 를 부르면
    Then: 출력에 < 10 과 키워드
    """
    result = runner.invoke(cli.app, ["trends"], env={"COLUMNS": "200"})

    assert result.exit_code == 0
    assert "< 10" in result.output
    assert "연말정산" in result.output


@pytest.mark.parametrize("args", [["trends", "--topic", "sports"], ["trends", "--status", "DONE"]])
def test_trends_rejects_unknown_choices(db_settings: Settings, args: list[str]) -> None:
    """모르는 주제 · 상태는 거부하고 고를 수 있는 값을 알려 준다.

    Given: --topic sports 또는 --status DONE
    When: 부르면
    Then: 종료 코드 2, 출력에 「중 하나여야」
    """
    result = runner.invoke(cli.app, args)

    assert result.exit_code == 2
    assert "중 하나여야" in result.output


def test_db_export_writes_csv(db_settings: Settings, tmp_path: Path) -> None:
    """`blog db export` 는 지정한 경로에 CSV 를 쓰고 행 수를 알린다.

    Given: keywords 1행
    When: blog db export --table keywords --format csv --out <경로> 를 부르면
    Then: 종료 코드 0, 파일이 BOM 으로 시작, 출력에 1행
    """
    out = tmp_path / "keywords.csv"

    result = runner.invoke(cli.app, ["db", "export", "--table", "keywords", "--format", "csv", "--out", str(out)])

    assert result.exit_code == 0
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "1행" in result.output


def test_collect_reports_missing_keys(db_settings: Settings) -> None:
    """키가 비면 `blog collect` 는 어느 키를 채울지 알려 주고 종료 코드 1 이다.

    Given: .env 가 없는 설정
    When: blog collect 를 부르면
    Then: 종료 코드 1, 출력에 NAVER_CLIENT_ID 와 SETUP 안내
    """
    result = runner.invoke(cli.app, ["collect"])

    assert result.exit_code == 1
    assert "NAVER_CLIENT_ID" in result.output
    assert "docs/SETUP.md" in result.output
