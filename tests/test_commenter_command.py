import sqlite3
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest

from blog_auto.agent.accounts import AccountError
from blog_auto.agent.calls import StepCaller
from blog_auto.clock import KST
from blog_auto.commenter import command
from blog_auto.commenter.command import comment_exit_code, run_comment
from blog_auto.commenter.flow import CommentReport, ReplyVisits
from blog_auto.config import Settings, load_settings
from blog_auto.db.connection import connect
from blog_auto.runlog import RunLog
from blog_auto.writer.command import CallerFactory

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 11, 26, 0, 50, tzinfo=KST)


def _settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    targets = tmp_path / "targets.txt"
    targets.write_text("https://blog.naver.com/a_blog/1\n", encoding="utf-8")
    replacements = {
        'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
        'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
        'targets_file = "data/comment_targets.txt"': f'targets_file = "{targets}"',
    }
    return load_settings(write_config(replacements), tmp_path / ".env")


def test_comment_ai_chooses_its_account_with_the_comment_five_hour_bar(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(write_config, tmp_path)
    bars: list[float | None] = []

    def recording(_settings: Settings, *, five_hour_max: float | None = None) -> CallerFactory:
        bars.append(five_hour_max)

        def build(_connection: sqlite3.Connection, _run_id: int, _run_log: RunLog) -> StepCaller:
            raise AccountError("계정을 만들지 않고 기준만 본다")

        return build

    monkeypatch.setattr(command, "claude_caller", recording)

    with pytest.raises(AccountError):
        run_comment(settings, confirm=None, run_limit=None, trigger_type="MANUAL", environ={}, now=lambda: NOW)

    assert bars == [settings.agent.comment_start_five_hour_max]
    assert settings.agent.comment_start_five_hour_max != settings.agent.post_start_five_hour_max


def test_account_error_while_preparing_the_ai_still_closes_the_run_record(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path)

    def no_account(_connection: sqlite3.Connection, _run_id: int, _run_log: RunLog) -> StepCaller:
        raise AccountError("계정 b 의 토큰 파일이 없습니다")

    with pytest.raises(AccountError):
        run_comment(
            settings,
            confirm=None,
            run_limit=None,
            trigger_type="MANUAL",
            environ={},
            caller_factory=no_account,
            now=lambda: NOW,
        )

    connection = connect(settings.paths.db_file)
    row = connection.execute("SELECT FINISHED_AT, EXIT_CODE FROM runs WHERE COMMAND = 'COMMENT'").fetchone()
    connection.close()
    assert row["FINISHED_AT"] is not None
    assert row["EXIT_CODE"] == 1


def test_reply_visits_that_could_not_read_the_admin_list_fail_the_command() -> None:
    unreadable = CommentReport(remaining=0, reply=ReplyVisits(days=7, error="관리 화면을 읽지 못했습니다"))
    read = CommentReport(remaining=0, reply=ReplyVisits(days=7, commenters=0))

    assert (comment_exit_code(unreadable), comment_exit_code(read)) == (1, 0)
