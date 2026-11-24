"""Claude 계정 — 계정마다 장기 토큰을 `<키 폴더>/claude/<이름>` 에 두고, 키 파일(`[agent] token_file`)을 지금 쓸
계정의 토큰을 가리키는 링크로 둔다 (D130). 계정을 바꿔도 설정은 바뀌지 않는다.

토큰 내용은 읽지 않는다 — 있는지 · 비었는지 · 권한만 본다.
"""

import os
import re
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ACCOUNTS_DIR_NAME = "claude"
# 파일 이름이 되므로 ASCII 만 (D15)
ACCOUNT_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
TOKEN_FILE_MODE = 0o600


class AccountError(Exception):
    """계정을 바꾸지 못함 — 메시지를 사용자에게 그대로 보여 준다."""


@dataclass(frozen=True)
class Account:
    name: str
    path: Path
    active: bool


def accounts_dir(token_file: Path) -> Path:
    return token_file.parent / ACCOUNTS_DIR_NAME


def active_account(token_file: Path) -> str | None:
    """키 파일이 계정 폴더의 토큰을 가리키는 링크면 그 계정 이름 — 아니면 None."""
    if not token_file.is_symlink():
        return None
    target = Path(os.path.normpath(token_file.parent / os.readlink(token_file)))
    return target.name if target.parent == accounts_dir(token_file) else None


def list_accounts(token_file: Path) -> list[Account]:
    folder = accounts_dir(token_file)
    if not folder.is_dir():
        return []
    active = active_account(token_file)
    return [
        Account(path.name, path, path.name == active)
        for path in sorted(folder.iterdir())
        if path.is_file() and ACCOUNT_NAME.fullmatch(path.name)
    ]


def account_token(token_file: Path, name: str) -> Path:
    """저장된 계정의 토큰 파일 — 이름 · 있음 · 비어 있지 않음 · 권한 600 을 확인한다."""
    if not ACCOUNT_NAME.fullmatch(name):
        raise AccountError(f"계정 이름은 영문 소문자 · 숫자 · - 로 32자까지입니다 (받은 값: {name})")
    path = accounts_dir(token_file) / name
    if not path.is_file():
        saved = ", ".join(account.name for account in list_accounts(token_file)) or "없음"
        raise AccountError(
            f"저장된 계정이 아닙니다: {name} (저장된 계정: {saved}) → scripts/save-claude-token.sh {name} 로 먼저 "
            "토큰을 저장하세요 (docs/SETUP.md §3)"
        )
    info = path.stat()
    if info.st_size == 0:
        raise AccountError(
            f"토큰 파일이 비어 있습니다: {path} → scripts/save-claude-token.sh {name} 로 다시 저장하세요"
        )
    mode = stat.S_IMODE(info.st_mode)
    if mode != TOKEN_FILE_MODE:
        raise AccountError(f"토큰 파일 권한이 {mode:o} 입니다: {path} → chmod 600 {path}")
    return path


def account_tokens(token_file: Path, names: Sequence[str]) -> list[tuple[str, Path]]:
    """설정의 계정 우선순위마다 토큰 파일 — 하나라도 쓸 수 없으면 AccountError (D140)."""
    return [(name, account_token(token_file, name)) for name in names]


def use_account(token_file: Path, name: str) -> Path:
    """키 파일을 그 계정 토큰을 가리키는 링크로 바꾸고 토큰 파일을 돌려준다. 임시 링크를 만든 뒤 한 번에 바꾼다 —
    도중에 끊겨도 반쯤 바뀐 키 파일이 남지 않게."""
    target = account_token(token_file, name)
    if token_file.exists() and not token_file.is_symlink():
        folder = accounts_dir(token_file)
        raise AccountError(
            f"키 파일이 계정 링크가 아니라 파일입니다: {token_file} → 지금 계정에 이름을 붙여 옮긴 뒤 다시 하세요: "
            f"mkdir -m 700 -p {folder} && mv {token_file} {folder}/<이름>"
        )
    temp = token_file.with_name(f".{token_file.name}.{os.getpid()}")
    temp.unlink(missing_ok=True)
    os.symlink(Path(ACCOUNTS_DIR_NAME) / name, temp)
    os.replace(temp, token_file)
    return target
