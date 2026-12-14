import plistlib
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path

import pytest

from blog_auto import schedule
from blog_auto.clock import KST
from blog_auto.config import Settings, load_settings
from blog_auto.schedule import (
    COMMENT_JOB,
    LABEL,
    PLIST_FILE_NAME,
    SCRAPE_JOB,
    ScheduleError,
    SchedulePaths,
    build_plist,
    install,
    remove,
    schedule_paths,
    status,
    window_end,
)

WriteConfig = Callable[[dict[str, str]], Path]
DOMAIN = "gui/501"
NOT_LOADED_EXIT = 113
SERVICE = f"{DOMAIN}/{LABEL}"
PRINT_LOADED = (
    f"{SERVICE} = {{\n\tactive count = 0\n\tpath = /x.plist\n\tstate = not running\n\n\tprogram = /usr/bin/caffeinate\n"
    "\truns = 2\n\tlast exit code = 0\n\tendpoints = {\n\t\tstate = active\n\t}\n}\n"
)


@dataclass
class FakeLaunchd:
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
    return load_settings(write_config({}), tmp_path / ".env")


@pytest.fixture
def paths(tmp_path: Path) -> SchedulePaths:
    return SchedulePaths(
        plist=tmp_path / "LaunchAgents" / PLIST_FILE_NAME,
        blog_bin=tmp_path / "repo" / ".venv" / "bin" / "blog",
        claude_dir=tmp_path / "home" / ".local" / "bin",
        log_dir=tmp_path / "Logs" / "blog-auto",
    )


def test_plist_runs_blog_post_under_caffeinate_daily_at_the_set_time(paths: SchedulePaths) -> None:
    content = plistlib.loads(build_plist(time(0, 30), paths))

    assert content["Label"] == LABEL
    assert content["ProgramArguments"] == [
        "/usr/bin/caffeinate",
        "-i",
        str(paths.blog_bin),
        "post",
        "--trigger",
        "schedule",
    ]
    assert content["StartCalendarInterval"] == {"Hour": 0, "Minute": 30}
    assert content["StandardOutPath"] == str(paths.log_dir / "run.out.log")
    assert content["StandardErrorPath"] == str(paths.log_dir / "run.err.log")
    assert "RunAtLoad" not in content


def test_plist_environment_is_minimal_and_finds_claude(paths: SchedulePaths) -> None:
    content = plistlib.loads(build_plist(time(0, 30), paths))

    assert content["EnvironmentVariables"] == {
        "PATH": f"{paths.claude_dir}:/usr/bin:/bin",
        "LANG": "ko_KR.UTF-8",
        "TZ": "Asia/Seoul",
    }


