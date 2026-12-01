from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path

from blog_auto.agent.failures import FailureKind
from blog_auto.agent.pool import STEP_USAGE_CHECK
from blog_auto.clock import KST
from blog_auto.commenter.flow import SKIP_LABELS, CommentReport, SkipKind
from blog_auto.config import REPO_ROOT, Topic
from blog_auto.db.posts import STATUS_DRAFTED
from blog_auto.db.runs import AgentCallUsage, Trigger
from blog_auto.notify.quiet import WEEKDAY_NAMES
from blog_auto.publisher.save import SaveOutcome
from blog_auto.season.refresh import SeasonReport
from blog_auto.writer.command import WriteOutcome
from blog_auto.writer.post import PostOutcome

APP = "[blog-auto]"
INDENT = "   "
READABILITY_PREFIX = "[가독성]"
TRIGGER_NAMES: dict[Trigger, str] = {"MANUAL": "수동", "SCHEDULE": "예약"}
SAVE_STATES = {"FAILED": "저장 실패", "NOT_STARTED": "저장 안 함", "DECLINED": "누르지 않음"}
CLOSED_CHROME_ALERT = "켜져 있던 전용 크롬을 닫고 저장했습니다 — 그 창에서 저장하지 않은 수정은 사라졌을 수 있습니다"
MAYBE_SAVED_GUIDE = "저장됐을 수 있음 — 임시저장 목록을 확인하세요 (다시 저장하면 둘이 됩니다)"
UNMEASURED = "잴 수 없음"


@dataclass(frozen=True)
class CollectReport:
    stored: int | None
    warnings: tuple[str, ...]
    error: str | None
    urgent: bool


@dataclass(frozen=True)
class RunComments:
    report: CommentReport | None = None
    not_run: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class RunReport:
    run_key: str
    run_dir: Path
    trigger: Trigger
    started_at: datetime
    count: int
    save: bool
    collect: CollectReport
    write: WriteOutcome
    usage: Sequence[AgentCallUsage]
    backup: Path | None
    warnings: tuple[str, ...]
    categories: Mapping[Topic, str]
    comments: RunComments | None = None
    season: SeasonReport | None = None


def summary_message(report: RunReport) -> str:
    write = report.write
    saves = _saves_by_dir(write)
    lines = [*_headline(report, saves), *_alerts(report)]
    for post in write.posts:
        lines += ["", *_post_lines(post, saves.get(_key(post.post_dir)), report)]
    leftovers = []
    if write.not_started:
        leftovers.append(f"쓰지 못한 키워드: {', '.join(write.not_started)}")
    if write.select_problems:
        leftovers.append(
            f"[선정] 응답 문제 {len(write.select_problems)}건 — {_display(report.run_dir / 'select.json')}"
        )
    if leftovers:
        lines += ["", *leftovers]
    if report.comments is not None:
        lines += ["", *_comment_lines(report.comments)]
    lines += ["", *_collect_lines(report.collect)]
    if report.season is not None:
        lines += ["", *_season_lines(report.season)]
    lines += ["", *_usage_lines(report.usage)]
    others = []
    kinds = _failure_kinds(write)
    if kinds:
        others.append("글 실패 갈래: " + " · ".join(f"{kind} {count}" for kind, count in sorted(kinds.items())))
    if report.backup is not None:
        others.append(f"DB 백업: {_display(report.backup)}")
    others += [f"[경고] {warning}" for warning in report.warnings]
    if others:
        lines += ["", *others]
    lines += ["", "실행 폴더", f"{INDENT}{_display(report.run_dir)}"]
    return "\n".join(lines)


def refusal_message(trigger: Trigger, moment: datetime, reason: str) -> str:
    return f"{APP} {_when(moment)} {TRIGGER_NAMES[trigger]} 실행을 시작하지 않았습니다 — {reason}"


def crash_message(trigger: Trigger, moment: datetime, error: str, run_dir: Path) -> str:
    return (
        f"{APP} [긴급] {_when(moment)} {TRIGGER_NAMES[trigger]} 실행이 예외로 끝났습니다 — {error}\n"
        f"→ {_display(run_dir / 'run.jsonl')} 와 launchd 로그를 확인하세요\n"
        f"실행 폴더: {_display(run_dir)}"
    )


