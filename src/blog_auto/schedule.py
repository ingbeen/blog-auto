import os
import plistlib
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from typing import Any, cast
from xml.parsers.expat import ExpatError

from blog_auto.agent.invoke import SYSTEM_PATH_DIRS
from blog_auto.clock import KST
from blog_auto.config import REPO_ROOT, Settings
from blog_auto.fileio import write_bytes_atomic


@dataclass(frozen=True)
class Job:
    label: str
    arguments: tuple[str, ...]
    log_stem: str
    install_command: str
    schedule_time: Callable[[Settings], clock_time]

    @property
    def plist_name(self) -> str:
        return f"{self.label}.plist"

    @property
    def stdout_log(self) -> str:
        return f"{self.log_stem}.out.log"

    @property
    def stderr_log(self) -> str:
        return f"{self.log_stem}.err.log"


RUN_JOB = Job(
    label="local.blog-auto.run",
    arguments=("post", "--trigger", "schedule"),
    log_stem="run",
    install_command="blog schedule install",
    schedule_time=lambda settings: settings.run.post_schedule_time,
)
COMMENT_JOB = Job(
    label="local.blog-auto.comment",
    arguments=("comment", "--trigger", "schedule"),
    log_stem="comment",
    install_command="blog schedule install --comment",
    schedule_time=lambda settings: settings.run.comment_schedule_time,
)
SCRAPE_JOB = Job(
    label="local.blog-auto.scrape",
    arguments=("scrape", "--trigger", "schedule"),
    log_stem="scrape",
    install_command="blog schedule install --scrape",
    schedule_time=lambda settings: settings.scrape.schedule_time,
)
LABEL = RUN_JOB.label
PLIST_FILE_NAME = RUN_JOB.plist_name
CAFFEINATE = "/usr/bin/caffeinate"
KEEP_AWAKE = (CAFFEINATE, "-i")
LAUNCHCTL = "/bin/launchctl"
PLUTIL = "/usr/bin/plutil"
COMMAND_TIMEOUT_SECONDS = 30
BOOTOUT_WAIT_SECONDS = 10
POLL_SECONDS = 0.5
_PRINT_FIELD = re.compile(r"^\t(state|runs|last exit code) = (.*)$", re.MULTILINE)

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


class ScheduleError(Exception):
    pass


def window_end(moment: datetime, start: clock_time, end: clock_time) -> datetime | None:
    if moment.tzinfo is None:
        raise ValueError("시각에 시간대가 없습니다 — KST 시각을 넘기세요")
    local = moment.astimezone(KST)
    opened = datetime.combine(local.date(), start, tzinfo=KST)
    if local < opened:
        opened -= timedelta(days=1)
    closes = datetime.combine(opened.date(), end, tzinfo=KST)
    if closes <= opened:
        closes += timedelta(days=1)
    return closes if local < closes else None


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


def schedule_paths(
    settings: Settings, *, agents_dir: Path, environ: Mapping[str, str], job: Job = RUN_JOB
) -> SchedulePaths:
    blog_bin = REPO_ROOT / ".venv" / "bin" / "blog"
    if not os.access(blog_bin, os.X_OK):
        raise ScheduleError(f"실행 파일이 없습니다: {blog_bin} → 저장소에서 uv sync 를 먼저 하세요")
    found = shutil.which(Path(settings.agent.claude_bin).expanduser(), path=environ.get("PATH", ""))
    if found is None:
        raise ScheduleError(
            f"'{settings.agent.claude_bin}' 를 PATH 에서 찾지 못했습니다 → claude 가 설치된 셸에서 다시 실행하세요"
        )
    return SchedulePaths(
        plist=agents_dir / job.plist_name,
        blog_bin=blog_bin,
        claude_dir=Path(found).parent,
        log_dir=settings.paths.log_dir,
    )


