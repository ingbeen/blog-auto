"""`blog` 명령 — doctor 는 점검 결과대로 종료 코드를 내고, chrome login 은 전용 프로필 크롬을 연다.
trends 는 DB 의 후보를 보여 주고, db export 는 파일을 쓰고, collect 는 빠진 키를 알려 주고,
write 는 잘못된 옵션을 거부하고 결과(미리보기 · 검토 · 사용량 · 임시저장)를 보여 주고,
save 는 글 패키지 하나를 임시저장하고, style extract 는 잘못된 옵션을 거부한다."""

import json
import sqlite3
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
from blog_auto.db.runs import AgentCallUsage
from blog_auto.db.schema import MIGRATIONS
from blog_auto.doctor import CheckResult, Status
from blog_auto.publisher.command import SaveCommandOutcome
from blog_auto.publisher.save import SaveOutcome, SaveReport
from blog_auto.writer.command import WriteOutcome, WriteRequest
from blog_auto.writer.post import PostOutcome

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


# ---------------------------------------------------------------- blog write


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["write", "--keyword", "근로장려금", "--pick", "2", "--no-save"], "하나만"),
        (["write", "--no-save"], "하나만"),
        (["write", "--pick", "2", "--format", "policy", "--no-save"], "--keyword 와 함께"),
        (["write", "--keyword", "근로장려금", "--format", "news", "--no-save"], "--keyword 와 함께"),
    ],
    ids=["both_modes", "no_mode", "format_with_pick", "unknown_format"],
)
def test_write_refuses_bad_options_before_running(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, args: list[str], message: str
) -> None:
    """잘못된 옵션은 실행 전에 거부한다 — 키워드 · 편수는 둘 중 하나, --format 은 --keyword 와 함께.

    Given: 옵션을 하나씩 어긴 명령
    When: blog write 를 부르면
    Then: 종료 코드 2, 고칠 방법, 글 작성은 시작하지 않음
    """
    monkeypatch.setattr(cli, "run_write", lambda *args, **kwargs: pytest.fail("실행되면 안 됨"))

    result = runner.invoke(cli.app, args)

    assert result.exit_code == 2
    assert message in result.output