def test_schedule_paths_use_claude_found_in_path(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    repo = tmp_path / "repo"
    _executable(repo / ".venv" / "bin" / "blog")
    monkeypatch.setattr(schedule, "REPO_ROOT", repo)

    with pytest.raises(ScheduleError, match="PATH 에서 찾지 못했습니다"):
        schedule_paths(settings, agents_dir=tmp_path, environ={"PATH": str(tmp_path / "empty")})


def _executable(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)


def test_install_writes_checks_enables_then_bootstraps(paths: SchedulePaths) -> None:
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
    launchd = FakeLaunchd(loaded=True)

    install(build_plist(time(0, 30), paths), paths, runner=launchd, domain=DOMAIN)

    assert launchd.subcommands() == ["-lint", "print", "bootout", "print", "enable", "bootstrap"]


def test_failed_bootstrap_is_reported_with_launchctl_message(paths: SchedulePaths) -> None:
    launchd = FakeLaunchd(fail={"bootstrap"})

    with pytest.raises(ScheduleError, match=r"등록\(bootstrap\) 실패 \(종료 코드 5\): bootstrap failed"):
        install(build_plist(time(0, 30), paths), paths, runner=launchd, domain=DOMAIN)


@pytest.mark.parametrize(
    ("loaded", "expected"), [(True, ["print", "bootout", "print", "disable"]), (False, ["print", "disable"])]
)
def test_remove_boots_out_and_disables_and_deletes_plist(
    paths: SchedulePaths, loaded: bool, expected: list[str]
) -> None:
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(build_plist(time(0, 30), paths))
    launchd = FakeLaunchd(loaded=loaded)

    remove(paths.plist, runner=launchd, domain=DOMAIN)

    assert launchd.subcommands() == expected
    assert not paths.plist.exists()


def test_status_reads_print_fields_and_reports_no_problem_when_healthy(
    settings: Settings, paths: SchedulePaths
) -> None:
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(build_plist(time(0, 30), paths))
    launchd = FakeLaunchd(loaded=True, disabled_line=f'\t\t"{LABEL}" => enabled\n')

    result = status(paths.plist, settings, runner=launchd, domain=DOMAIN)

    assert result.problems == []
    assert result.fields == {"state": "not running", "runs": "2", "last exit code": "0"}
    assert (result.loaded, result.disabled, result.plist_time) == (True, "enabled", time(0, 30))


def test_status_reports_disabled_unloaded_and_time_mismatch(settings: Settings, paths: SchedulePaths) -> None:
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(build_plist(time(0, 0), paths))
    launchd = FakeLaunchd(loaded=False, disabled_line=f'\t\t"{LABEL}" => disabled\n')

    result = status(paths.plist, settings, runner=launchd, domain=DOMAIN)

    assert len(result.problems) == 3
    assert "00:00" in result.problems[0] and "00:30" in result.problems[0]
    assert "로드돼 있지 않습니다" in result.problems[1]
    assert "disabled" in result.problems[2]


def test_status_without_plist_tells_to_install(settings: Settings, paths: SchedulePaths) -> None:
    result = status(paths.plist, settings, runner=FakeLaunchd(), domain=DOMAIN)

    assert "blog schedule install" in result.problems[0]
    assert result.disabled is None


@pytest.mark.parametrize(
    ("arguments", "shown"),
    [
        (["/usr/bin/caffeinate", "-i", "/repo/.venv/bin/blog", "run", "--trigger", "schedule"], "blog run --trigger"),
        (None, "읽지 못함"),
    ],
    ids=["old_command", "no_command"],
)
def test_status_tells_to_reinstall_when_the_plist_command_differs_from_the_code(
    settings: Settings, paths: SchedulePaths, arguments: list[str] | None, shown: str
) -> None:
    content = plistlib.loads(build_plist(time(0, 30), paths))
    if arguments is None:
        del content["ProgramArguments"]
    else:
        content["ProgramArguments"] = arguments
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(plistlib.dumps(content))
    launchd = FakeLaunchd(loaded=True, disabled_line=f'\t\t"{LABEL}" => enabled\n')

    result = status(paths.plist, settings, runner=launchd, domain=DOMAIN)

    assert len(result.problems) == 1
    assert shown in result.problems[0]
    assert "blog post --trigger schedule" in result.problems[0]
    assert "blog schedule install 로 다시 등록" in result.problems[0]


def test_comment_plist_runs_blog_comment_under_its_own_label_and_logs(paths: SchedulePaths) -> None:
    content = plistlib.loads(build_plist(time(2, 30), paths, COMMENT_JOB))

    assert content["Label"] == "local.blog-auto.comment"
    assert content["ProgramArguments"] == [
        "/usr/bin/caffeinate",
        "-i",
        str(paths.blog_bin),
        "comment",
        "--trigger",
        "schedule",
    ]
    assert content["StartCalendarInterval"] == {"Hour": 2, "Minute": 30}
    assert content["StandardOutPath"] == str(paths.log_dir / "comment.out.log")
    assert content["StandardErrorPath"] == str(paths.log_dir / "comment.err.log")


def test_comment_status_checks_the_comment_time_and_points_to_its_own_install(
    settings: Settings, paths: SchedulePaths
) -> None:
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(build_plist(time(0, 30), paths, COMMENT_JOB))
    launchd = FakeLaunchd(loaded=True, disabled_line='\t\t"local.blog-auto.comment" => enabled\n')

    result = status(paths.plist, settings, runner=launchd, domain=DOMAIN, job=COMMENT_JOB)

    assert len(result.problems) == 1
    assert "00:30" in result.problems[0] and "02:00" in result.problems[0]
    assert "blog schedule install --comment" in result.problems[0]
    assert launchd.commands[0] == ["/bin/launchctl", "print", f"{DOMAIN}/local.blog-auto.comment"]


def test_scrape_plist_runs_blog_scrape_under_its_own_label_and_logs(paths: SchedulePaths) -> None:
    content = plistlib.loads(build_plist(time(22, 30), paths, SCRAPE_JOB))

    assert content["Label"] == "local.blog-auto.scrape"
    assert content["ProgramArguments"] == [
        "/usr/bin/caffeinate",
        "-i",
        str(paths.blog_bin),
        "scrape",
        "--trigger",
        "schedule",
    ]
    assert content["StartCalendarInterval"] == {"Hour": 22, "Minute": 30}
    assert content["StandardOutPath"] == str(paths.log_dir / "scrape.out.log")
    assert content["StandardErrorPath"] == str(paths.log_dir / "scrape.err.log")


def test_scrape_status_checks_the_scrape_time_and_points_to_its_own_install(
    settings: Settings, paths: SchedulePaths
) -> None:
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(build_plist(time(0, 30), paths, SCRAPE_JOB))
    launchd = FakeLaunchd(loaded=True, disabled_line='\t\t"local.blog-auto.scrape" => disabled\n')

    result = status(paths.plist, settings, runner=launchd, domain=DOMAIN, job=SCRAPE_JOB)

    assert "00:30" in result.problems[0] and "22:30" in result.problems[0]
    assert "blog schedule install --scrape" in result.problems[0]
    assert "disabled" in result.problems[1]
    assert launchd.commands[0] == ["/bin/launchctl", "print", f"{DOMAIN}/local.blog-auto.scrape"]


def test_a_disabled_run_job_is_not_read_as_the_scrape_job(settings: Settings, paths: SchedulePaths) -> None:
    paths.plist.parent.mkdir(parents=True)
    paths.plist.write_bytes(build_plist(time(22, 30), paths, SCRAPE_JOB))
    launchd = FakeLaunchd(loaded=True, disabled_line=f'\t\t"{LABEL}" => disabled\n')

    result = status(paths.plist, settings, runner=launchd, domain=DOMAIN, job=SCRAPE_JOB)

    assert (result.problems, result.disabled) == ([], None)


def _kst(day: int, hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=KST)


@pytest.mark.parametrize(
    ("moment", "closes"),
    [
        (_kst(15, 1, 40), _kst(15, 4, 45)),
        (_kst(15, 1, 40, 4), _kst(15, 4, 45)),
        (_kst(15, 4, 44, 59), _kst(15, 4, 45)),
        (_kst(15, 4, 45), None),
        (_kst(15, 9, 0), None),
        (_kst(15, 1, 39, 59), None),
    ],
)
def test_a_window_inside_one_day_closes_at_its_end_and_excludes_the_end(
    moment: datetime, closes: datetime | None
) -> None:
    assert window_end(moment, time(1, 40), time(4, 45)) == closes


@pytest.mark.parametrize(
    ("moment", "closes"),
    [
        (_kst(15, 23, 30), _kst(16, 4, 45)),
        (_kst(16, 0, 10), _kst(16, 4, 45)),
        (_kst(16, 5, 0), None),
        (_kst(15, 23, 29, 59), None),
    ],
)
def test_a_window_across_midnight_closes_on_the_next_day(moment: datetime, closes: datetime | None) -> None:
    assert window_end(moment, time(23, 30), time(4, 45)) == closes


def test_a_window_reads_the_moment_in_kst() -> None:
    utc_moment = datetime.fromisoformat("2026-12-14T16:50:00+00:00")

    assert window_end(utc_moment, time(1, 40), time(4, 45)) == _kst(15, 4, 45)


def test_a_window_refuses_a_moment_without_a_time_zone() -> None:
    with pytest.raises(ValueError, match="시간대"):
        window_end(datetime(2026, 12, 15, 2, 0), time(1, 40), time(4, 45))
