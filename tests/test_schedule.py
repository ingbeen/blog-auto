"""launchd 예약 실행 — plist 내용(토큰 없음 · 최소 환경 · claude 경로), 등록 · 해제 명령 순서(bootout + disable),
상태 판독(print · print-disabled · 시각 비교) (DESIGN §7.9). launchctl 은 가짜 실행기로 바꾼다."""

import plistlib
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path

import pytest

from blog_auto import schedule
from blog_auto.config import Settings, load_settings
from blog_auto.schedule import (
    LABEL,
    PLIST_FILE_NAME,
    ScheduleError,
    SchedulePaths,
    build_plist,
    install,
    remove,
    schedule_paths,
    status,
)

WriteConfig = Callable[[dict[str, str]], Path]
DOMAIN = "gui/501"
# launchctl print 의 「서비스 없음」 종료 코드
NOT_LOADED_EXIT = 113
SERVICE = f"{DOMAIN}/{LABEL}"
PRINT_LOADED = (
    f"{SERVICE} = {{\n\tactive count = 0\n\tpath = /x.plist\n\tstate = not running\n\n\tprogram = /usr/bin/caffeinate\n"
    "\truns = 2\n\tlast exit code = 0\n\tendpoints = {\n\t\tstate = active\n\t}\n}\n"
)