def trial_message(moment: datetime, quiet: str) -> str:
    return f"{APP} 알림 시험 — {_when(moment)} · {quiet}"


def _headline(report: RunReport, saves: dict[str, SaveOutcome]) -> list[str]:
    trigger = TRIGGER_NAMES[report.trigger]
    if report.save:
        done = sum(outcome.result == "SAVED" for outcome in saves.values())
        result = f"임시저장 {done} / 목표 {report.count}편"
    else:
        done = sum(post.status == STATUS_DRAFTED for post in report.write.posts)
        result = f"글 패키지 {done} / 목표 {report.count}편 (저장 안 함)"
    return [f"{APP} {_when(report.started_at)} {trigger} 실행", result]


def _alerts(report: RunReport) -> list[str]:
    write, collect = report.write, report.collect
    alerts = []
    if collect.error is not None:
        tag = "[긴급]" if collect.urgent else "[수집 실패]"
        alerts.append(f"{tag} 수집: {collect.error} — 이전에 수집한 후보로 이어서 썼습니다")
    if write.error is not None:
        if write.stop_kind is FailureKind.AUTH:
            tag = "[긴급]"
        elif write.stop_kind is FailureKind.LIMIT:
            tag = "[한도]"
        else:
            tag = "[작성 멈춤]"
        alerts.append(f"{tag} {write.error}")
    saves = [] if write.saves is None else write.saves.outcomes
    for outcome in saves:
        if outcome.result == "FAILED" and outcome.failure is FailureKind.AUTH:
            alerts.append(f"[긴급] 임시저장: {_first_line(outcome.reason)}")
        if outcome.blocks_next_run:
            alerts.append(f"[조치 필요] 다음 실행도 여기서 멈춥니다 — {_first_line(outcome.reason)}")
    if write.saves is not None and write.saves.error is not None:
        alerts.append(f"[저장 안 됨] 브라우저 문제 — {_first_line(write.saves.error)}")
    if write.saves is not None and write.saves.closed_chrome:
        alerts.append(f"[경고] {CLOSED_CHROME_ALERT}")
    comments = None if report.comments is None else report.comments.report
    if comments is not None and comments.stop_kind is FailureKind.AUTH:
        alerts.append(f"[긴급] 댓글: {_first_line(comments.stopped)}")
    return alerts


def _comment_lines(comments: RunComments) -> list[str]:
    if comments.not_run is not None:
        return ["댓글", f"{INDENT}댓글 안 함 — {comments.not_run}"]
    if comments.error is not None or comments.report is None:
        return ["댓글", f"{INDENT}[오류] {_first_line(comments.error)}"]
    report = comments.report
    results = Counter(outcome.result for outcome in report.outcomes)
    ended_badly = [outcome for outcome in report.outcomes if outcome.clicked and outcome.result != "COMMENTED"]
    counts = [f"등록 {results['COMMENTED']}", f"건너뜀 {results['SKIPPED']}", f"실패 {results['FAILED']}"]
    for label, posted in (("등록됨", True), ("등록 확인 못 함", False)):
        marked = sum(outcome.posted is posted for outcome in ended_badly)
        if marked:
            counts.append(f"{label} {marked}")
    counts.append(f"남은 줄 {'-' if report.remaining is None else report.remaining}")
    lines = ["댓글", f"{INDENT}{' · '.join(counts)}"]
    skips: Counter[SkipKind] = Counter(
        outcome.skip_kind for outcome in report.outcomes if outcome.skip_kind is not None
    )
    if skips:
        order = list(SKIP_LABELS)
        ranked = sorted(skips.items(), key=lambda item: (-item[1], order.index(item[0])))
        lines.append(f"{INDENT}건너뜀: " + " · ".join(f"{SKIP_LABELS[kind]} {count}" for kind, count in ranked))
    if report.list_missing:
        lines.append(f"{INDENT}댓글 대상 목록 파일이 없습니다 — 설정 [comment] targets_file 의 자리에 만드세요")
    if report.invalid:
        lines.append(f"{INDENT}읽지 못한 줄 {len(report.invalid)}개 (목록 파일에 그대로 둠)")
    if report.stopped is not None:
        lines.append(f"{INDENT}[멈춤] {_first_line(report.stopped)}")
    return lines


