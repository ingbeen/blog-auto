from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path

from blog_auto.agent.failures import FailureKind
from blog_auto.agent.pool import STEP_USAGE_CHECK
from blog_auto.clock import KST
from blog_auto.collector.pipeline import CollectSummary
from blog_auto.commenter.flow import BUDDY_LABELS, SKIP_LABELS, BuddyState, CommentReport, SkipKind
from blog_auto.config import REPO_ROOT, Topic
from blog_auto.db.posts import STATUS_DRAFTED
from blog_auto.db.runs import AgentCallUsage, Trigger
from blog_auto.notify.quiet import WEEKDAY_NAMES
from blog_auto.publisher.save import SaveOutcome, is_own_resume_note
from blog_auto.scrape.measure import ScrapeSummary
from blog_auto.season.refresh import SeasonReport
from blog_auto.writer.command import WriteOutcome
from blog_auto.writer.post import PostOutcome

APP = "[blog-auto]"
INDENT = "   "
READABILITY_PREFIX = "[가독성]"
TRIGGER_NAMES: dict[Trigger, str] = {"MANUAL": "수동", "SCHEDULE": "예약"}
SAVE_STATES = {"FAILED": "저장 실패", "NOT_STARTED": "저장 안 함", "DECLINED": "누르지 않음"}
CLOSED_CHROME_ALERT = "켜져 있던 전용 크롬을 닫고 저장했습니다 — 그 창에서 저장하지 않은 수정은 사라졌을 수 있습니다"
CLOSED_CHROME_COMMENT_ALERT = (
    "켜져 있던 전용 크롬을 닫고 댓글을 시작했습니다 — 그 창에서 저장하지 않은 수정은 사라졌을 수 있습니다"
)
MAYBE_SAVED_GUIDE = "저장됐을 수 있음 — 임시저장 목록을 확인하세요 (다시 저장하면 둘이 됩니다)"
UNMEASURED = "잴 수 없음"
ATTENTION = "\N{LARGE RED CIRCLE} 확인 필요"
STOP_KIND_NAMES = {FailureKind.LIMIT: "한도", FailureKind.AUTH: "인증"}
CRASHED = "예외로 끝남"
SCRAPE_ERROR = "스크래핑 실패"


@dataclass(frozen=True)
class Alert:
    lines: list[str]
    checks: list[str]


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
    lines = [*_attention(_run_checks(report, saves)), *_headline(report, saves), *_alerts(report)]
    lines += _post_sections(
        write, saves, categories=report.categories, usage=report.usage, save=report.save, run_dir=report.run_dir
    )
    if report.comments is not None:
        lines += ["", *_comment_lines(report.comments)]
    lines += ["", *_collect_lines(report.collect)]
    if report.season is not None:
        lines += ["", *_season_lines(report.season)]
    lines += ["", *_usage_lines(report.usage)]
    others = []
    kinds = _failure_kinds_line(write)
    if kinds is not None:
        others.append(kinds)
    if report.backup is not None:
        others.append(f"DB 백업: {_display(report.backup)}")
    others += [f"[경고] {warning}" for warning in report.warnings]
    if others:
        lines += ["", *others]
    lines += ["", "실행 폴더", f"{INDENT}{_display(report.run_dir)}"]
    return "\n".join(lines)


def refusal_message(
    trigger: Trigger, moment: datetime, reason: str, *, paused: bool, command: str | None = None
) -> str:
    what = TRIGGER_NAMES[trigger] if command is None else f"{TRIGGER_NAMES[trigger]} {command}"
    line = f"{APP} {_when(moment)} {what} 실행을 시작하지 않았습니다 — {reason}"
    return "\n".join([*_attention([] if paused else ["실행 시작 안 함"]), line])


def crash_message(trigger: Trigger, moment: datetime, error: str, run_dir: Path) -> str:
    return "\n".join(
        [
            *_attention([CRASHED]),
            f"{APP} [긴급] {_when(moment)} {TRIGGER_NAMES[trigger]} 실행이 예외로 끝났습니다 — {error}",
            f"→ {_display(run_dir / 'run.jsonl')} 와 launchd 로그를 확인하세요",
            f"실행 폴더: {_display(run_dir)}",
        ]
    )


