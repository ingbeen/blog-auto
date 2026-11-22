"""Claude 계정 전환 — 계정마다 토큰을 `<키 폴더>/claude/<이름>` 에 두고 키 파일을 그 토큰의 링크로 바꾼다 (D130).

기대값은 D130 에서 온다: 키 파일 자리는 그대로(설정 안 바뀜), 바꾼 뒤 키 파일을 읽으면 그 계정의 토큰, 이름은 ASCII 만,
권한 600 이 아니거나 비었거나 없는 토큰으로는 바꾸지 않는다. 키 파일이 아직 일반 파일이면 덮지 않고 옮기라고 알린다.
"""

from pathlib import Path

import pytest

from blog_auto.agent.accounts import AccountError, active_account, list_accounts, use_account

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
    """바꾸면 키 파일 자리는 그대로이고, 키 파일을 읽으면 그 계정의 토큰이다 — 다시 바꿔도 된다.

    Given: 계정 a · b 의 토큰
    When: a 로 바꾼 뒤 b 로 바꾸면
    Then: 그때마다 지금 계정 · 키 파일 내용이 그 계정의 것, 링크는 상대 경로(홈 폴더를 옮겨도 깨지지 않게)
    """
    token_file = _keys(tmp_path, "a", "b")

    use_account(token_file, "a")
    first = (active_account(token_file), token_file.read_text(encoding="utf-8"))
    use_account(token_file, "b")

    assert first == ("a", "sk-ant-oat01-a")
    assert active_account(token_file) == "b"
    assert token_file.read_text(encoding="utf-8") == "sk-ant-oat01-b"
    assert not token_file.readlink().is_absolute()


def test_list_marks_the_active_account(tmp_path: Path) -> None:
    """저장된 계정을 이름순으로 보이고 지금 계정을 표시한다 — 계정 이름 꼴이 아닌 파일은 뺀다.

    Given: 계정 b · a 와 임시 파일 「.b.tmp」, 지금 계정 b
    When: 목록을 보면
    Then: a · b 순, b 만 지금 계정
    """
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
    """없는 계정 · 틀린 이름 · 권한 600 이 아닌 토큰 · 빈 토큰으로는 바꾸지 않는다 — 키 파일은 앞 계정 그대로.

    Given: 지금 계정 b, 계정 a (경우에 따라 권한 644 · 빈 파일)
    When: 그 이름으로 바꾸면
    Then: AccountError(무엇을 할지 알림), 지금 계정은 b
    """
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


def test_plain_key_file_is_not_overwritten(tmp_path: Path) -> None:
    """경계: 키 파일이 아직 일반 파일(계정 전환 전)이면 덮지 않는다 — 그 토큰을 잃지 않게 옮기는 명령을 알린다.

    Given: 일반 파일인 키 파일, 계정 a
    When: a 로 바꾸면
    Then: AccountError 에 「mv」, 키 파일 내용 그대로
    """
    token_file = _keys(tmp_path, "a")
    token_file.write_text("sk-ant-oat01-old", encoding="utf-8")

    with pytest.raises(AccountError, match="mv "):
        use_account(token_file, "a")

    assert token_file.read_text(encoding="utf-8") == "sk-ant-oat01-old"
    assert active_account(token_file) is None
