import contextlib
import json
import sqlite3
from collections.abc import Callable
from datetime import date, datetime, time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from blog_auto import cli, doctor
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.invoke import RateLimit
from blog_auto.agent.isolation import ProbeReport
from blog_auto.browser import chrome
from blog_auto.clock import KST
from blog_auto.collector.command import CollectOutcome
from blog_auto.commenter.command import CommentCommandOutcome
from blog_auto.commenter.flow import BuddyState, CommentOutcome, CommentReport, Result, ThemeVisits
from blog_auto.config import AgentConfig, BrowserConfig, Settings, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.db.runs import AgentCallUsage
from blog_auto.db.schema import MIGRATIONS, apply_migration
from blog_auto.db.season import StoredEvent, upsert_events
from blog_auto.doctor import CheckResult, Status
from blog_auto.lock import lock_path, run_lock
from blog_auto.notify.message import RunComments
from blog_auto.notify.telegram import NotifyError
from blog_auto.publisher.command import SaveCommandOutcome
from blog_auto.publisher.save import SaveOutcome, SaveReport
from blog_auto.run import RunOutcome, RunRequest
from blog_auto.schedule import SchedulePaths, ScheduleStatus
from blog_auto.scrape.command import ScrapeOutcome
from blog_auto.scrape.measure import ScrapeSummary
from blog_auto.season.command import SeasonRefreshOutcome
from blog_auto.season.events import SeasonEvent
from blog_auto.season.refresh import SeasonReport
from blog_auto.writer.command import WriteOutcome, WriteRequest
from blog_auto.writer.post import PostOutcome

runner = CliRunner()

WriteConfig = Callable[[dict[str, str]], Path]


HOME_DIR_LINE = 'home_dir = "~/.blog-auto"'


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    loaded = load_settings(write_config({HOME_DIR_LINE: f'home_dir = "{tmp_path}"'}), tmp_path / ".env")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)
    return loaded


def test_help_lists_doctor_command() -> None:
    result = runner.invoke(cli.app, ["--help"])

    assert result.exit_code == 0
    assert "doctor" in result.output


@pytest.mark.parametrize(("status", "exit_code"), [(Status.OK, 0), (Status.FAIL, 1), (Status.SKIPPED, 1)])
def test_doctor_exits_zero_only_when_every_check_is_ok(
    monkeypatch: pytest.MonkeyPatch, status: Status, exit_code: int
) -> None:
    monkeypatch.setattr(doctor, "run_checks", lambda **_: [CheckResult("설정", status, "내용")])

    result = runner.invoke(cli.app, ["doctor"])

    assert result.exit_code == exit_code


def test_doctor_prints_brackets_literally(monkeypatch: pytest.MonkeyPatch) -> None:
    detail = "config.toml 의 [browser] chrome_path 를 확인하세요"
    monkeypatch.setattr(doctor, "run_checks", lambda **_: [CheckResult("크롬", Status.FAIL, detail)])

    result = runner.invoke(cli.app, ["doctor"])

    assert "[browser] chrome_path" in result.output


