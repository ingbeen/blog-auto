import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from blog_auto.config import ACCOUNT_NAME
from blog_auto.fileio import PRIVATE_FILE_MODE

ACCOUNTS_DIR_NAME = "claude"


class AccountError(Exception):
    pass


@dataclass(frozen=True)
class Account:
    name: str
    path: Path
    active: bool


def accounts_dir(token_file: Path) -> Path:
    return token_file.parent / ACCOUNTS_DIR_NAME


def active_account(token_file: Path) -> str | None:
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
    if not ACCOUNT_NAME.fullmatch(name):
        raise AccountError(f"계정 이름은 영문 소문자 · 숫자 · - 로 32자까지입니다 (받은 값: {name})")
    path = accounts_dir(token_file) / name
    if not path.is_file():
        saved = ", ".join(account.name for account in list_accounts(token_file)) or "없음"
        raise AccountError(
            f"저장된 계정이 아닙니다: {name} (저장된 계정: {saved}) → 새 계정이면 "
            f"scripts/save-claude-token.sh {name} 로 토큰을 저장하고, 지운 계정이면 config/config.toml 의 "
            "[agent] accounts 에서 빼세요 (docs/SETUP.md §3)"
        )
    info = path.stat()
    if info.st_size == 0:
        raise AccountError(
            f"토큰 파일이 비어 있습니다: {path} → scripts/save-claude-token.sh {name} 로 다시 저장하세요"
        )
    mode = stat.S_IMODE(info.st_mode)
    if mode != PRIVATE_FILE_MODE:
        raise AccountError(f"토큰 파일 권한이 {mode:o} 입니다: {path} → chmod 600 {path}")
    return path


def account_tokens(token_file: Path, names: Sequence[str]) -> list[tuple[str, Path]]:
    return [(name, account_token(token_file, name)) for name in names]


@dataclass(frozen=True)
class OrderedAccount:
    name: str
    problem: str | None


@dataclass(frozen=True)
class AccountOverview:
    order: tuple[OrderedAccount, ...]
    resting: tuple[str, ...]
    active: str | None


def account_overview(token_file: Path, order: Sequence[str]) -> AccountOverview:
    return AccountOverview(
        order=tuple(OrderedAccount(name, _token_problem(token_file, name)) for name in order),
        resting=tuple(account.name for account in list_accounts(token_file) if account.name not in order),
        active=active_account(token_file),
    )


def _token_problem(token_file: Path, name: str) -> str | None:
    try:
        account_token(token_file, name)
    except AccountError as exc:
        return str(exc)
    return None


def use_account(token_file: Path, name: str) -> Path:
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