def test_write_prints_preview_review_and_usage(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """결과에 미리보기 경로 · 사람이 볼 검증 항목 · 단계별 사용량(사용률은 %)이 나오고 종료 코드는 실행 결과다.

    Given: 글 1편이 DRAFTED 인 실행 결과 (미리보기 파일 있음), 단계 호출 2번
    When: blog write --keyword 근로장려금 --format policy --no-save
    Then: 종료 코드 0, 요청이 그대로 넘어감, 출력에 미리보기 경로 · [검토] 항목 · 「21% · 44%」
    """
    post_dir = tmp_path / "runs" / "20261118-0900-abcd" / "post-01-k7"
    post_dir.mkdir(parents=True)
    (post_dir / "preview.html").write_text("<html></html>", encoding="utf-8")
    post = PostOutcome(
        number=1,
        keyword="근로장려금",
        format="policy",
        post_id=7,
        post_dir=post_dir,
        status="DRAFTED",
        reason=None,
        title="근로장려금 신청 정리",
        failure=None,
        rewrites=0,
        should_fix=("[검증 · misleading] 블록 2: 「모두」 — 두 곳만 → 줄이기",),
        notes=(),
    )
    usage = [
        AgentCallUsage(None, "SELECT", "claude-opus-5-5", "high", 0.05, 10.0, 0.2, 0.44, None),
        AgentCallUsage(7, "RESEARCH", "claude-opus-5-5", "high", 2.1, 160.0, 0.21, 0.44, None),
    ]
    received: list[WriteRequest] = []

    def fake_run(settings: Settings, request: WriteRequest, **kwargs: object) -> WriteOutcome:
        received.append(request)
        return WriteOutcome(
            run_key="20261118-0900-abcd", run_dir=post_dir.parent, exit_code=0, posts=[post], usage=usage
        )

    monkeypatch.setattr(cli, "run_write", fake_run)

    result = runner.invoke(
        cli.app, ["write", "--keyword", "근로장려금", "--format", "policy", "--no-save"], env={"COLUMNS": "200"}
    )

    assert result.exit_code == 0
    assert received == [WriteRequest(keyword="근로장려금", pick=1, fmt="policy", tone=None, save=False)]
    assert str(post_dir / "preview.html") in result.output.replace("\n", "")
    assert "[검토] [검증 · misleading]" in result.output
    assert "21% · 44%" in result.output


def test_write_saves_unless_no_save(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """--no-save 를 빼면 다 쓴 뒤 임시저장하는 요청이 된다 (D102 — 08 에서 「--no-save 필수」를 풂).

    Given: 글 작성은 가짜로 바꿈
    When: blog write --keyword 근로장려금 (--no-save 없이)
    Then: 요청의 save 가 참, 결과 코드 그대로
    """
    received: list[WriteRequest] = []

    def fake_run(settings: Settings, request: WriteRequest, **kwargs: object) -> WriteOutcome:
        received.append(request)
        return WriteOutcome(run_key="k", run_dir=tmp_path, exit_code=0)

    monkeypatch.setattr(cli, "run_write", fake_run)

    result = runner.invoke(cli.app, ["write", "--keyword", "근로장려금"])

    assert result.exit_code == 0
    assert [request.save for request in received] == [True]


def test_save_prints_result_and_exit_code(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """blog save 는 저장 결과 · 화면 폴더를 보이고 결과대로 종료 코드를 낸다 — --confirm 이면 사람 확인을 넘긴다.

    Given: 저장에 성공하는 가짜 run_save
    When: blog save --post-dir <폴더> --confirm
    Then: 종료 코드 0, 「임시저장」 · 화면 폴더 · 발행 안내, 확인 함수를 받음
    """
    shots = tmp_path / "post" / "save" / "20261119-100000"
    report = SaveReport(outcomes=[SaveOutcome(tmp_path / "post", "근로장려금 정리", "SAVED", shots_dir=shots)])
    received: dict[str, object] = {}

    def fake_run(settings: Settings, post_dir: Path, **kwargs: object) -> SaveCommandOutcome:
        received.update(kwargs, post_dir=post_dir)
        return SaveCommandOutcome(exit_code=0, target=None, report=report, run_dir=tmp_path / "runs" / "r", error=None)

    monkeypatch.setattr(cli, "run_save", fake_run)

    result = runner.invoke(cli.app, ["save", "--post-dir", str(tmp_path / "post"), "--confirm"], env={"COLUMNS": "250"})

    assert result.exit_code == 0
    assert "임시저장" in result.output
    assert str(shots) in result.output.replace("\n", "")
    assert "발행은 사람이 합니다" in result.output
    assert received["post_dir"] == tmp_path / "post"
    assert callable(received["confirm"])


def test_save_refused_package_shows_why(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """브라우저 전에 걸린 패키지면 그 까닭과 종료 코드 1 — --confirm 이 없으면 확인 함수도 없다.

    Given: 패키지 검사에서 걸리는 가짜 run_save
    When: blog save --post-dir <폴더>
    Then: 종료 코드 1, 까닭이 출력에, 확인 함수 None
    """
    received: dict[str, object] = {}

    def fake_run(settings: Settings, post_dir: Path, **kwargs: object) -> SaveCommandOutcome:
        received.update(kwargs)
        return SaveCommandOutcome(
            exit_code=1, target=None, report=None, run_dir=None, error="그림 파일이 없습니다: x.png"
        )

    monkeypatch.setattr(cli, "run_save", fake_run)

    result = runner.invoke(cli.app, ["save", "--post-dir", str(tmp_path / "post")])

    assert result.exit_code == 1
    assert "그림 파일이 없습니다" in result.output
    assert received["confirm"] is None


def test_db_backup_does_not_migrate_before_copying(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """백업은 스키마를 올리지 않고 지금 상태 그대로 뜬다 — 「스키마를 올리기 전에 백업」이 되게 ([실측] 2026-11-18).

    Given: v1 · v2 마이그레이션만 돈 DB (키워드 한 행)
    When: blog db backup --out 을 부르면
    Then: 종료 코드 0, 원본과 사본 모두 user_version 2, 사본에 그 행
    """
    db_file = tmp_path / "data" / "blog.db"
    db_file.parent.mkdir()
    old = sqlite3.connect(db_file, autocommit=True)
    for migration in MIGRATIONS[:2]:
        migration(old)
    old.execute("PRAGMA user_version = 2")
    old.execute(
        "INSERT INTO keywords (KEYWORD, TOPIC, STATUS, FIRST_SEEN_AT, UPDATED_AT)"
        " VALUES ('연말정산', 'POLICY', 'NEW', '2026-11-18', '2026-11-18')"
    )
    old.close()
    loaded = load_settings(write_config({'db_file = "data/blog.db"': f'db_file = "{db_file}"'}), tmp_path / ".env")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)
    out = tmp_path / "backup.db"

    result = runner.invoke(cli.app, ["db", "backup", "--out", str(out)])

    versions = []
    for path in (db_file, out):
        opened = sqlite3.connect(path)
        versions.append(opened.execute("PRAGMA user_version").fetchone()[0])
        if path == out:
            assert opened.execute("SELECT KEYWORD FROM keywords").fetchall() == [("연말정산",)]
        opened.close()
    assert result.exit_code == 0
    assert versions == [2, 2]


def test_db_backup_of_missing_db_is_refused(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """경계: DB 파일이 없으면 빈 DB 를 만들어 백업하지 않고 알린다.

    Given: 없는 DB 경로
    When: blog db backup 을 부르면
    Then: 종료 코드 1, DB 파일은 여전히 없음
    """
    db_file = tmp_path / "data" / "blog.db"
    loaded = load_settings(write_config({'db_file = "data/blog.db"': f'db_file = "{db_file}"'}), tmp_path / ".env")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)

    result = runner.invoke(cli.app, ["db", "backup", "--out", str(tmp_path / "backup.db")])

    assert result.exit_code == 1
    assert not db_file.exists()


# ---------------------------------------------------------------- blog style extract


@pytest.mark.parametrize(
    "args",
    [
        ["style", "extract", "--name", "pack1"],
        ["style", "extract", "--name", "pack1", "--blog-id", "a_blog"],
        ["style", "extract", "--name", "pack1", "--count", "3", "--urls", "urls.txt"],
        ["style", "extract", "--name", "pack1", "--blog-id", "a_blog", "--count", "3", "--urls", "urls.txt"],
    ],
    ids=["no_source", "blog_without_count", "count_with_urls", "both_sources"],
)
def test_style_extract_refuses_bad_options_before_running(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    """글을 고르는 길은 「--blog-id + --count」나 「--urls」 하나 — 어기면 브라우저를 띄우기 전에 거부한다.

    Given: 옵션 조합을 어긴 명령
    When: blog style extract 를 부르면
    Then: 종료 코드 2, 고칠 방법, 추출은 시작하지 않음
    """
    monkeypatch.setattr(cli, "run_extract", lambda *args, **kwargs: pytest.fail("실행되면 안 됨"))

    result = runner.invoke(cli.app, args)

    assert result.exit_code == 2
    assert "--urls 만" in result.output