def test_chrome_login_opens_profile(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    opened: list[BrowserConfig] = []
    monkeypatch.setattr(chrome, "open_for_login", opened.append)

    result = runner.invoke(cli.app, ["chrome", "login"])

    assert result.exit_code == 0
    assert opened == [settings.browser]


def test_chrome_login_reports_failure(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    def fail(_: BrowserConfig) -> None:
        raise chrome.ChromeError("크롬을 실행하지 못했습니다: [browser] chrome_path")

    monkeypatch.setattr(chrome, "open_for_login", fail)

    result = runner.invoke(cli.app, ["chrome", "login"])

    assert result.exit_code == 1
    assert "[browser] chrome_path" in result.output


NOW = datetime(2026, 11, 18, 9, 0, tzinfo=KST)
IN_COMMENT_WINDOW = datetime(2026, 12, 15, 2, 0, 30, tzinfo=KST)


@pytest.fixture
def db_settings(write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
            HOME_DIR_LINE: f'home_dir = "{tmp_path}"',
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
            trend_multiple=1.5,
            search_increase=2345.6,
            rising=True,
            raw={},
        ),
    )
    connection.close()
    return loaded


def test_trends_json_lists_latest_candidates(db_settings: Settings) -> None:
    result = runner.invoke(cli.app, ["trends", "--topic", "policy", "--json"])

    rows = json.loads(result.output)
    assert result.exit_code == 0
    assert [(row["keyword"], row["monthly_pc"], row["search_increase"], row["rising"]) for row in rows] == [
        ("연말정산", None, 2345.6, True)
    ]


def test_trends_table_shows_null_monthly_searches_as_under_ten(db_settings: Settings) -> None:
    result = runner.invoke(cli.app, ["trends"], env={"COLUMNS": "200"})

    assert result.exit_code == 0
    assert "< 10" in result.output
    assert "연말정산" in result.output
    assert "+2,346" in result.output


def test_trends_table_shows_tiny_decreases_as_zero_not_minus_zero(db_settings: Settings) -> None:
    connection = connect(db_settings.paths.db_file)
    keyword_id = save_keyword(
        connection, keyword="근로장려금", topic="POLICY", exclusion_reason=None, now=NOW.isoformat()
    )
    upsert_snapshot(connection, Snapshot(keyword_id, "2026-11-18", "SEED", 10, 10, None, 0.997, -0.3, False, {}))
    connection.close()

    result = runner.invoke(cli.app, ["trends", "--json"])
    table = runner.invoke(cli.app, ["trends"], env={"COLUMNS": "200"})

    assert [row["search_increase"] for row in json.loads(result.output) if row["keyword"] == "근로장려금"] == [-0.3]
    assert ("-0 " in table.output, "+0 " in table.output) == (False, True)
    assert ("-0%" in table.output, "+0%" in table.output) == (False, True)


@pytest.mark.parametrize("args", [["trends", "--topic", "sports"], ["trends", "--status", "DONE"]])
def test_trends_rejects_unknown_choices(db_settings: Settings, args: list[str]) -> None:
    result = runner.invoke(cli.app, args)

    assert result.exit_code == 2
    assert "중 하나여야" in result.output


def test_db_export_writes_csv(db_settings: Settings, tmp_path: Path) -> None:
    out = tmp_path / "keywords.csv"

    result = runner.invoke(cli.app, ["db", "export", "--table", "keywords", "--format", "csv", "--out", str(out)])

    assert result.exit_code == 0
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "1행" in result.output


def test_collect_reports_missing_keys(db_settings: Settings) -> None:
    result = runner.invoke(cli.app, ["collect"])

    assert result.exit_code == 1
    assert "NAVER_CLIENT_ID" in result.output
    assert "docs/SETUP.md" in result.output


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
    monkeypatch.setattr(cli, "run_write", lambda *args, **kwargs: pytest.fail("실행되면 안 됨"))

    result = runner.invoke(cli.app, args)

    assert result.exit_code == 2
    assert message in result.output


def test_write_prints_review_and_usage(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    post_dir = tmp_path / "runs" / "20261118-0900-abcd" / "post-01-k7"
    post_dir.mkdir(parents=True)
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
        rewrites=1,
        notes=(),
        revised_reviews=2,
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
    assert "재작성에 넘긴 검토 2건" in result.output
    assert "21% · 44%" in result.output


def test_write_saves_unless_no_save(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    received: list[WriteRequest] = []

    def fake_run(settings: Settings, request: WriteRequest, **kwargs: object) -> WriteOutcome:
        received.append(request)
        return WriteOutcome(run_key="k", run_dir=tmp_path, exit_code=0)

    monkeypatch.setattr(cli, "run_write", fake_run)

    result = runner.invoke(cli.app, ["write", "--keyword", "근로장려금"])

    assert result.exit_code == 0
    assert [request.save for request in received] == [True]


def test_save_prints_result_and_exit_code(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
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


@pytest.mark.parametrize(
    ("result", "clicked", "posted", "label"),
    [
        ("FAILED", True, True, "실패 · 등록됨"),
        ("STOPPED", True, False, "멈춤 · 등록 확인 못 함"),
    ],
    ids=["posted", "unconfirmed"],
)
def test_comment_table_marks_a_clicked_comment_that_ended_badly_and_shows_its_text(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    result: Result,
    clicked: bool,
    posted: bool,
    label: str,
) -> None:
    text = "와 웨이팅 11팀이라니 진짜 맛집인가 봐요ㅎㅎ"
    outcome = CommentOutcome(
        address="https://blog.naver.com/a_blog/1",
        blog_id="a_blog",
        log_no="1",
        title="칼국수 후기",
        result=result,
        reason="공감 버튼을 기다리다 시간이 다 됐습니다",
        comment=text,
        clicked=clicked,
        posted=posted,
    )
    report = CommentReport(outcomes=[outcome])
    monkeypatch.setattr(
        cli,
        "run_comment",
        lambda *_args, **_kwargs: CommentCommandOutcome(
            exit_code=1, report=report, run_dir=tmp_path / "runs" / "r", started_at=NOW
        ),
    )

    shown = runner.invoke(cli.app, ["comment"], env={"COLUMNS": "250"})

    assert label in shown.output
    assert text in shown.output
    assert "공감 버튼을 기다리다" in shown.output


def test_comment_table_adds_no_posting_mark_to_a_failure_before_clicking(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    outcome = CommentOutcome(
        address="https://blog.naver.com/a_blog/1",
        blog_id="a_blog",
        log_no="1",
        title="칼국수 후기",
        result="FAILED",
        reason="본문을 읽지 못했습니다",
        comment="누르기 전에 멈춘 초안",
    )
    report = CommentReport(outcomes=[outcome])
    monkeypatch.setattr(
        cli,
        "run_comment",
        lambda *_args, **_kwargs: CommentCommandOutcome(
            exit_code=1, report=report, run_dir=tmp_path / "runs" / "r", started_at=NOW
        ),
    )

    shown = runner.invoke(cli.app, ["comment"], env={"COLUMNS": "250"})

    assert "본문을 읽지 못했습니다" in shown.output
    assert "등록" not in shown.output
    assert "누르기 전에 멈춘 초안" not in shown.output


def test_comment_table_marks_neighbor_finding_posts_and_prints_their_warnings(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    warning = "글 화면의 이웃 버튼이 「이웃 신청중」이라 건너뜁니다 — 처음 보는 버튼 글자입니다 (https://blog.naver.com/a_blog/1)"
    outcome = CommentOutcome(
        address="https://blog.naver.com/a_blog/1",
        blog_id="a_blog",
        log_no="1",
        title="칼국수 후기",
        result="SKIPPED",
        reason=warning,
        skip_kind="buddy_unknown",
        warning=warning,
    )
    report = CommentReport(outcomes=[outcome], theme=ThemeVisits(pages=1))
    monkeypatch.setattr(
        cli,
        "run_comment",
        lambda *_args, **_kwargs: CommentCommandOutcome(
            exit_code=0, report=report, run_dir=tmp_path / "runs" / "r", started_at=NOW
        ),
    )

    shown = runner.invoke(cli.app, ["comment"], env={"COLUMNS": "250"})

    assert "[이웃 찾기] a_blog/1" in shown.output
    assert "이웃 찾기: 목록 1쪽 · 등록 0" in shown.output
    assert f"[경고] {warning}" in shown.output


@pytest.mark.parametrize(
    ("buddy", "label", "reason_shown"),
    [("REQUESTED", "등록 · 서로이웃 신청", False), ("PENDING", "등록 · 이미 신청 중", True)],
    ids=["requested", "pending"],
)
def test_comment_table_shows_the_request_result_and_message_after_a_neighbor_finding_comment(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    buddy: BuddyState,
    label: str,
    reason_shown: bool,
) -> None:
    outcome = CommentOutcome(
        address="https://blog.naver.com/a_blog/1",
        blog_id="a_blog",
        log_no="1",
        title="칼국수 후기",
        result="COMMENTED",
        comment="웨이팅 11팀이라니 진짜 맛집인가 봐요ㅎㅎ",
        liked=True,
        clicked=True,
        posted=True,
        buddy=buddy,
        buddy_reason="이미 서로이웃을 신청해 둔 블로거입니다",
        buddy_message="칼국수 글 잘 봤어요 서로이웃 해요",
    )
    report = CommentReport(outcomes=[outcome], theme=ThemeVisits(pages=1))
    monkeypatch.setattr(
        cli,
        "run_comment",
        lambda *_args, **_kwargs: CommentCommandOutcome(
            exit_code=0, report=report, run_dir=tmp_path / "runs" / "r", started_at=NOW
        ),
    )

    shown = runner.invoke(cli.app, ["comment"], env={"COLUMNS": "250"})

    assert label in shown.output
    assert "[서로이웃] 칼국수 글 잘 봤어요 서로이웃 해요" in shown.output
    assert ("이미 서로이웃을 신청해 둔 블로거입니다" in shown.output) is reason_shown


@pytest.mark.parametrize(("args", "run_limit"), [([], None), (["--comment-count", "3"], 3)], ids=["daily", "count"])
def test_comment_passes_its_comment_count_as_the_run_limit(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, args: list[str], run_limit: int | None
) -> None:
    received: list[object] = []

    def fake_comment(*_args: object, **kwargs: object) -> CommentCommandOutcome:
        received.append(kwargs["run_limit"])
        return CommentCommandOutcome(
            exit_code=0, report=CommentReport(), run_dir=tmp_path / "runs" / "r", started_at=NOW
        )

    monkeypatch.setattr(cli, "run_comment", fake_comment)

    shown = runner.invoke(cli.app, ["comment", *args])

    assert shown.exit_code == 0
    assert received == [run_limit]


@pytest.mark.parametrize(("trigger", "summaries", "quitter"), [("schedule", 1, True), ("manual", 0, False)])
def test_only_a_scheduled_comment_sends_a_summary_after_a_clean_run_and_quits_the_running_chrome(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, trigger: str, summaries: int, quitter: bool
) -> None:
    sender = RecordingSender()
    monkeypatch.setattr(cli, "telegram_sender", lambda _: sender)
    monkeypatch.setattr(cli, "now_kst", lambda: IN_COMMENT_WINDOW)
    received: list[dict[str, object]] = []

    def fake_comment(*_args: object, **kwargs: object) -> CommentCommandOutcome:
        received.append(kwargs)
        return CommentCommandOutcome(
            exit_code=0, report=CommentReport(), run_dir=tmp_path / "runs" / "r", started_at=NOW
        )

    monkeypatch.setattr(cli, "run_comment", fake_comment)

    result = runner.invoke(cli.app, ["comment", "--trigger", trigger])

    assert result.exit_code == 0
    assert len(sender.sent) == summaries
    assert all(text.splitlines()[0] == "[blog-auto] 11-18(수) 09:00 예약 blog comment 실행" for text, _ in sender.sent)
    assert (received[0]["chrome_quitter"] is chrome.quit_running) is quitter
    assert received[0]["trigger_type"] == trigger.upper()


@pytest.mark.parametrize(
    ("trigger", "wait_seconds", "deadline"),
    [("schedule", 164 * 60, datetime(2026, 12, 15, 4, 45, tzinfo=KST)), ("manual", 0, None)],
)
def test_only_a_scheduled_comment_waits_for_the_lock_and_runs_until_the_comment_end_time(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    trigger: str,
    wait_seconds: int,
    deadline: datetime | None,
) -> None:
    monkeypatch.setattr(cli, "telegram_sender", lambda _: RecordingSender())
    monkeypatch.setattr(cli, "now_kst", lambda: IN_COMMENT_WINDOW)
    waits: list[float] = []
    deadlines: list[object] = []

    def recording_lock(_path: Path, *, wait_seconds: float = 0) -> contextlib.AbstractContextManager[None]:
        waits.append(wait_seconds)
        return contextlib.nullcontext()

    def fake_comment(*_args: object, **kwargs: object) -> CommentCommandOutcome:
        deadlines.append(kwargs["deadline"])
        return CommentCommandOutcome(
            exit_code=0, report=CommentReport(), run_dir=tmp_path / "runs" / "r", started_at=NOW
        )

    monkeypatch.setattr(cli, "run_lock", recording_lock)
    monkeypatch.setattr(cli, "run_comment", fake_comment)

    runner.invoke(cli.app, ["comment", "--trigger", trigger])

    assert (waits, deadlines) == ([wait_seconds], [deadline])


@pytest.mark.parametrize("moment", [datetime(2026, 12, 15, 4, 45, tzinfo=KST), NOW], ids=["at_the_end", "daytime"])
def test_a_scheduled_comment_outside_its_window_alerts_and_takes_no_lock(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, moment: datetime
) -> None:
    sender = RecordingSender()
    monkeypatch.setattr(cli, "telegram_sender", lambda _: sender)
    monkeypatch.setattr(cli, "now_kst", lambda: moment)
    monkeypatch.setattr(cli, "run_lock", lambda *_args, **_kwargs: pytest.fail("잠금을 잡으면 안 됨"))
    monkeypatch.setattr(cli, "run_comment", lambda *_args, **_kwargs: pytest.fail("돌면 안 됨"))

    result = runner.invoke(cli.app, ["comment", "--trigger", "schedule"], env={"COLUMNS": "250"})

    assert result.exit_code == 1
    assert len(sender.sent) == 1
    alert = sender.sent[0][0]
    assert alert.splitlines()[0] == "\N{LARGE RED CIRCLE} 확인 필요 — 실행 시작 안 함"
    assert f"시작하지 않았습니다 — 지금({moment:%H:%M})이 댓글 예약 시각 02:00 ~ 종료 시각 04:45 밖입니다" in alert
    assert "blog schedule status --comment" in alert


@pytest.mark.parametrize(("trigger", "alerts"), [("schedule", 1), ("manual", 0)])
def test_a_comment_refused_by_the_lock_alerts_with_its_name_only_when_scheduled(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, trigger: str, alerts: int
) -> None:
    sender = RecordingSender()
    monkeypatch.setattr(cli, "telegram_sender", lambda _: sender)
    monkeypatch.setattr(cli, "now_kst", lambda: datetime(2026, 12, 15, 4, 44, 30, tzinfo=KST))
    monkeypatch.setattr(cli, "run_comment", lambda *_args, **_kwargs: pytest.fail("돌면 안 됨"))

    with run_lock(lock_path(settings.paths.home_dir)):
        result = runner.invoke(cli.app, ["comment", "--trigger", trigger], env={"COLUMNS": "250"})

    assert result.exit_code == 1
    assert len(sender.sent) == alerts
    if alerts:
        assert "예약 blog comment 실행을 시작하지 않았습니다 — 다른 blog 실행" in sender.sent[0][0]


def test_a_scheduled_comment_without_telegram_values_does_not_start(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_: Settings) -> None:
        raise NotifyError("알림을 켰는데 .env 에 TELEGRAM_BOT_TOKEN 이 없습니다")

    monkeypatch.setattr(cli, "telegram_sender", refuse)
    monkeypatch.setattr(cli, "run_comment", lambda *_args, **_kwargs: pytest.fail("돌면 안 됨"))

    result = runner.invoke(cli.app, ["comment", "--trigger", "schedule"], env={"COLUMNS": "250"})

    assert result.exit_code == 1
    assert "TELEGRAM_BOT_TOKEN" in result.output


def test_db_backup_does_not_migrate_before_copying(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "data" / "blog.db"
    db_file.parent.mkdir()
    old = sqlite3.connect(db_file, autocommit=True)
    for statements in MIGRATIONS[:2]:
        apply_migration(old, statements)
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
    db_file = tmp_path / "data" / "blog.db"
    loaded = load_settings(write_config({'db_file = "data/blog.db"': f'db_file = "{db_file}"'}), tmp_path / ".env")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)

    result = runner.invoke(cli.app, ["db", "backup", "--out", str(tmp_path / "backup.db")])

    assert result.exit_code == 1
    assert not db_file.exists()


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
    monkeypatch.setattr(cli, "run_extract", lambda *args, **kwargs: pytest.fail("실행되면 안 됨"))

    result = runner.invoke(cli.app, args)

    assert result.exit_code == 2
    assert "--urls 만" in result.output


@pytest.mark.parametrize("command", ["post", "comment"])
def test_scheduled_commands_refuse_an_unknown_trigger(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.setattr(cli, "run_pipeline", lambda *args, **kwargs: pytest.fail("실행되면 안 됨"))
    monkeypatch.setattr(cli, "run_comment", lambda *args, **kwargs: pytest.fail("실행되면 안 됨"))

    result = runner.invoke(cli.app, [command, "--trigger", "nightly"])

    assert result.exit_code == 2
    assert "manual · schedule" in result.output


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["run"], RunRequest(post_count=None, comment_count=None, save=True, trigger="MANUAL", comments=True)),
        (
            ["run", "--post-count", "1"],
            RunRequest(post_count=1, comment_count=None, save=True, trigger="MANUAL", comments=True),
        ),
        (
            ["run", "--post-count", "1", "--comment-count", "5"],
            RunRequest(post_count=1, comment_count=5, save=True, trigger="MANUAL", comments=True),
        ),
        (
            ["run", "--no-save"],
            RunRequest(post_count=None, comment_count=None, save=False, trigger="MANUAL", comments=True),
        ),
        (["post"], RunRequest(post_count=None, comment_count=None, save=True, trigger="MANUAL", comments=False)),
        (
            ["post", "--post-count", "1", "--no-save"],
            RunRequest(post_count=1, comment_count=None, save=False, trigger="MANUAL", comments=False),
        ),
        (
            ["post", "--trigger", "schedule"],
            RunRequest(post_count=None, comment_count=None, save=True, trigger="SCHEDULE", comments=False),
        ),
    ],
    ids=[
        "run_from_settings",
        "run_post_count",
        "run_both_counts",
        "run_no_save",
        "post_from_settings",
        "post_options",
        "post_schedule",
    ],
)
def test_run_passes_request_and_exit_code(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, args: list[str], expected: RunRequest
) -> None:
    received: list[RunRequest] = []

    def fake_run(settings: Settings, request: RunRequest, **kwargs: object) -> RunOutcome:
        received.append(request)
        return RunOutcome(exit_code=1, refused="다른 blog 실행이 진행 중입니다")

    monkeypatch.setattr(cli, "run_pipeline", fake_run)

    result = runner.invoke(cli.app, args)

    assert received == [expected]
    assert result.exit_code == 1
    assert "[시작 안 함] 다른 blog 실행이 진행 중입니다" in result.output


@pytest.mark.parametrize(("command", "shown"), [("post", "--post-count"), ("comment", "--comment-count")])
def test_trigger_option_is_left_out_of_the_help(command: str, shown: str) -> None:
    result = runner.invoke(cli.app, [command, "--help"])

    assert result.exit_code == 0
    assert shown in result.output
    assert "--trigger" not in result.output


def test_run_screen_says_why_no_comment_was_made(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = RunOutcome(exit_code=1, comments=RunComments(not_run="2편 중 1편 저장"))
    monkeypatch.setattr(cli, "run_pipeline", lambda *args, **kwargs: outcome)

    result = runner.invoke(cli.app, ["run"])

    assert "댓글 안 함 — 2편 중 1편 저장" in result.output


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, bool]] = []

    def send(self, text: str, *, silent: bool) -> None:
        self.sent.append((text, silent))


def test_notify_test_sends_one_message_silently_in_quiet_hours(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    sender = RecordingSender()
    monkeypatch.setattr(cli, "telegram_sender", lambda _: sender)
    monkeypatch.setattr(cli, "now_kst", lambda: datetime(2026, 11, 20, 7, 0, tzinfo=KST))

    result = runner.invoke(cli.app, ["notify", "test"])

    assert result.exit_code == 0
    assert len(sender.sent) == 1 and sender.sent[0][1] is True
    assert "무음 — 평일 무음 구간 00:00 ~ 08:00" in result.output


def test_notify_test_with_notify_disabled_says_so(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "telegram_sender", lambda _: None)

    result = runner.invoke(cli.app, ["notify", "test"])

    assert result.exit_code == 1
    assert "enabled = false" in result.output


@pytest.fixture
def schedule_paths_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SchedulePaths:
    paths = SchedulePaths(
        plist=tmp_path / "LaunchAgents" / "local.blog-auto.run.plist",
        blog_bin=tmp_path / ".venv" / "bin" / "blog",
        claude_dir=tmp_path / ".local" / "bin",
        log_dir=tmp_path / "Logs",
    )
    monkeypatch.setattr(cli, "schedule_paths", lambda *args, **kwargs: paths)
    return paths


@pytest.mark.parametrize("answer", ["", "n\n"], ids=["no_input", "no"])
def test_schedule_install_shows_plist_and_needs_y(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, schedule_paths_in_tmp: SchedulePaths, answer: str
) -> None:
    monkeypatch.setattr(cli, "install_schedule", lambda *args, **kwargs: pytest.fail("등록되면 안 됨"))

    result = runner.invoke(cli.app, ["schedule", "install"], input=answer)

    assert result.exit_code == 1
    assert "local.blog-auto.run" in result.output and "매일 00:30" in result.output
    assert "등록하지 않았습니다" in result.output
    assert not schedule_paths_in_tmp.plist.exists()


def test_schedule_install_with_y_installs_and_shows_status(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, schedule_paths_in_tmp: SchedulePaths
) -> None:
    installed: list[bytes] = []
    monkeypatch.setattr(cli, "install_schedule", lambda content, *args, **kwargs: installed.append(content))
    healthy = ScheduleStatus(schedule_paths_in_tmp.plist, time(0, 30), True, {"state": "not running"}, "enabled")
    monkeypatch.setattr(cli, "schedule_status", lambda *args, **kwargs: healthy)

    result = runner.invoke(cli.app, ["schedule", "install"], input="y\n")

    assert result.exit_code == 0
    assert len(installed) == 1 and b"local.blog-auto.run" in installed[0]
    assert "등록했습니다" in result.output
    assert "지금 로드됨: 예" in result.output


def test_schedule_install_with_comment_shows_the_comment_plist_at_its_own_time(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, schedule_paths_in_tmp: SchedulePaths
) -> None:
    monkeypatch.setattr(cli, "install_schedule", lambda *args, **kwargs: pytest.fail("등록되면 안 됨"))

    result = runner.invoke(cli.app, ["schedule", "install", "--comment"], input="n\n")

    assert result.exit_code == 1
    assert "local.blog-auto.comment" in result.output and "매일 02:00" in result.output


@pytest.mark.parametrize("command", ["install", "status", "remove"])
def test_schedule_commands_refuse_both_job_options_together(settings: Settings, command: str) -> None:
    result = runner.invoke(cli.app, ["schedule", command, "--scrape", "--comment"])

    assert result.exit_code == 2
    assert "함께 쓸 수 없습니다" in result.output


def _accounts_settings(write_config: WriteConfig, tmp_path: Path, *names: str) -> Settings:
    keys = tmp_path / "keys"
    (keys / "claude").mkdir(parents=True)
    for name in names:
        token = keys / "claude" / name
        token.write_text(f"sk-ant-oat01-{name}", encoding="utf-8")
        token.chmod(0o600)
    token_file = keys / "claude-oauth-token"
    token_file.symlink_to(Path("claude") / names[0])
    config_file = write_config({'token_file = "~/.blog-auto/keys/claude-oauth-token"': f'token_file = "{token_file}"'})
    return load_settings(config_file, tmp_path / ".env")


REJECTED = RateLimit(
    five_hour_utilization=0.0,
    seven_day_utilization=1.0,
    five_hour_resets_at=datetime(2026, 11, 22, 23, 20, tzinfo=KST),
    seven_day_resets_at=datetime(2026, 11, 23, 4, 0, tzinfo=KST),
    status="rejected",
)


@pytest.mark.parametrize(("args", "probed"), [(["usage"], ["main"]), (["usage", "--all"], ["main", "sub"])])
def test_usage_shows_rates_reset_times_and_status(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], probed: list[str]
) -> None:
    loaded = _accounts_settings(write_config, tmp_path, "main", "sub")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)
    seen: list[Path] = []

    def fake_probe(agent: AgentConfig, **_: object) -> ProbeReport:
        seen.append(agent.token_file)
        return ProbeReport(problems=("응답 없음",), total_cost_usd=0.0, rate_limit=REJECTED)

    monkeypatch.setattr(cli, "probe_isolation", fake_probe)

    result = runner.invoke(cli.app, args, env={"COLUMNS": "200"})

    assert result.exit_code == 0, result.output
    assert "main (지금 계정)" in result.output
    assert "7일 100% — 다시 참 11-23 04:00" in result.output
    assert "막힘" in result.output
    assert [path.name for path in seen] == (["claude-oauth-token"] if args == ["usage"] else probed)


def test_usage_without_rates_fails_with_the_problem(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loaded = _accounts_settings(write_config, tmp_path, "main")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)
    monkeypatch.setattr(
        cli,
        "probe_isolation",
        lambda agent, **_: ProbeReport(problems=("키 파일이 비어 있습니다",), total_cost_usd=None),
    )

    result = runner.invoke(cli.app, ["usage"], env={"COLUMNS": "200"})

    assert result.exit_code == 1
    assert "[문제] 키 파일이 비어 있습니다" in result.output


def _with_priority(loaded: Settings, *order: str) -> Settings:
    return loaded.model_copy(update={"agent": loaded.agent.model_copy(update={"accounts": list(order)})})


def test_account_list_shows_priority_resting_and_current_account(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loaded = _with_priority(_accounts_settings(write_config, tmp_path, "main", "sub", "rest"), "sub", "main")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)

    result = runner.invoke(cli.app, ["account", "list"], env={"COLUMNS": "400"})

    assert result.exit_code == 0, result.output
    assert "  1. sub\n  2. main\n" in result.output
    assert "쉬는 계정 (토큰은 있고 우선순위에 없음): rest" in result.output
    assert "지금 계정 (doctor · usage): main" in result.output


def test_account_list_exits_one_when_an_account_in_the_priority_would_stop_the_run(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loaded = _with_priority(_accounts_settings(write_config, tmp_path, "main"), "main", "gone")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)

    result = runner.invoke(cli.app, ["account", "list"], env={"COLUMNS": "400"})

    assert result.exit_code == 1
    assert "  2. gone  [문제] 저장된 계정이 아닙니다: gone" in result.output
    assert "blog run · blog post 가 시작을 거부합니다" in result.output


def test_account_list_with_an_empty_priority_says_runs_use_the_current_account(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loaded = _accounts_settings(write_config, tmp_path, "main", "sub")
    monkeypatch.setattr(cli, "load_settings", lambda: loaded)

    result = runner.invoke(cli.app, ["account", "list"], env={"COLUMNS": "400"})

    assert result.exit_code == 0, result.output
    assert "우선순위 (설정 [agent] accounts): 비어 있음 — 실행은 지금 계정 하나로 한다" in result.output
    assert "저장된 계정: main, sub" in result.output
    assert "지금 계정 (doctor · usage): main" in result.output


def test_season_table_shows_each_event_with_its_state_and_the_sources_to_fetch(db_settings: Settings) -> None:
    event = SeasonEvent("festival", "서울빛초롱축제", date(2026, 12, 5), date(2027, 1, 31), "청계천", "관광정보")
    connection = connect(db_settings.paths.db_file)
    upsert_events(connection, [StoredEvent("FESTIVAL", "20261205-서울빛초롱축제", event)], now=NOW.isoformat())
    connection.close()

    result = runner.invoke(cli.app, ["season"], env={"COLUMNS": "200"})

    assert result.exit_code == 0
    assert "급함" in result.output and "서울빛초롱축제" in result.output and "11-20" in result.output
    assert "받을 때가 된 출처: 특일 2026-11 · 2026-12" in result.output


def _failed_outcome(command: str, run_dir: Path) -> object:
    if command == "collect":
        return CollectOutcome("k", run_dir, 1, None, {}, {}, "인증에 실패해 수집을 멈췄습니다")
    if command == "comment":
        report = CommentReport(outcomes=[CommentOutcome("l", "a_blog", "1", "t", "FAILED", reason="본문을 읽지 못함")])
        return CommentCommandOutcome(exit_code=1, report=report, run_dir=run_dir, started_at=NOW)
    return WriteOutcome(run_key="k", run_dir=run_dir, exit_code=1, error="선정 단계 실패(other) — 응답 모양")


@pytest.mark.parametrize(
    ("args", "runner_name", "label"),
    [
        (["collect"], "run_collect", "blog collect"),
        (["write", "--keyword", "근로장려금"], "run_write", "blog write"),
        (["rewrite", "--post-dir", "runs/k/post-01-k1"], "run_rewrite", "blog rewrite"),
        (["comment"], "run_comment", "blog comment"),
    ],
    ids=["collect", "write", "rewrite", "comment"],
)
def test_each_manual_command_that_failed_sends_one_failure_alert(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, args: list[str], runner_name: str, label: str
) -> None:
    sender = RecordingSender()
    monkeypatch.setattr(cli, "telegram_sender", lambda _: sender)
    monkeypatch.setattr(cli, "load_rewrite_source", lambda *_args: object())
    outcome = _failed_outcome(args[0], tmp_path / "runs" / "k")
    monkeypatch.setattr(cli, runner_name, lambda *_args, **_kwargs: outcome)

    result = runner.invoke(cli.app, args, env={"COLUMNS": "250"})

    assert result.exit_code == 1
    assert len(sender.sent) == 1
    lines = sender.sent[0][0].splitlines()
    assert lines[0].startswith("\N{LARGE RED CIRCLE} 확인 필요 — ")
    assert lines[1].endswith(f"수동 {label} 실패 알림")


@pytest.mark.parametrize(("warnings", "sent"), [([], 0), (["뉴스 일정 AI: 응답 모양"], 1)], ids=["clean", "warned"])
def test_season_refresh_sends_a_failure_alert_only_when_it_warned(
    db_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, warnings: list[str], sent: int
) -> None:
    sender = RecordingSender()
    monkeypatch.setattr(cli, "telegram_sender", lambda _: sender)
    report = SeasonReport(warnings=warnings)
    outcome = SeasonRefreshOutcome("k", tmp_path / "runs" / "k", 1 if warnings else 0, report)
    monkeypatch.setattr(cli, "run_season_refresh", lambda *_args, **_kwargs: outcome)

    result = runner.invoke(cli.app, ["season", "--refresh"], env={"COLUMNS": "200"})

    assert len(sender.sent) == sent
    assert ("받음: 받은 것 없음" in result.output) is bool(warnings)


def test_a_manual_command_that_crashes_sends_an_urgent_alert_and_still_fails(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    sender = RecordingSender()
    monkeypatch.setattr(cli, "telegram_sender", lambda _: sender)

    def broken(*_args: object, **_kwargs: object) -> WriteOutcome:
        raise RuntimeError("그리는 쪽 고장")

    monkeypatch.setattr(cli, "run_write", broken)

    result = runner.invoke(cli.app, ["write", "--keyword", "근로장려금"])

    assert isinstance(result.exception, RuntimeError)
    assert "[긴급] 끝나지 못했습니다 — RuntimeError: 그리는 쪽 고장" in sender.sent[0][0]


def test_an_alert_that_cannot_be_sent_is_shown_and_keeps_the_exit_code(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse(_: Settings) -> None:
        raise NotifyError("알림을 켰는데 .env 에 TELEGRAM_BOT_TOKEN 이 없습니다")

    monkeypatch.setattr(cli, "telegram_sender", refuse)
    report = CommentReport(stopped="여유 있는 계정이 없습니다", stop_kind=FailureKind.LIMIT)
    outcome = CommentCommandOutcome(exit_code=0, report=report, run_dir=tmp_path / "runs" / "r", started_at=NOW)
    monkeypatch.setattr(cli, "run_comment", lambda *_args, **_kwargs: outcome)

    result = runner.invoke(cli.app, ["comment"], env={"COLUMNS": "250"})

    assert result.exit_code == 0
    assert "[알림] 알림을 보내지 못했습니다 — 알림을 켰는데" in result.output


SCRAPE_DAY = datetime(2026, 12, 9, 22, 30, tzinfo=KST)


def _scrape_outcome(run_dir: Path, error: str | None = None) -> ScrapeOutcome:
    summary = ScrapeSummary(screens={"daum_home": 60, "google_top": 270}, lines=330, picked=12, kept=8, rising=2)
    return ScrapeOutcome("s", run_dir, 0 if error is None else 1, summary, {}, {}, error)


def _scrape_ready(monkeypatch: pytest.MonkeyPatch) -> RecordingSender:
    sender = RecordingSender()
    monkeypatch.setattr(cli, "telegram_sender", lambda _: sender)
    monkeypatch.setattr(cli, "now_kst", lambda: SCRAPE_DAY)
    monkeypatch.setattr(cli, "require_collect_keys", lambda _: None)
    return sender


@pytest.mark.parametrize(("today", "runs"), [(date(2026, 12, 31), True), (date(2027, 1, 1), False)])
def test_scrape_runs_through_the_last_day_and_starts_nothing_after_it(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, today: date, runs: bool
) -> None:
    _scrape_ready(monkeypatch)
    monkeypatch.setattr(cli, "now_kst", lambda: datetime.combine(today, time(22, 30), tzinfo=KST))
    started: list[str] = []

    def scrape(*_args: object, **_kwargs: object) -> ScrapeOutcome:
        started.append("scrape")
        return _scrape_outcome(tmp_path / "runs" / "s")

    def collect(*_args: object, **_kwargs: object) -> CollectOutcome:
        started.append("collect")
        return CollectOutcome("c", tmp_path / "runs" / "c", 0, None, {}, {}, None)

    monkeypatch.setattr(cli, "run_scrape", scrape)
    monkeypatch.setattr(cli, "run_collect", collect)

    result = runner.invoke(cli.app, ["scrape", "--trigger", "schedule"], env={"COLUMNS": "250"})

    assert result.exit_code == 0, result.output
    assert started == (["scrape", "collect"] if runs else [])
    assert ("측정 기간(2026-12-31 까지)이 끝나" in result.output) is not runs


def test_a_crashed_scrape_still_runs_the_collection_and_then_fails(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sender = _scrape_ready(monkeypatch)
    collected: list[str] = []

    def broken(*_args: object, **_kwargs: object) -> ScrapeOutcome:
        raise RuntimeError("화면 파서 고장")

    def collect(_settings: Settings, *, trigger_type: str) -> CollectOutcome:
        collected.append(trigger_type)
        return CollectOutcome("c", tmp_path / "runs" / "c", 0, None, {}, {}, None)

    monkeypatch.setattr(cli, "run_scrape", broken)
    monkeypatch.setattr(cli, "run_collect", collect)

    result = runner.invoke(cli.app, ["scrape", "--trigger", "schedule"], env={"COLUMNS": "250"})

    assert isinstance(result.exception, RuntimeError)
    assert "[스크래핑 예외] RuntimeError: 화면 파서 고장" in result.output
    assert collected == ["SCHEDULE"]
    assert len(sender.sent) == 1
    assert sender.sent[0][0].splitlines()[1].endswith("예약 blog scrape 실패 알림")
    assert "[긴급] 끝나지 못했습니다 — RuntimeError: 화면 파서 고장" in sender.sent[0][0]


def test_scheduled_scrape_and_collect_failures_are_each_alerted_as_scheduled(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sender = _scrape_ready(monkeypatch)
    scraped = _scrape_outcome(tmp_path / "runs" / "s", error="AI 키워드 고르기 실패 — 한도")
    collected = CollectOutcome("c", tmp_path / "runs" / "c", 1, None, {}, {}, "인증에 실패해 수집을 멈췄습니다")
    monkeypatch.setattr(cli, "run_scrape", lambda *_args, **_kwargs: scraped)
    monkeypatch.setattr(cli, "run_collect", lambda *_args, **_kwargs: collected)

    result = runner.invoke(cli.app, ["scrape", "--trigger", "schedule"], env={"COLUMNS": "250"})

    heads = [text.splitlines()[1] for text, _ in sender.sent]
    assert result.exit_code == 1
    assert "수집: 저장 - ·" in result.output
    assert "[수집 실패] 인증에 실패해 수집을 멈췄습니다" in result.output
    assert len(heads) == 2
    assert heads[0].endswith("예약 blog scrape 실패 알림") and heads[1].endswith("예약 blog collect 실패 알림")
    assert sender.sent[0][0].splitlines()[0] == "\N{LARGE RED CIRCLE} 확인 필요 — 스크래핑 실패"


@pytest.mark.parametrize(("trigger", "alerts"), [("schedule", 1), ("manual", 0)])
def test_a_scrape_refused_by_the_lock_alerts_with_its_name_only_when_scheduled(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, trigger: str, alerts: int
) -> None:
    sender = _scrape_ready(monkeypatch)
    monkeypatch.setattr(cli, "run_scrape", lambda *_args, **_kwargs: pytest.fail("돌면 안 됨"))

    with run_lock(lock_path(settings.paths.home_dir)):
        result = runner.invoke(cli.app, ["scrape", "--trigger", trigger], env={"COLUMNS": "250"})

    assert result.exit_code == 1
    assert len(sender.sent) == alerts
    if alerts:
        assert "예약 blog scrape 실행을 시작하지 않았습니다 — 다른 blog 실행" in sender.sent[0][0]


def test_scrape_without_keys_alerts_once_and_skips_the_collection(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    sender = RecordingSender()
    monkeypatch.setattr(cli, "telegram_sender", lambda _: sender)
    monkeypatch.setattr(cli, "now_kst", lambda: SCRAPE_DAY)
    monkeypatch.setattr(cli, "run_collect", lambda *_args, **_kwargs: pytest.fail("돌면 안 됨"))

    result = runner.invoke(cli.app, ["scrape", "--trigger", "schedule"], env={"COLUMNS": "250"})

    assert result.exit_code == 1
    assert "NAVER_CLIENT_ID" in result.output
    assert len(sender.sent) == 1
    assert sender.sent[0][0].splitlines()[1].endswith("예약 blog scrape 실패 알림")


def test_with_collection_off_a_crashed_scrape_runs_no_collection_and_does_not_say_it_will(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _scrape_ready(monkeypatch)
    no_collect = settings.model_copy(update={"scrape": settings.scrape.model_copy(update={"collect": False})})
    monkeypatch.setattr(cli, "load_settings", lambda: no_collect)

    def broken(*_args: object, **_kwargs: object) -> ScrapeOutcome:
        raise RuntimeError("화면 파서 고장")

    monkeypatch.setattr(cli, "run_scrape", broken)
    monkeypatch.setattr(cli, "run_collect", lambda *_args, **_kwargs: pytest.fail("돌면 안 됨"))

    result = runner.invoke(cli.app, ["scrape", "--trigger", "schedule"], env={"COLUMNS": "250"})

    assert isinstance(result.exception, RuntimeError)
    assert "[스크래핑 예외] RuntimeError: 화면 파서 고장" in result.output
    assert "수집은 이어서 돕니다" not in result.output