def trial_message(moment: datetime, quiet: str) -> str:
    return f"{APP} 알림 시험 — {_when(moment)} · {quiet}"


def failure_alert(
    *,
    command: str,
    moment: datetime,
    alert: Alert,
    usage: Sequence[AgentCallUsage] | None,
    run_dir: Path | None,
    trigger: Trigger = "MANUAL",
) -> str:
    text = [
        *_attention(alert.checks),
        f"{APP} {_when(moment)} {TRIGGER_NAMES[trigger]} {command} 실패 알림",
        *alert.lines,
    ]
    if usage is not None:
        total = sum(call.cost_usd or 0.0 for call in usage)
        text += ["", f"AI 비용 {total:.2f} USD (API 가격 환산 · 구독 청구액 아님) · 호출 {len(usage)}번"]
    if run_dir is not None:
        text += ["", "실행 폴더", f"{INDENT}{_display(run_dir)}"]
    return "\n".join(text)


def comment_run_message(
    *,
    trigger: Trigger,
    started_at: datetime,
    report: CommentReport,
    usage: Sequence[AgentCallUsage],
    run_dir: Path,
    closed_chrome: bool,
) -> str:
    comments = RunComments(report=report)
    alerts = _comment_alerts(report)
    checks = _comment_alert_checks(report)
    if closed_chrome:
        alerts.append(f"[경고] {CLOSED_CHROME_COMMENT_ALERT}")
        checks.append("크롬 닫고 댓글")
    checks += _comment_section_checks(comments)
    lines = [*_attention(checks), f"{APP} {_when(started_at)} {TRIGGER_NAMES[trigger]} blog comment 실행", *alerts]
    lines += ["", *_comment_lines(comments), "", *_usage_lines(usage)]
    lines += ["", "실행 폴더", f"{INDENT}{_display(run_dir)}"]
    return "\n".join(lines)


def collect_failures(summary: CollectSummary | None, error: str | None) -> Alert:
    warnings = () if summary is None else tuple(summary.warnings)
    if error is None and not warnings:
        return Alert(lines=[], checks=[])
    stored = None if summary is None else sum(topic.stored for topic in summary.topics.values())
    collect = CollectReport(stored=stored, warnings=warnings, error=error, urgent=error is not None)
    head = [] if error is None else [f"[긴급] 수집: {error}"]
    return Alert(
        lines=[*head, "", *_collect_lines(collect)],
        checks=[*_collect_error_checks(collect), *_collect_warning_checks(collect)],
    )


def scrape_failures(summary: ScrapeSummary | None, error: str | None) -> Alert:
    warnings = () if summary is None else tuple(summary.warnings)
    if error is None and not warnings:
        return Alert(lines=[], checks=[])
    lines = [] if error is None else [f"[오류] 스크래핑: {error}"]
    lines += [f"[경고] {warning}" for warning in warnings]
    if summary is not None:
        lines += ["", _scrape_line(summary)]
    checks = [] if error is None else [SCRAPE_ERROR]
    if warnings:
        checks.append(f"스크래핑 경고 {len(warnings)}")
    return Alert(lines=lines, checks=checks)


def _scrape_line(summary: ScrapeSummary) -> str:
    received = sum(1 for value in summary.screens.values() if isinstance(value, int))
    return (
        f"스크래핑: 화면 {received} / {len(summary.screens)} · 제목 줄 {summary.lines} · 고른 키워드 {summary.picked}"
        f" · 검토 통과 {summary.kept} · 뜨는 후보 {summary.rising}"
    )


def season_failures(season: SeasonReport) -> Alert:
    if not season.warnings:
        return Alert(lines=[], checks=[])
    return Alert(lines=["", *_season_lines(season)], checks=_season_checks(season))


def write_failures(write: WriteOutcome, *, save: bool, categories: Mapping[Topic, str]) -> Alert:
    saved_notes = write.saves is not None and any(outcome.notes for outcome in write.saves.outcomes)
    if write.exit_code == 0 and not saved_notes and not any(_human_notes(post) for post in write.posts):
        return Alert(lines=[], checks=[])
    saves = _saves_by_dir(write)
    lines = [*_write_alerts(write)]
    lines += _post_sections(write, saves, categories=categories, usage=write.usage, save=save, run_dir=write.run_dir)
    kinds = _failure_kinds_line(write)
    checks = [*_write_alert_checks(write), *_post_checks(write, saves, save=save, count=None)]
    return Alert(lines=lines if kinds is None else [*lines, "", kinds], checks=checks)