@dataclass
class FakeLaunchd:
    """launchctl · plutil 대신 — 로드 상태를 들고 명령을 기록한다. fail 에 넣은 하위 명령은 종료 코드 5."""

    loaded: bool = False
    disabled_line: str = ""
    fail: set[str] = field(default_factory=set)
    commands: list[list[str]] = field(default_factory=list)

    def __call__(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        command = list(args)
        self.commands.append(command)
        sub = command[1]
        if sub in self.fail:
            return subprocess.CompletedProcess(command, 5, "", f"{sub} failed: 5: Input/output error")
        if sub == "print":
            return subprocess.CompletedProcess(
                command, 0 if self.loaded else NOT_LOADED_EXIT, PRINT_LOADED if self.loaded else "", ""
            )
        if sub == "print-disabled":
            return subprocess.CompletedProcess(command, 0, f"disabled services = {{\n{self.disabled_line}}}\n", "")
        if sub == "bootout":
            self.loaded = False
        if sub == "bootstrap":
            self.loaded = True
        return subprocess.CompletedProcess(command, 0, "", "")

    def subcommands(self) -> list[str]:
        return [command[1] for command in self.commands]


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    # 예시 설정의 실행 시각 00:30 (D113)
    return load_settings(write_config({}), tmp_path / ".env")


@pytest.fixture
def paths(tmp_path: Path) -> SchedulePaths:
    return SchedulePaths(
        plist=tmp_path / "LaunchAgents" / PLIST_FILE_NAME,
        blog_bin=tmp_path / "repo" / ".venv" / "bin" / "blog",
        claude_dir=tmp_path / "home" / ".local" / "bin",
        log_dir=tmp_path / "Logs" / "blog-auto",
    )


# ---------------------------------------------------------------- plist


def test_plist_runs_blog_under_caffeinate_daily_at_the_set_time(paths: SchedulePaths) -> None:
    """매일 설정 시각에 `caffeinate -i blog run --trigger schedule` — 등록만으로는 돌지 않는다 (D82).

    Given: 00:30 과 경로들
    When: plist 를 만들면
    Then: Label · 실행 인자 · 시각(0시 30분) · 로그 경로, RunAtLoad 없음
    """
    content = plistlib.loads(build_plist(time(0, 30), paths))

    assert content["Label"] == LABEL
    assert content["ProgramArguments"] == [
        "/usr/bin/caffeinate",
        "-i",
        str(paths.blog_bin),
        "run",
        "--trigger",
        "schedule",
    ]
    assert content["StartCalendarInterval"] == {"Hour": 0, "Minute": 30}
    assert content["StandardOutPath"] == str(paths.log_dir / "run.out.log")
    assert content["StandardErrorPath"] == str(paths.log_dir / "run.err.log")
    assert "RunAtLoad" not in content


def test_plist_environment_is_minimal_and_finds_claude(paths: SchedulePaths) -> None:
    """환경변수는 PATH · LANG · TZ 뿐이고 토큰을 넣지 않는다. PATH 맨 앞이 claude 설치 폴더 (docs/POC.md P4).

    Given: claude 설치 폴더
    When: plist 를 만들면
    Then: 환경변수 키 셋, PATH = <claude 폴더>:/usr/bin:/bin
    """
    content = plistlib.loads(build_plist(time(0, 30), paths))

    assert content["EnvironmentVariables"] == {
        "PATH": f"{paths.claude_dir}:/usr/bin:/bin",
        "LANG": "ko_KR.UTF-8",
        "TZ": "Asia/Seoul",
    }


def test_schedule_paths_use_claude_found_in_path(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """claude 는 지금 셸의 PATH 에서 찾은 자리(링크를 따라가지 않음)를 쓴다.

    Given: 가짜 저장소의 blog 실행 파일, PATH 의 폴더에 있는 claude
    When: 경로를 정하면
    Then: claude_dir 은 그 폴더, plist 는 LaunchAgents 아래
    """
    repo = tmp_path / "repo"
    _executable(repo / ".venv" / "bin" / "blog")
    bin_dir = tmp_path / "bin"
    _executable(bin_dir / "claude")
    monkeypatch.setattr(schedule, "REPO_ROOT", repo)

    found = schedule_paths(settings, agents_dir=tmp_path / "LaunchAgents", environ={"PATH": str(bin_dir)})

    assert found.claude_dir == bin_dir
    assert found.plist == tmp_path / "LaunchAgents" / PLIST_FILE_NAME


def test_schedule_paths_refuse_when_claude_is_missing(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PATH 에 claude 가 없으면 등록하지 않는다 — launchd 에서 claude 를 못 찾는다.

    Given: blog 실행 파일은 있고 PATH 에 claude 가 없음
    When: 경로를 정하면
    Then: ScheduleError
    """
    repo = tmp_path / "repo"
    _executable(repo / ".venv" / "bin" / "blog")
    monkeypatch.setattr(schedule, "REPO_ROOT", repo)

    with pytest.raises(ScheduleError, match="PATH 에서 찾지 못했습니다"):
        schedule_paths(settings, agents_dir=tmp_path, environ={"PATH": str(tmp_path / "empty")})


def _executable(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)


# ---------------------------------------------------------------- 등록 · 해제


def test_install_writes_checks_enables_then_bootstraps(paths: SchedulePaths) -> None:
    """처음 등록: plist 를 쓰고 검사한 뒤 enable → bootstrap. launchd 가 못 만드는 로그 폴더도 만든다.

    Given: 로드되지 않은 상태
    When: 등록하면
    Then: 명령 순서 plutil -lint · print · enable · bootstrap, plist 파일과 로그 폴더가 있다
    """
    launchd = FakeLaunchd()
    content = build_plist(time(0, 30), paths)

    install(content, paths, runner=launchd, domain=DOMAIN)

    assert launchd.commands == [
        ["/usr/bin/plutil", "-lint", str(paths.plist)],
        ["/bin/launchctl", "print", SERVICE],
        ["/bin/launchctl", "enable", SERVICE],
        ["/bin/launchctl", "bootstrap", DOMAIN, str(paths.plist)],
    ]
    assert paths.plist.read_bytes() == content
    assert paths.log_dir.is_dir()


def test_reinstall_boots_out_the_loaded_job_first(paths: SchedulePaths) -> None:
    """이미 로드돼 있으면 내리고(서비스가 사라질 때까지 기다림) 다시 등록한다.

    Given: 로드된 상태
    When: 등록하면
    Then: bootout 뒤 print 로 사라진 것을 보고 enable · bootstrap
    """
    launchd = FakeLaunchd(loaded=True)

    install(build_plist(time(0, 30), paths), paths, runner=launchd, domain=DOMAIN)

    assert launchd.subcommands() == ["-lint", "print", "bootout", "print", "enable", "bootstrap"]


def test_failed_bootstrap_is_reported_with_launchctl_message(paths: SchedulePaths) -> None:
    """등록이 실패하면 launchctl 의 말을 그대로 실어 ScheduleError.

    Given: bootstrap 이 5 로 실패하는 launchd
    When: 등록하면
    Then: ScheduleError(등록 · 종료 코드 5 · 원문)
    """
    launchd = FakeLaunchd(fail={"bootstrap"})

    with pytest.raises(ScheduleError, match=r"등록\(bootstrap\) 실패 \(종료 코드 5\): bootstrap failed"):
        install(build_plist(time(0, 30), paths), paths, runner=launchd, domain=DOMAIN)


@pytest.mark.parametrize(
    ("loaded", "expected"), [(True, ["print", "bootout", "print", "disable"]), (False, ["print", "disable"])]
)
def test_remove_boots_out_and_disables_and_deletes_plist(
    paths: SchedulePaths, loaded: bool, expected: list[str]
) -> None:
    """해제는 bootout(지금) 과 disable(재부팅 뒤) 둘 다 — 로드돼 있지 않아도 disable 은 한다. plist 도 지운다 (P6).

    Given: 로드된 / 로드되지 않은 상태, plist 파일
    When: 해제하면
    Then: 명령 순서, plist 없음
    """
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(build_plist(time(0, 30), paths))
    launchd = FakeLaunchd(loaded=loaded)

    remove(paths.plist, runner=launchd, domain=DOMAIN)

    assert launchd.subcommands() == expected
    assert not paths.plist.exists()


# ---------------------------------------------------------------- 상태


def test_status_reads_print_fields_and_reports_no_problem_when_healthy(
    settings: Settings, paths: SchedulePaths
) -> None:
    """정상: 로드됨 · 재부팅 뒤 켜짐 · plist 시각 = 설정 시각. print 의 바깥 칸(탭 하나)만 읽는다.

    Given: 00:30 plist, 로드된 launchd, print-disabled 에 enabled
    When: 상태를 보면
    Then: 문제 없음, state · runs · last exit code 는 바깥 칸 값
    """
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(build_plist(time(0, 30), paths))
    launchd = FakeLaunchd(loaded=True, disabled_line=f'\t\t"{LABEL}" => enabled\n')

    result = status(paths.plist, settings, runner=launchd, domain=DOMAIN)

    assert result.problems == []
    assert result.fields == {"state": "not running", "runs": "2", "last exit code": "0"}
    assert (result.loaded, result.disabled, result.plist_time) == (True, "enabled", time(0, 30))


def test_status_reports_disabled_unloaded_and_time_mismatch(settings: Settings, paths: SchedulePaths) -> None:
    """문제 셋을 따로 알린다 — plist 시각 ≠ 설정, 지금 로드 안 됨, 재부팅 뒤 꺼짐.

    Given: 00:00 plist(설정은 00:30), 로드 안 된 launchd, print-disabled 에 disabled
    When: 상태를 보면
    Then: 문제 세 건
    """
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(build_plist(time(0, 0), paths))
    launchd = FakeLaunchd(loaded=False, disabled_line=f'\t\t"{LABEL}" => disabled\n')

    result = status(paths.plist, settings, runner=launchd, domain=DOMAIN)

    assert len(result.problems) == 3
    assert "00:00" in result.problems[0] and "00:30" in result.problems[0]
    assert "로드돼 있지 않습니다" in result.problems[1]
    assert "disabled" in result.problems[2]


def test_status_without_plist_tells_to_install(settings: Settings, paths: SchedulePaths) -> None:
    """plist 가 없으면 install 을 하라고 알린다. print-disabled 에 기록이 없으면 None.

    Given: plist 없음, 로드 안 됨, print-disabled 에 이 라벨 없음
    When: 상태를 보면
    Then: 첫 문제가 install 안내, disabled 는 None
    """
    result = status(paths.plist, settings, runner=FakeLaunchd(), domain=DOMAIN)

    assert "blog schedule install" in result.problems[0]
    assert result.disabled is None