def _post_lines(post: PostOutcome, saved: SaveOutcome | None, report: RunReport) -> list[str]:
    lines = [
        f"{post.number}. {post.title or post.keyword}",
        f"{INDENT}카테고리: {report.categories[post.format]} · 키워드: {post.keyword}",
    ]
    accounts = _post_accounts(post.post_id, report.usage)
    if accounts:
        lines.append(f"{INDENT}계정: {' → '.join(accounts)}")
    usage = _post_usage(post.post_id, report.usage)
    if usage is not None:
        lines.append(f"{INDENT}{usage}")
    if post.rewrites:
        lines.append(f"{INDENT}재작성 {post.rewrites}번")
    if post.status != STATUS_DRAFTED:
        lines.append(f"{INDENT}상태: 건너뜀 {post.status}({post.failure or '-'}): {post.reason or '-'}")
        if post.failure is FailureKind.LIMIT and post.resume_from is not None:
            keep = " --keep-draft" if post.resume_from == "draft" else ""
            lines.append(f"{INDENT}→ blog rewrite --post-dir {_display(post.post_dir)}{keep}")
        return lines
    lines.append(f"{INDENT}상태: {_save_state(saved, report.save)}")
    if report.save and saved is not None and saved.maybe_saved:
        lines.append(f"{INDENT}→ {MAYBE_SAVED_GUIDE}")
    elif report.save and (saved is None or saved.result != "SAVED"):
        lines.append(f"{INDENT}→ blog save --post-dir {_display(post.post_dir)}")
    if post.revised_reviews:
        lines.append(f"{INDENT}재작성에 넘긴 검토 {post.revised_reviews}건")
    readability = [note for note in post.notes if note.startswith(READABILITY_PREFIX)]
    if readability:
        lines.append(f"{INDENT}가독성 {len(readability)}건 (전문은 글 폴더의 gate.json)")
    lines += [f"{INDENT}[알림] {note}" for note in post.notes if not note.startswith(READABILITY_PREFIX)]
    if saved is not None:
        lines += [f"{INDENT}[저장] {note}" for note in saved.notes]
    return lines


def _post_accounts(post_id: int, usage: Sequence[AgentCallUsage]) -> list[str]:
    accounts: list[str] = []
    for call in usage:
        if call.post_id != post_id or call.step == STEP_USAGE_CHECK or call.account is None:
            continue
        if not accounts or accounts[-1] != call.account:
            accounts.append(call.account)
    return accounts


def _post_usage(post_id: int, usage: Sequence[AgentCallUsage]) -> str | None:
    own = [index for index, call in enumerate(usage) if call.post_id == post_id and call.step != STEP_USAGE_CHECK]
    if not own:
        return None
    cost = sum(usage[index].cost_usd or 0.0 for index in own)
    segments: list[list[int]] = []
    for index in own:
        if segments and usage[segments[-1][-1]].account == usage[index].account:
            segments[-1].append(index)
        else:
            segments.append([index])
    rises = [_five_hour_rise(usage, segment) for segment in segments]
    if len(segments) == 1:
        five = rises[0]
    else:
        five = " · ".join(
            f"{usage[segment[0]].account or '계정 모름'} {rise}" for segment, rise in zip(segments, rises, strict=True)
        )
    return f"사용량: {cost:.2f} USD · 5시간 {five}"