def comment_failures(report: CommentReport, *, exit_code: int) -> Alert:
    failed_stop = report.stop_kind is not None and not report.daily_cap
    if exit_code == 0 and not failed_stop and not any(outcome.warning for outcome in report.outcomes):
        return Alert(lines=[], checks=[])
    comments = RunComments(report=report)
    return Alert(
        lines=[*_comment_alerts(report), "", *_comment_lines(comments)],
        checks=[*_comment_alert_checks(report), *_comment_section_checks(comments)],
    )


def crash_failure(error: str, runs_dir: Path) -> Alert:
    lines = error.strip().splitlines()
    head = f"{lines[0]} …" if len(lines) > 1 else (lines[0] if lines else "-")
    return Alert(
        lines=[
            f"[긴급] 끝나지 못했습니다 — {head}",
            f"→ 화면 출력과 {_display(runs_dir)} 의 마지막 실행 폴더(run.jsonl)를 확인하세요",
        ],
        checks=[CRASHED],
    )


def fetched_summary(season: SeasonReport) -> str:
    if season.fetched:
        return " · ".join(season.fetched)
    return "받은 것 없음" if season.warnings else "받을 때가 된 출처 없음"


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
    collect = report.collect
    alerts = []
    if collect.error is not None:
        tag = "[긴급]" if collect.urgent else "[수집 실패]"
        alerts.append(f"{tag} 수집: {collect.error} — 이전에 수집한 후보로 이어서 썼습니다")
    alerts += _write_alerts(report.write)
    if report.comments is not None and report.comments.report is not None:
        alerts += _comment_alerts(report.comments.report)
    return alerts


def _write_alerts(write: WriteOutcome) -> list[str]:
    alerts = []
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
    return alerts


def _comment_alerts(comments: CommentReport) -> list[str]:
    alerts = []
    if comments.stop_kind is FailureKind.AUTH:
        alerts.append(f"[긴급] 댓글: {_first_line(comments.stopped)}")
    alerts += [f"[경고] 이웃 찾기: {outcome.warning}" for outcome in comments.outcomes if outcome.warning]
    failed = [outcome for outcome in comments.outcomes if outcome.buddy == "FAILED"]
    alerts += [f"[신청 실패] 이웃 찾기: {_first_line(outcome.buddy_reason)} ({outcome.address})" for outcome in failed]
    return alerts


def reply_line(report: CommentReport) -> str | None:
    reply = report.reply
    if reply is None:
        return None
    if reply.error is not None:
        return f"답방: [오류] {_first_line(reply.error)}"
    found = "-" if reply.commenters is None else reply.commenters
    done = sum(outcome.source == "REPLY" and outcome.result == "COMMENTED" for outcome in report.outcomes)
    return f"답방: 최근 {reply.days}일 댓글 {found}명 · 등록 {done}"


def theme_line(report: CommentReport) -> str | None:
    theme = report.theme
    if theme is None:
        return None
    done = sum(outcome.source == "THEME" and outcome.result == "COMMENTED" for outcome in report.outcomes)
    buddies: Counter[BuddyState] = Counter(outcome.buddy for outcome in report.outcomes if outcome.buddy is not None)
    parts = [f"목록 {theme.pages}쪽", f"등록 {done}", f"{BUDDY_LABELS['REQUESTED']} {buddies['REQUESTED']}"]
    parts += [f"{BUDDY_LABELS[state]} {count}" for state, count in buddies.items() if state != "REQUESTED"]
    if theme.buddy_cap is not None:
        parts.append(f"오늘 신청 상한 {theme.buddy_cap}건에 닿아 멈춤")
    if theme.error is not None:
        parts.append(f"[오류] {_first_line(theme.error)}")
    return "이웃 찾기: " + " · ".join(parts)