def build_plist(schedule_time: clock_time, paths: SchedulePaths, job: Job = RUN_JOB) -> bytes:
    content = {
        "Label": job.label,
        "ProgramArguments": [*KEEP_AWAKE, str(paths.blog_bin), *job.arguments],
        "StartCalendarInterval": {"Hour": schedule_time.hour, "Minute": schedule_time.minute},
        "WorkingDirectory": str(REPO_ROOT),
        "EnvironmentVariables": {
            "PATH": ":".join((str(paths.claude_dir), *SYSTEM_PATH_DIRS)),
            "LANG": "ko_KR.UTF-8",
            "TZ": "Asia/Seoul",
        },
        "StandardOutPath": str(paths.log_dir / job.stdout_log),
        "StandardErrorPath": str(paths.log_dir / job.stderr_log),
    }
    return plistlib.dumps(content)


def install(content: bytes, paths: SchedulePaths, *, runner: Runner, domain: str, job: Job = RUN_JOB) -> None:
    paths.log_dir.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(paths.plist, content)
    _check(runner([PLUTIL, "-lint", str(paths.plist)]), "plist 검사")
    service = f"{domain}/{job.label}"
    if _loaded(runner, service):
        _bootout(runner, service)
    _check(runner([LAUNCHCTL, "enable", service]), "켜기(enable)")
    _check(runner([LAUNCHCTL, "bootstrap", domain, str(paths.plist)]), "등록(bootstrap)")


def remove(plist: Path, *, runner: Runner, domain: str, job: Job = RUN_JOB) -> None:
    service = f"{domain}/{job.label}"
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


def status(plist: Path, settings: Settings, *, runner: Runner, domain: str, job: Job = RUN_JOB) -> ScheduleStatus:
    service = f"{domain}/{job.label}"
    printed = runner([LAUNCHCTL, "print", service])
    loaded = printed.returncode == 0
    fields = dict(_PRINT_FIELD.findall(printed.stdout)) if loaded else {}
    disabled_field = re.compile(r'"' + re.escape(job.label) + r'" => (\w+)')
    disabled_match = disabled_field.search(runner([LAUNCHCTL, "print-disabled", domain]).stdout)
    disabled = None if disabled_match is None else disabled_match.group(1)
    content = _read_plist(plist)
    plist_time = None if content is None else _plist_time(content)
    expected = job.schedule_time(settings)
    problems = []
    if content is None or plist_time is None:
        problems.append(f"plist 가 없거나 읽지 못했습니다: {plist} → {job.install_command}")
    elif plist_time != expected:
        problems.append(
            f"plist 의 시각 {plist_time:%H:%M} 이 설정 {expected:%H:%M} 과 다릅니다"
            f" → {job.install_command} 로 다시 등록하세요"
        )
    if content is not None and (command := _plist_command(content)) != job.arguments:
        shown = "읽지 못함" if command is None else " ".join(("blog", *command))
        problems.append(
            f"plist 의 명령({shown})이 지금 코드({' '.join(('blog', *job.arguments))})와 다릅니다"
            f" → {job.install_command} 로 다시 등록하세요"
        )
    if not loaded:
        problems.append(f"지금 로드돼 있지 않습니다 (launchctl print 종료 코드 {printed.returncode})")
    if disabled == "disabled":
        problems.append(f"꺼져(disabled) 있어 재부팅 뒤에도 돌지 않습니다 → {job.install_command}")
    return ScheduleStatus(plist, plist_time, loaded, fields, disabled, problems)


def _read_plist(plist: Path) -> dict[str, Any] | None:
    try:
        content = plistlib.loads(plist.read_bytes())
    except (OSError, plistlib.InvalidFileException, ExpatError, ValueError):
        return None
    return cast("dict[str, Any]", content) if isinstance(content, dict) else None


def _plist_time(content: dict[str, Any]) -> clock_time | None:
    try:
        interval = content["StartCalendarInterval"]
        return clock_time(int(interval["Hour"]), int(interval["Minute"]))
    except (KeyError, TypeError, ValueError):
        return None


def _plist_command(content: dict[str, Any]) -> tuple[str, ...] | None:
    arguments = content.get("ProgramArguments")
    if not isinstance(arguments, list):
        return None
    items = cast("list[object]", arguments)
    command_start = len(KEEP_AWAKE) + 1
    if len(items) < command_start or not all(isinstance(item, str) for item in items):
        return None
    return tuple(str(item) for item in items[command_start:])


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
