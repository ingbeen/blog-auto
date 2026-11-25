import sqlite3
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest

from blog_auto.agent.accounts import AccountError
from blog_auto.agent.calls import StepCaller
from blog_auto.clock import KST
from blog_auto.commenter.command import run_comment
from blog_auto.config import Settings, load_settings
from blog_auto.db.connection import connect
from blog_auto.runlog import RunLog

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


def test_account_error_while_preparing_the_ai_still_closes_the_run_record(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path)

    def no_account(_connection: sqlite3.Connection, _run_id: int, _run_log: RunLog) -> StepCaller:
        raise AccountError("계정 b 의 토큰 파일이 없습니다")

    with pytest.raises(AccountError):
        run_comment(
            settings,
            dry_run=True,
            confirm=None,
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