def _post_sections(
    write: WriteOutcome,
    saves: dict[str, SaveOutcome],
    *,
    categories: Mapping[Topic, str],
    usage: Sequence[AgentCallUsage],
    save: bool,
    run_dir: Path,
) -> list[str]:
    lines: list[str] = []
    for post in write.posts:
        saved = saves.get(_key(post.post_dir))
        lines += ["", *_post_lines(post, saved, categories=categories, usage=usage, save=save)]
    leftovers = []
    if write.not_started:
        leftovers.append(f"쓰지 못한 키워드: {', '.join(write.not_started)}")
    if write.select_problems:
        leftovers.append(f"[선정] 응답 문제 {len(write.select_problems)}건 — {_display(run_dir / 'select.json')}")
    return lines if not leftovers else [*lines, "", *leftovers]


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
    lines = ["댓글", f"{INDENT}{' · '.join(counts)}"]
    lines += [f"{INDENT}{line}" for line in (reply_line(report), theme_line(report)) if line is not None]
    skips: Counter[SkipKind] = Counter(
        outcome.skip_kind for outcome in report.outcomes if outcome.skip_kind is not None
    )
    if skips:
        order = list(SKIP_LABELS)
        ranked = sorted(skips.items(), key=lambda item: (-item[1], order.index(item[0])))
        lines.append(f"{INDENT}건너뜀: " + " · ".join(f"{SKIP_LABELS[kind]} {count}" for kind, count in ranked))
    if report.stopped is not None:
        lines.append(f"{INDENT}[멈춤] {_first_line(report.stopped)}")
    return lines


def _post_lines(
    post: PostOutcome,
    saved: SaveOutcome | None,
    *,
    categories: Mapping[Topic, str],
    usage: Sequence[AgentCallUsage],
    save: bool,
) -> list[str]:
    lines = [
        f"{post.number}. {post.title or post.keyword}",
        f"{INDENT}카테고리: {categories[post.format]} · 키워드: {post.keyword}",
    ]
    accounts = _post_accounts(post.post_id, usage)
    if accounts:
        lines.append(f"{INDENT}계정: {' → '.join(accounts)}")
    spent = _post_usage(post.post_id, usage)
    if spent is not None:
        lines.append(f"{INDENT}{spent}")
    if post.rewrites:
        lines.append(f"{INDENT}재작성 {post.rewrites}번")
    if post.status != STATUS_DRAFTED:
        lines.append(f"{INDENT}상태: 건너뜀 {post.status}({post.failure or '-'}): {post.reason or '-'}")
        if post.failure is FailureKind.LIMIT and post.resume_from is not None:
            keep = " --keep-draft" if post.resume_from == "draft" else ""
            lines.append(f"{INDENT}→ blog rewrite --post-dir {_display(post.post_dir)}{keep}")
        return lines
    lines.append(f"{INDENT}상태: {_save_state(saved, save)}")
    if save and saved is not None and saved.maybe_saved:
        lines.append(f"{INDENT}→ {MAYBE_SAVED_GUIDE}")
    elif save and (saved is None or saved.result != "SAVED"):
        lines.append(f"{INDENT}→ blog save --post-dir {_display(post.post_dir)}")
    if post.revised_reviews:
        lines.append(f"{INDENT}재작성에 넘긴 검토 {post.revised_reviews}건")
    readability = [note for note in post.notes if note.startswith(READABILITY_PREFIX)]
    if readability:
        lines.append(f"{INDENT}가독성 {len(readability)}건 (전문은 글 폴더의 gate.json)")
    lines += [f"{INDENT}[알림] {note}" for note in _human_notes(post)]
    if saved is not None:
        lines += [f"{INDENT}[저장] {note}" for note in saved.notes]
    return lines


def _human_notes(post: PostOutcome) -> list[str]:
    return [note for note in post.notes if not note.startswith(READABILITY_PREFIX)]


def _attention(checks: Sequence[str]) -> list[str]:
    return [f"{ATTENTION} — {' · '.join(checks)}"] if checks else []


def _run_checks(report: RunReport, saves: dict[str, SaveOutcome]) -> list[str]:
    comments = report.comments
    checks = _collect_error_checks(report.collect) + _write_alert_checks(report.write)
    if comments is not None and comments.report is not None:
        checks += _comment_alert_checks(comments.report)
    checks += _post_checks(report.write, saves, save=report.save, count=report.count)
    if comments is not None:
        checks += _comment_section_checks(comments)
    checks += _collect_warning_checks(report.collect)
    if report.season is not None:
        checks += _season_checks(report.season)
    return checks + _counted("실행 경고", len(report.warnings))