def _five_hour_rise(usage: Sequence[AgentCallUsage], segment: Sequence[int]) -> str:
    account = usage[segment[0]].account
    start = next(
        (
            index
            for index in range(segment[0] - 1, -1, -1)
            if usage[index].account == account and usage[index].five_hour_utilization is not None
        ),
        None,
    )
    if start is None:
        return UNMEASURED
    readings = [
        call.five_hour_utilization
        for call in usage[start : segment[-1] + 1]
        if call.account == account and call.five_hour_utilization is not None
    ]
    if len(readings) < 2 or any(later < earlier for earlier, later in pairwise(readings)):
        return UNMEASURED
    return f"약 +{(readings[-1] - readings[0]) * 100:.0f}%p"


def _save_state(saved: SaveOutcome | None, save: bool) -> str:
    if not save:
        return "글 패키지"
    if saved is None:
        return "저장 안 함"
    if saved.result == "SAVED":
        return "임시저장"
    reason = f": {_first_line(saved.reason)}" if saved.reason else ""
    kind = f"({saved.failure})" if saved.failure else ""
    return f"{SAVE_STATES[saved.result]}{kind}{reason}"


def _first_line(text: str | None) -> str:
    lines = (text or "").strip().splitlines()
    if not lines:
        return "-"
    return lines[0] if len(lines) == 1 else f"{lines[0]} … (전문은 run.jsonl)"


def _collect_lines(collect: CollectReport) -> list[str]:
    if collect.stored is None:
        return ["수집", f"{INDENT}끝나지 못함"]
    lines = ["수집", f"{INDENT}후보 {collect.stored}개 저장 · 경고 {len(collect.warnings)}"]
    lines += [f"{INDENT}- {warning}" for warning in collect.warnings]
    return lines


def _season_lines(season: SeasonReport) -> list[str]:
    lines = ["시즌 갱신", f"{INDENT}{' · '.join(season.fetched) if season.fetched else '받을 때가 된 출처 없음'}"]
    lines += [f"{INDENT}- [경고] {_first_line(warning)}" for warning in season.warnings]
    return lines


def _usage_lines(usage: Sequence[AgentCallUsage]) -> list[str]:
    total = sum(call.cost_usd or 0.0 for call in usage)
    lines = [
        "사용량",
        f"{INDENT}비용 {total:.2f} USD (API 가격 환산 · 구독 청구액 아님)",
        f"{INDENT}AI 호출 {len(usage)}번",
        "",
        "한도 사용률 (계정 전체 · 이 실행 처음 → 끝)",
    ]
    by_account: dict[str | None, list[AgentCallUsage]] = {}
    for call in usage:
        by_account.setdefault(call.account, []).append(call)
    if set(by_account) <= {None}:
        return lines + _rate_lines(usage, INDENT)
    for account, calls in by_account.items():
        lines += [f"{INDENT}{account or '계정 모름'}", *_rate_lines(calls, INDENT * 2)]
    return lines


def _rate_lines(calls: Sequence[AgentCallUsage], indent: str) -> list[str]:
    five = _first_last([call.five_hour_utilization for call in calls])
    seven = _first_last([call.seven_day_utilization for call in calls])
    return [f"{indent}5시간 {five}", f"{indent}7일 {seven}"]


def _first_last(values: Sequence[float | None]) -> str:
    known = [value for value in values if value is not None]
    if not known:
        return "-"
    return f"{known[0] * 100:.0f}% → {known[-1] * 100:.0f}%"


def _failure_kinds(write: WriteOutcome) -> Counter[str]:
    kinds = Counter(str(post.failure) for post in write.posts if post.failure is not None)
    if write.saves is not None:
        kinds.update(str(outcome.failure) for outcome in write.saves.outcomes if outcome.result == "FAILED")
    if not write.posts and write.stop_kind is not None:
        kinds[str(write.stop_kind)] += 1
    return kinds


def _saves_by_dir(write: WriteOutcome) -> dict[str, SaveOutcome]:
    if write.saves is None:
        return {}
    return {_key(outcome.post_dir): outcome for outcome in write.saves.outcomes}


def _key(path: Path) -> str:
    return str(path.resolve())


def _display(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def _when(moment: datetime) -> str:
    local = moment.astimezone(KST)
    return f"{local:%m-%d}({WEEKDAY_NAMES[local.weekday()]}) {local:%H:%M}"
