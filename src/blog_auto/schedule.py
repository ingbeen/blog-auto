"""launchd 예약 실행 — plist 생성 · 등록 · 상태 · 해제 (DESIGN §7.9).

해제는 bootout 과 disable 둘 다 — 하나만 하면 재부팅 뒤 되살아나거나 반쯤 꺼진 상태가 된다.
상태도 print(지금 로드됨)와 print-disabled(재부팅 뒤)를 따로 본다.
토큰은 plist 에 넣지 않는다 — 실행할 때 키 파일에서 읽는다.
"""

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

from blog_auto.config import REPO_ROOT, Settings
from blog_auto.fileio import write_bytes_atomic

LABEL = "local.blog-auto.run"
PLIST_FILE_NAME = f"{LABEL}.plist"
STDOUT_LOG_NAME = "run.out.log"
STDERR_LOG_NAME = "run.err.log"
CAFFEINATE = "/usr/bin/caffeinate"
LAUNCHCTL = "/bin/launchctl"
PLUTIL = "/usr/bin/plutil"
# claude 가 부르는 시스템 명령(git 등) — claude 설치 폴더는 등록할 때 찾아 앞에 붙인다 (docs/POC.md P4)
SYSTEM_PATH_DIRS = ("/usr/bin", "/bin")
# launchctl print 의 「서비스 없음」 ([실측] 2026-11-17 P4)
NOT_LOADED_EXIT = 113
COMMAND_TIMEOUT_SECONDS = 30
BOOTOUT_WAIT_SECONDS = 10
POLL_SECONDS = 0.5
# launchctl print 의 첫 단계 칸(탭 하나) — 안쪽 칸(탭 둘)의 같은 이름은 다른 것
_PRINT_FIELD = re.compile(r"^\t(state|runs|last exit code) = (.*)$", re.MULTILINE)
_DISABLED_FIELD = re.compile(r'"' + re.escape(LABEL) + r'" => (\w+)')

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


class ScheduleError(Exception):
    """등록 · 해제를 못 함 — 메시지를 사용자에게 그대로 보여 준다."""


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
    """plist 에 넣을 경로 — 지금 셸에서 찾은 claude 설치 폴더를 쓴다 (launchd 의 PATH 는 시스템 경로뿐)."""
    blog_bin = REPO_ROOT / ".venv" / "bin" / "blog"
    if not os.access(blog_bin, os.X_OK):
        raise ScheduleError(f"실행 파일이 없습니다: {blog_bin} → 저장소에서 uv sync 를 먼저 하세요")
    found = shutil.which(Path(settings.agent.claude_bin).expanduser(), path=environ.get("PATH", ""))
    if found is None:
        raise ScheduleError(
            f"'{settings.agent.claude_bin}' 를 PATH 에서 찾지 못했습니다 → claude 가 설치된 셸에서 다시 실행하세요"
        )
    # 링크를 따라가지 않는다 — claude 는 버전 폴더를 가리키는 링크라 업데이트 뒤에도 같은 자리에 있다
    return SchedulePaths(
        plist=agents_dir / PLIST_FILE_NAME,
        blog_bin=blog_bin,
        claude_dir=Path(found).parent,
        log_dir=settings.paths.log_dir,
    )


def build_plist(schedule_time: clock_time, paths: SchedulePaths) -> bytes:
    """매일 그 시각에 `caffeinate -i blog run --trigger schedule` — 실행 중에만 잠들지 않게 (D82)."""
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
    """plist 를 쓰고 검사한 뒤 (이미 로드돼 있으면 내리고) 켜서 등록한다. 등록만으로는 실행하지 않는다."""
    # launchd 는 로그 폴더를 만들지 않는다 — 없으면 작업이 시작되지 않는다
    paths.log_dir.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(paths.plist, content)
    _check(runner([PLUTIL, "-lint", str(paths.plist)]), "plist 검사")
    service = f"{domain}/{LABEL}"
    if _loaded(runner, service):
        _bootout(runner, service)
    _check(runner([LAUNCHCTL, "enable", service]), "켜기(enable)")
    _check(runner([LAUNCHCTL, "bootstrap", domain, str(paths.plist)]), "등록(bootstrap)")


def remove(plist: Path, *, runner: Runner, domain: str) -> None:
    """내리고(bootout) 끄고(disable) plist 를 지운다 — 다시 설치하면 install 이 enable 부터 한다."""
    service = f"{domain}/{LABEL}"
    if _loaded(runner, service):
        _bootout(runner, service)
    _check(runner([LAUNCHCTL, "disable", service]), "끄기(disable)")
    plist.unlink(missing_ok=True)


@dataclass(frozen=True)
class ScheduleStatus:
    plist: Path
    plist_time: clock_time | None  # plist 가 없거나 읽지 못하면 None
    loaded: bool
    fields: dict[str, str]  # launchctl print 의 state · runs · last exit code
    disabled: str | None  # print-disabled 의 enabled · disabled, 기록이 없으면 None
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
    # 내리는 중에 다시 등록하면 「Bootstrap failed: 5」가 날 수 있어 서비스가 사라질 때까지 기다린다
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