def _write_alert_checks(write: WriteOutcome) -> list[str]:
    checks = [] if write.error is None else [_stop_check("작성 멈춤", write.stop_kind)]
    saves = [] if write.saves is None else write.saves.outcomes
    if any(outcome.result == "FAILED" and outcome.failure is FailureKind.AUTH for outcome in saves):
        checks.append(_stop_check("저장 멈춤", FailureKind.AUTH))
    if any(outcome.blocks_next_run for outcome in saves):
        checks.append("다음 실행 막힘")
    if write.saves is not None and write.saves.error is not None:
        checks.append("브라우저 문제")
    if write.saves is not None and write.saves.closed_chrome:
        checks.append("크롬 닫고 저장")
    return checks


def _comment_alert_checks(report: CommentReport) -> list[str]:
    checks = [_stop_check("댓글 멈춤", FailureKind.AUTH)] if report.stop_kind is FailureKind.AUTH else []
    checks += _counted("이웃 찾기 경고", sum(bool(outcome.warning) for outcome in report.outcomes))
    return checks + _counted("신청 실패", sum(outcome.buddy == "FAILED" for outcome in report.outcomes))


def _post_checks(write: WriteOutcome, saves: dict[str, SaveOutcome], *, save: bool, count: int | None) -> list[str]:
    drafted = [post for post in write.posts if post.status == STATUS_DRAFTED]
    outcomes = [saves.get(_key(post.post_dir)) for post in drafted]
    targets = outcomes if save else []
    unsaved = sum(saved is None or (saved.result != "SAVED" and not saved.maybe_saved) for saved in targets)
    maybe = sum(saved is not None and saved.maybe_saved for saved in targets)
    review = sum(
        bool(_human_notes(post) or _notes_to_check(saved)) for post, saved in zip(drafted, outcomes, strict=True)
    )
    shortfall = 0 if count is None else count - len(write.posts) - len(write.not_started)
    return [
        *_counted("선정 부족", shortfall, "편"),
        *_counted("건너뛴 글", len(write.posts) - len(drafted), "편"),
        *_counted("저장 못 한 글", unsaved, "편"),
        *_counted("저장 확인", maybe, "편"),
        *_counted("발행 전 확인", review, "편"),
        *_counted("선정 응답 문제", len(write.select_problems)),
    ]


def _notes_to_check(saved: SaveOutcome | None) -> list[str]:
    return [] if saved is None else [note for note in saved.notes if not is_own_resume_note(note)]


def _comment_section_checks(comments: RunComments) -> list[str]:
    if comments.not_run is not None:
        return []
    if comments.error is not None or comments.report is None:
        return ["댓글 오류"]
    report = comments.report
    checks = _counted("댓글 실패", sum(outcome.result == "FAILED" for outcome in report.outcomes))
    if report.reply is not None and report.reply.error is not None:
        checks.append("답방 오류")
    if report.theme is not None and report.theme.error is not None:
        checks.append("이웃 찾기 오류")
    if report.stop_kind is not None and report.stop_kind is not FailureKind.AUTH and not report.daily_cap:
        checks.append(_stop_check("댓글 멈춤", report.stop_kind))
    return checks


def _collect_error_checks(collect: CollectReport) -> list[str]:
    return [] if collect.error is None else ["수집 실패"]


def _collect_warning_checks(collect: CollectReport) -> list[str]:
    return _counted("수집 경고", len(collect.warnings))


def _season_checks(season: SeasonReport) -> list[str]:
    return _counted("시즌 경고", len(season.warnings))


def _stop_check(name: str, kind: FailureKind | None) -> str:
    detail = None if kind is None else STOP_KIND_NAMES.get(kind)
    return name if detail is None else f"{name}({detail})"


def _counted(name: str, count: int, unit: str = "") -> list[str]:
    return [f"{name} {count}{unit}"] if count else []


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
    lines = ["시즌 갱신", f"{INDENT}{fetched_summary(season)}"]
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


def _failure_kinds_line(write: WriteOutcome) -> str | None:
    kinds = _failure_kinds(write)
    if not kinds:
        return None
    return "글 실패 갈래: " + " · ".join(f"{kind} {count}" for kind, count in sorted(kinds.items()))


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
