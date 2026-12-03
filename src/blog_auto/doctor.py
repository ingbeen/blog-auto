import os
import shutil
import stat
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from blog_auto.agent.billing_guard import BillingGuardError, ensure_no_api_key
from blog_auto.agent.isolation import ProbeReport
from blog_auto.config import ConfigError, Settings
from blog_auto.fileio import PRIVATE_FILE_MODE
from blog_auto.images.cloudflare_keys import (
    ACCOUNT_EMAIL,
    SETUP_HINT,
    CloudflareKeyError,
    key_files,
    keys_dir,
    read_key,
)

PRIVATE_DIR_MODE = 0o700
VERSION_TIMEOUT_SECONDS = 10


class Status(StrEnum):
    OK = "정상"
    FAIL = "실패"
    SKIPPED = "건너뜀"


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: Status
    detail: str


Outcome = tuple[Status, str]


def run_checks(
    *,
    environ: Mapping[str, str],
    load_settings: Callable[[], Settings],
    env_file: Path,
    read_version: Callable[[Path], str],
    probe_isolation: Callable[[Settings], ProbeReport],
) -> list[CheckResult]:
    results = [
        CheckResult("ANTHROPIC_API_KEY", *_check_api_key(environ)),
        CheckResult(".env 권한", *_check_env_file(env_file)),
    ]
    settings_checks: list[tuple[str, Callable[[Settings], Outcome]]] = [
        ("Claude 전용 홈", lambda s: _check_private_dir(s.agent.config_dir)),
        ("크롬 프로필", lambda s: _check_private_dir(s.browser.profile_dir)),
        ("키 폴더", lambda s: _check_private_dir(s.agent.token_file.parent)),
        ("키 파일", lambda s: check_key_file(s.agent.token_file)),
        ("Cloudflare 키", lambda s: check_cloudflare_keys(s.agent.token_file)),
        ("크롬", lambda s: _check_chrome(s.browser.chrome_path)),
        ("claude", lambda s: _check_claude(s.agent.claude_bin, environ, read_version)),
        ("Claude 인증·격리", lambda s: _check_isolation(s, probe_isolation)),
    ]
    try:
        settings = load_settings()
    except ConfigError as exc:
        results.append(CheckResult("설정", Status.FAIL, str(exc)))
        return results + [
            CheckResult(name, Status.SKIPPED, "설정을 읽지 못해 확인하지 않음") for name, _ in settings_checks
        ]
    results.append(CheckResult("설정", Status.OK, "config/config.toml · config/local.toml · .env 를 읽음"))
    return results + [CheckResult(name, *check(settings)) for name, check in settings_checks]


def read_claude_version(executable: Path, environ: Mapping[str, str]) -> str:
    minimal_env = {name: environ[name] for name in ("PATH", "HOME") if name in environ}
    completed = subprocess.run(
        [str(executable), "--version"],
        capture_output=True,
        text=True,
        timeout=VERSION_TIMEOUT_SECONDS,
        env=minimal_env,
        check=True,
    )
    return completed.stdout.strip()


def _check_isolation(settings: Settings, probe_isolation: Callable[[Settings], ProbeReport]) -> Outcome:
    try:
        report = probe_isolation(settings)
    except BillingGuardError as exc:
        return Status.FAIL, str(exc)
    if report.problems:
        return Status.FAIL, "\n".join(report.problems)
    cost = "알 수 없음" if report.total_cost_usd is None else f"{report.total_cost_usd:.6f} USD"
    return Status.OK, f"짧은 호출 성공 · 도구 · MCP · 플러그인 · 메모리 · 작업 폴더 격리 정상 (비용 {cost})"


def _check_api_key(environ: Mapping[str, str]) -> Outcome:
    try:
        ensure_no_api_key(environ)
    except BillingGuardError as exc:
        return Status.FAIL, str(exc)
    return Status.OK, "환경에 없음"


def _check_env_file(env_file: Path) -> Outcome:
    if not env_file.exists():
        return Status.OK, (
            "파일 없음 — API 키가 필요한 명령(수집 · 알림 등)을 쓰기 전에 만든다 (docs/SETUP.md 「설정 파일과 .env」)"
        )
    return _check_mode(env_file, PRIVATE_FILE_MODE)


def _check_private_dir(path: Path) -> Outcome:
    if not path.is_dir():
        return Status.FAIL, f"폴더가 없습니다: {path} → docs/SETUP.md §2 대로 만드세요"
    return _check_mode(path, PRIVATE_DIR_MODE)


def check_key_file(path: Path) -> Outcome:
    if not path.is_file():
        return Status.FAIL, f"키 파일이 없습니다: {path} → docs/SETUP.md §3 대로 발급해 저장하세요"
    if path.stat().st_size == 0:
        return Status.FAIL, f"키 파일이 비어 있습니다: {path} → docs/SETUP.md §3 대로 다시 저장하세요"
    return _check_mode(path, PRIVATE_FILE_MODE)


def check_cloudflare_keys(token_file: Path) -> Outcome:
    folder = keys_dir(token_file)
    if not folder.is_dir():
        return Status.FAIL, f"Cloudflare 키 폴더가 없습니다: {folder} → scripts/save-cloudflare-key.sh ({SETUP_HINT})"
    status, detail = _check_mode(folder, PRIVATE_DIR_MODE)
    if status is Status.FAIL:
        return status, detail
    files = key_files(token_file)
    if not files:
        return Status.FAIL, f"저장된 Cloudflare 계정이 없습니다 → scripts/save-cloudflare-key.sh ({SETUP_HINT})"
    problems: list[str] = []
    for path in files:
        if not ACCOUNT_EMAIL.fullmatch(path.name):
            problems.append(f"{path.name}: 이름이 가입 이메일(영문 소문자)이 아닙니다")
            continue
        try:
            read_key(path)
        except CloudflareKeyError as exc:
            problems.append(f"{path.name}: {exc}")
    if problems:
        return Status.FAIL, "\n".join(problems)
    return Status.OK, f"계정 {len(files)}개 — 이름 · 권한 · 형식 정상 ({folder})"


def _check_mode(path: Path, expected: int) -> Outcome:
    actual = stat.S_IMODE(path.stat().st_mode)
    if actual != expected:
        return Status.FAIL, f"권한이 {actual:o} 입니다: {path} → chmod {expected:o} {path}"
    return Status.OK, f"{path} (권한 {expected:o})"


def _check_chrome(path: Path) -> Outcome:
    if not (path.is_file() and os.access(path, os.X_OK)):
        return Status.FAIL, f"실행 파일이 없습니다: {path} → config.toml 의 [browser] chrome_path 를 확인하세요"
    return Status.OK, str(path)


def _check_claude(command: str, environ: Mapping[str, str], read_version: Callable[[Path], str]) -> Outcome:
    found = shutil.which(Path(command).expanduser(), path=environ.get("PATH", ""))
    if found is None:
        return (
            Status.FAIL,
            f"'{command}' 를 PATH 에서 찾지 못했습니다 → config.toml 의 [agent] claude_bin 을 확인하세요",
        )
    executable = Path(found)
    try:
        version = read_version(executable)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as exc:
        return Status.FAIL, f"{executable} --version 실행 실패: {exc}"
    return Status.OK, f"{executable} · {version}"
