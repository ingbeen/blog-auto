from pathlib import Path

import pytest

from blog_auto.agent.accounts import (
    AccountError,
    account_overview,
    account_token,
    active_account,
    list_accounts,
    use_account,
)

TOKEN_FILE_NAME = "claude-oauth-token"


def _keys(tmp_path: Path, *accounts: str) -> Path:
    keys = tmp_path / "keys"
    (keys / "claude").mkdir(parents=True)
    for name in accounts:
        token = keys / "claude" / name
        token.write_text(f"sk-ant-oat01-{name}", encoding="utf-8")
        token.chmod(0o600)
    return keys / TOKEN_FILE_NAME


def test_use_points_the_key_file_at_that_account(tmp_path: Path) -> None:
    token_file = _keys(tmp_path, "a", "b")

    use_account(token_file, "a")
    first = (active_account(token_file), token_file.read_text(encoding="utf-8"))
    use_account(token_file, "b")

    assert first == ("a", "sk-ant-oat01-a")
    assert active_account(token_file) == "b"
    assert token_file.read_text(encoding="utf-8") == "sk-ant-oat01-b"
    assert not token_file.readlink().is_absolute()


def test_list_marks_the_active_account(tmp_path: Path) -> None:
    token_file = _keys(tmp_path, "b", "a")
    (token_file.parent / "claude" / ".b.tmp").write_text("x", encoding="utf-8")
    use_account(token_file, "b")

    accounts = list_accounts(token_file)

    assert [(account.name, account.active) for account in accounts] == [("a", False), ("b", True)]


@pytest.mark.parametrize(
    ("name", "setup", "word"),
    [
        ("c", None, "저장된 계정이 아닙니다"),
        ("Main", None, "영문 소문자"),
        ("../a", None, "영문 소문자"),
        ("a", "mode", "권한이 644"),
        ("a", "empty", "비어 있습니다"),
    ],
    ids=["unknown", "uppercase", "path", "mode_644", "empty"],
)
def test_bad_account_is_refused_and_key_file_stays(tmp_path: Path, name: str, setup: str | None, word: str) -> None:
    token_file = _keys(tmp_path, "a", "b")
    use_account(token_file, "b")
    token = token_file.parent / "claude" / "a"
    if setup == "mode":
        token.chmod(0o644)
    elif setup == "empty":
        token.write_text("", encoding="utf-8")

    with pytest.raises(AccountError, match=word):
        use_account(token_file, name)

    assert active_account(token_file) == "b"


def test_unknown_account_message_says_to_save_it_or_drop_it_from_the_priority_list(tmp_path: Path) -> None:
    token_file = _keys(tmp_path, "a")

    with pytest.raises(AccountError) as caught:
        account_token(token_file, "gone")

    assert "scripts/save-claude-token.sh gone" in str(caught.value)
    assert "[agent] accounts 에서 빼세요" in str(caught.value)


def test_overview_keeps_the_priority_order_and_shows_stored_accounts_outside_it_as_resting(tmp_path: Path) -> None:
    token_file = _keys(tmp_path, "a", "b", "c")
    use_account(token_file, "b")

    overview = account_overview(token_file, ["c", "a"])

    assert [(account.name, account.problem) for account in overview.order] == [("c", None), ("a", None)]
    assert overview.resting == ("b",)
    assert overview.active == "b"


@pytest.mark.parametrize("setup", ["missing", "mode", "empty"])
def test_overview_problem_is_the_refusal_the_run_start_check_gives(tmp_path: Path, setup: str) -> None:
    token_file = _keys(tmp_path, "a", "b")
    token = token_file.parent / "claude" / "b"
    if setup == "missing":
        token.unlink()
    elif setup == "mode":
        token.chmod(0o644)
    else:
        token.write_text("", encoding="utf-8")
    with pytest.raises(AccountError) as refused:
        account_token(token_file, "b")

    overview = account_overview(token_file, ["a", "b"])

    assert [(account.name, account.problem) for account in overview.order] == [("a", None), ("b", str(refused.value))]


def test_plain_key_file_is_not_overwritten(tmp_path: Path) -> None:
    token_file = _keys(tmp_path, "a")
    token_file.write_text("sk-ant-oat01-old", encoding="utf-8")

    with pytest.raises(AccountError, match="mv "):
        use_account(token_file, "a")

    assert token_file.read_text(encoding="utf-8") == "sk-ant-oat01-old"
    assert active_account(token_file) is None
