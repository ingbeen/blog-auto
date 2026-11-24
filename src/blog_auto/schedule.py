import os
import plistlib
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import time as clock_time
from pathlib import Path
from xml.parsers.expat import ExpatError

from blog_auto.agent.invoke import SYSTEM_PATH_DIRS
from blog_auto.config import REPO_ROOT, Settings
from blog_auto.fileio import write_bytes_atomic

LABEL = "local.blog-auto.run"
PLIST_FILE_NAME = f"{LABEL}.plist"
STDOUT_LOG_NAME = "run.out.log"
STDERR_LOG_NAME = "run.err.log"
CAFFEINATE = "/usr/bin/caffeinate"
LAUNCHCTL = "/bin/launchctl"
PLUTIL = "/usr/bin/plutil"
COMMAND_TIMEOUT_SECONDS = 30
BOOTOUT_WAIT_SECONDS = 10
POLL_SECONDS = 0.5
_PRINT_FIELD = re.compile(r"^\t(state|runs|last exit code) = (.*)$", re.MULTILINE)
_DISABLED_FIELD = re.compile(r'"' + re.escape(LABEL) + r'" => (\w+)')

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


class ScheduleError(Exception):
    pass


def run_command(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(args), capture_output=True, text=True, check=False, timeout=COMMAND_TIMEOUT_SECONDS)


def launch_agents_dir() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def gui_domain() -> str:
    return f"gui/{os.getuid()}"


@dataclass(frozen=True)
class SchedulePaths:
    plist: Path
    blog_bin: Path
    claude_dir: Path
    log_dir: Path


def schedule_paths(settings: Settings, *, agents_dir: Path, environ: Mapping[str, str]) -> SchedulePaths:
    blog_bin = REPO_ROOT / ".venv" / "bin" / "blog"
    if not os.access(blog_bin, os.X_OK):
        raise ScheduleError(f"실행 파일이 없습니다: {blog_bin} → 저장소에서 uv sync 를 먼저 하세요")
    found = shutil.which(Path(settings.agent.claude_bin).expanduser(), path=environ.get("PATH", ""))
    if found is None:
        raise ScheduleError(
            f"'{settings.agent.claude_bin}' 를 PATH 에서 찾지 못했습니다 → claude 가 설치된 셸에서 다시 실행하세요"
        )
    return SchedulePaths(
        plist=agents_dir / PLIST_FILE_NAME,
        blog_bin=blog_bin,
        claude_dir=Path(found).parent,
        log_dir=settings.paths.log_dir,
    )


def build_plist(schedule_time: clock_time, paths: SchedulePaths) -> bytes:
    content = {
        "Label": LABEL,
        "ProgramArguments": [CAFFEINATE, "-i", str(paths.blog_bin), "run", "--trigger", "schedule"],
        "StartCalendarInterval": {"Hour": schedule_time.hour, "Minute": schedule_time.minute},
        "WorkingDirectory": str(REPO_ROOT),
        "EnvironmentVariables": {
            "PATH": ":".join((str(paths.claude_dir), *SYSTEM_PATH_DIRS)),
            "LANG": "ko_KR.UTF-8",
            "TZ": "Asia/Seoul",
        },
        "StandardOutPath": str(paths.log_dir / STDOUT_LOG_NAME),
        "StandardErrorPath": str(paths.log_dir / STDERR_LOG_NAME),
    }
    return plistlib.dumps(content)


def install(content: bytes, paths: SchedulePaths, *, runner: Runner, domain: str) -> None:
    paths.log_dir.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(paths.plist, content)
    _check(runner([PLUTIL, "-lint", str(paths.plist)]), "plist 검사")
    service = f"{domain}/{LABEL}"
    if _loaded(runner, service):
        _bootout(runner, service)
    _check(runner([LAUNCHCTL, "enable", service]), "켜기(enable)")
    _check(runner([LAUNCHCTL, "bootstrap", domain, str(paths.plist)]), "등록(bootstrap)")


def remove(plist: Path, *, runner: Runner, domain: str) -> None:
    service = f"{domain}/{LABEL}"
    if _loaded(runner, service):
        _bootout(runner, service)
    _check(runner([LAUNCHCTL, "disable", service]), "끄기(disable)")
    plist.unlink(missing_ok=True)


@dataclass(frozen=True)
class ScheduleStatus:
    plist: Path
    plist_time: clock_time | None
    loaded: bool
    fields: dict[str, str]
    disabled: str | None
    problems: list[str] = field(default_factory=list)


def status(plist: Path, settings: Settings, *, runner: Runner, domain: str) -> ScheduleStatus:
    service = f"{domain}/{LABEL}"
    printed = runner([LAUNCHCTL, "print", service])
    loaded = printed.returncode == 0
    fields = dict(_PRINT_FIELD.findall(printed.stdout)) if loaded else {}
    disabled_match = _DISABLED_FIELD.search(runner([LAUNCHCTL, "print-disabled", domain]).stdout)
    disabled = None if disabled_match is None else disabled_match.group(1)
    plist_time = _plist_time(plist)
    problems = []
    if plist_time is None:
        problems.append(f"plist 가 없거나 읽지 못했습니다: {plist} → blog schedule install")
    elif plist_time != settings.run.schedule_time:
        problems.append(
            f"plist 의 시각 {plist_time:%H:%M} 이 설정 {settings.run.schedule_time:%H:%M} 과 다릅니다"
            " → blog schedule install 로 다시 등록하세요"
        )
    if not loaded:
        problems.append(f"지금 로드돼 있지 않습니다 (launchctl print 종료 코드 {printed.returncode})")
    if disabled == "disabled":
        problems.append("꺼져(disabled) 있어 재부팅 뒤에도 돌지 않습니다 → blog schedule install")
    return ScheduleStatus(plist, plist_time, loaded, fields, disabled, problems)


def _plist_time(plist: Path) -> clock_time | None:
    try:
        content = plistlib.loads(plist.read_bytes())
        interval = content["StartCalendarInterval"]
        return clock_time(int(interval["Hour"]), int(interval["Minute"]))
    except (OSError, plistlib.InvalidFileException, ExpatError, KeyError, TypeError, ValueError):
        return None


def _loaded(runner: Runner, service: str) -> bool:
    return runner([LAUNCHCTL, "print", service]).returncode == 0


def _bootout(runner: Runner, service: str) -> None:
    _check(runner([LAUNCHCTL, "bootout", service]), "내리기(bootout)")
    deadline = time.monotonic() + BOOTOUT_WAIT_SECONDS
    while _loaded(runner, service):
        if time.monotonic() >= deadline:
            raise ScheduleError(
                f"{BOOTOUT_WAIT_SECONDS}초가 지나도 {service} 가 내려가지 않았습니다 → 잠시 뒤 다시 하세요"
            )
        time.sleep(POLL_SECONDS)


def _check(completed: subprocess.CompletedProcess[str], step: str) -> None:
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise ScheduleError(f"{step} 실패 (종료 코드 {completed.returncode}): {detail}")
