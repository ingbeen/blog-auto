import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from blog_auto.fileio import PRIVATE_FILE_MODE

KEYS_DIR_NAME = "cloudflare"
ACCOUNT_EMAIL = re.compile(r"[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}")
ACCOUNT_ID = re.compile(r"[0-9a-f]{32}")
API_TOKEN = re.compile(r"[A-Za-z0-9_-]{40,}")
FIELD_ACCOUNT_ID = "CF_ACCOUNT_ID"
FIELD_API_TOKEN = "CF_API_TOKEN"
API_BASE = "https://api.cloudflare.com/client/v4"
VERIFY_TIMEOUT_SECONDS = 20
SETUP_HINT = "docs/SETUP.md §12"


class CloudflareKeyError(Exception):
    pass


@dataclass(frozen=True)
class CloudflareKey:
    account_id: str
    api_token: SecretStr


def keys_dir(token_file: Path) -> Path:
    return token_file.parent / KEYS_DIR_NAME


def key_files(token_file: Path) -> list[Path]:
    folder = keys_dir(token_file)
    if not folder.is_dir():
        return []
    return [path for path in sorted(folder.iterdir()) if path.is_file() and not path.name.startswith(".")]


def key_path(token_file: Path, name: str) -> Path:
    if not ACCOUNT_EMAIL.fullmatch(name):
        raise CloudflareKeyError(
            f"계정 이름은 그 Cloudflare 계정에 가입한 이메일을 영문 소문자로 씁니다 (받은 값: {name}) ({SETUP_HINT})"
        )
    return keys_dir(token_file) / name


def read_key(path: Path) -> CloudflareKey:
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CloudflareKeyError(f"키 파일을 읽지 못했습니다: {path} ({type(exc).__name__}) ({SETUP_HINT})") from exc
    if mode != PRIVATE_FILE_MODE:
        raise CloudflareKeyError(f"키 파일 권한이 {mode:o} 입니다: {path} → chmod 600 {path}")
    fields: dict[str, str] = {}
    for line in text.splitlines():
        field, separator, value = line.partition("=")
        if separator:
            fields[field.strip()] = value.strip()
    account_id = fields.get(FIELD_ACCOUNT_ID, "")
    api_token = fields.get(FIELD_API_TOKEN, "")
    problems: list[str] = []
    if not ACCOUNT_ID.fullmatch(account_id):
        problems.append("계정 ID 는 32자 16진수(0-9 · a-f)여야 합니다")
    if not API_TOKEN.fullmatch(api_token):
        problems.append("API 토큰은 영문 · 숫자 · _ · - 로 40자 이상이어야 합니다")
    if problems:
        raise CloudflareKeyError(f"{' · '.join(problems)} → 대시보드에서 다시 복사하세요 ({SETUP_HINT})")
    return CloudflareKey(account_id=account_id, api_token=SecretStr(api_token))


def verify_key(key: CloudflareKey, transport: httpx.BaseTransport | None = None) -> str | None:
    url = f"{API_BASE}/accounts/{key.account_id}/ai/models/search"
    headers = {"Authorization": f"Bearer {key.api_token.get_secret_value()}"}
    try:
        with httpx.Client(timeout=VERIFY_TIMEOUT_SECONDS, transport=transport) as client:
            response = client.get(url, headers=headers, params={"per_page": 1})
    except httpx.RequestError as exc:
        return f"Cloudflare 의 답을 받지 못했습니다 ({type(exc).__name__}) → 네트워크를 확인하고 다시 하세요"
    body = _json(response)
    if response.status_code == httpx.codes.OK and body.get("success") is True:
        return None
    errors = body.get("errors")
    codes = (
        [str(code) for error in errors if isinstance(error, dict) and (code := error.get("code")) is not None]
        if isinstance(errors, list)
        else []
    )
    detail = f"HTTP {response.status_code}" + (f", 오류 코드 {' · '.join(codes)}" if codes else "")
    return (
        f"Cloudflare 가 이 키를 받지 않았습니다({detail}) → 계정 ID 와, 권한이 Workers AI Read · Edit 인 토큰인지"
        f" 다시 확인하세요 ({SETUP_HINT})"
    )


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
