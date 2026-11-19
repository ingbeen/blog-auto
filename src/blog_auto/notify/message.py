"""알림 문구 — 실행 요약 · 시작 거부 · 예외 종료 (DESIGN §7.8). 값을 받아 글자만 만든다.

요약의 「사람이 볼 것」: AI 검증 should_fix 는 항목마다 앞부분만, [가독성] 은 개수만, 그 밖 경고는 전문 —
알림은 아침에 무엇부터 볼지 고르는 데 쓰고 전문은 미리보기 맨 위에 있다 (D110).
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.config import REPO_ROOT
from blog_auto.db.posts import STATUS_DRAFTED
from blog_auto.db.runs import AgentCallUsage
from blog_auto.notify.quiet import WEEKDAY_NAMES
from blog_auto.publisher.save import SaveOutcome
from blog_auto.writer.command import WriteOutcome
from blog_auto.writer.post import PostOutcome

APP = "[blog-auto]"
SHOULD_FIX_CHARS = 100
READABILITY_PREFIX = "[가독성]"
TRIGGER_NAMES = {"MANUAL": "수동", "SCHEDULE": "예약"}
SAVE_STATES = {"FAILED": "저장 실패", "NOT_STARTED": "저장 안 함", "DECLINED": "누르지 않음"}


@dataclass(frozen=True)
class CollectReport:
    stored: int | None  # 이번 수집이 저장한 후보 수 — 수집이 끝나지 못했으면 None
    warnings: tuple[str, ...]
    error: str | None
    urgent: bool  # API 키 인증 실패 · 키 없음 — 사람이 고쳐야 다음 수집이 된다


@dataclass(frozen=True)
class RunReport:
    run_key: str
    run_dir: Path
    trigger: str
    started_at: datetime
    count: int
    save: bool
    collect: CollectReport
    write: WriteOutcome
    usage: Sequence[AgentCallUsage]
    backup: Path | None
    warnings: tuple[str, ...]


def summary_message(report: RunReport) -> str:
    write = report.write
    saves = _saves_by_dir(write)
    lines = [_headline(report, saves), *_alerts(report)]
    lines += [""]
    for post in write.posts:
        lines += _post_lines(post, saves.get(_key(post.post_dir)), report.save)
    if write.not_started:
        lines.append(f"쓰지 못한 키워드: {', '.join(write.not_started)}")
    if write.select_problems:
        lines.append(f"[선정] 응답 문제 {len(write.select_problems)}건 — {_display(report.run_dir / 'select.json')}")
    lines += [""] + _collect_lines(report.collect)
    lines.append(_usage_line(report.usage))
    kinds = _failure_kinds(write)
    if kinds:
        lines.append("실패 갈래: " + " · ".join(f"{kind} {count}" for kind, count in sorted(kinds.items())))
    if report.backup is not None:
        lines.append(f"DB 백업: {_display(report.backup)}")
    lines += [f"[경고] {warning}" for warning in report.warnings]
    lines.append(f"실행 폴더: {_display(report.run_dir)}")
    return "\n".join(lines)


def refusal_message(trigger: str, moment: datetime, reason: str) -> str:
    return f"{APP} {_when(moment)} {TRIGGER_NAMES[trigger]} 실행을 시작하지 않았습니다 — {reason}"


def crash_message(trigger: str, moment: datetime, error: str, run_dir: Path) -> str:
    return (
        f"{APP} [긴급] {_when(moment)} {TRIGGER_NAMES[trigger]} 실행이 예외로 끝났습니다 — {error}\n"
        f"→ {_display(run_dir / 'run.jsonl')} 와 launchd 로그를 확인하세요\n"
        f"실행 폴더: {_display(run_dir)}"
    )


def trial_message(moment: datetime, quiet: str) -> str:
    return f"{APP} 알림 시험 — {_when(moment)} · {quiet}"


def _headline(report: RunReport, saves: dict[str, SaveOutcome]) -> str:
    trigger = TRIGGER_NAMES[report.trigger]
    if report.save:
        done = sum(outcome.result == "SAVED" for outcome in saves.values())
        result = f"임시저장 {done} / 목표 {report.count}편"
    else:
        done = sum(post.status == STATUS_DRAFTED for post in report.write.posts)
        result = f"글 패키지 {done} / 목표 {report.count}편 (저장 안 함)"
    return f"{APP} {_when(report.started_at)} {trigger} 실행 — {result}"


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
    return alerts


def _post_lines(post: PostOutcome, saved: SaveOutcome | None, save: bool) -> list[str]:
    head = f"{post.number}. 「{post.title or post.keyword}」 {post.format} · {post.keyword}"
    if post.rewrites:
        head += f" · 재작성 {post.rewrites}"
    if post.status != STATUS_DRAFTED:
        return [f"{head} — 건너뜀 {post.status}({post.failure or '-'}): {post.reason or '-'}"]
    lines = [f"{head} — {_save_state(saved, save)}"]
    if save and (saved is None or saved.result != "SAVED"):
        lines.append(f"   → blog save --post-dir {_display(post.post_dir)}")
    if post.should_fix:
        lines.append(f"   검토 {len(post.should_fix)}건")
        lines += [f"   - {_shorten(item)}" for item in post.should_fix]
    readability = [note for note in post.notes if note.startswith(READABILITY_PREFIX)]
    if readability:
        lines.append(f"   가독성 {len(readability)}건 (미리보기 맨 위)")
    lines += [f"   [알림] {note}" for note in post.notes if not note.startswith(READABILITY_PREFIX)]
    if saved is not None:
        lines += [f"   [저장] {note}" for note in saved.notes]
    return lines


def _save_state(saved: SaveOutcome | None, save: bool) -> str:
    if not save:
        return "글 패키지"
    if saved is None:
        # 저장 단계에 오지 못함 — 선정 뒤 예외 등. 패키지는 있다
        return "저장 안 함"
    if saved.result == "SAVED":
        return "임시저장"
    reason = f": {_first_line(saved.reason)}" if saved.reason else ""
    kind = f"({saved.failure})" if saved.failure else ""
    return f"{SAVE_STATES[saved.result]}{kind}{reason}"


def _first_line(text: str | None) -> str:
    # 저장 사유는 Playwright 호출 로그가 붙어 여러 줄이 된다 — 알림엔 첫 줄만, 전문은 run.jsonl (D115)
    lines = (text or "").strip().splitlines()
    if not lines:
        return "-"
    return lines[0] if len(lines) == 1 else f"{lines[0]} … (전문은 run.jsonl)"


def _collect_lines(collect: CollectReport) -> list[str]:
    if collect.stored is None:
        return ["수집: 끝나지 못함"]
    lines = [f"수집: 후보 {collect.stored}개 저장 · 경고 {len(collect.warnings)}"]
    lines += [f"   - {warning}" for warning in collect.warnings]
    return lines


def _usage_line(usage: Sequence[AgentCallUsage]) -> str:
    total = sum(call.cost_usd or 0.0 for call in usage)
    five = _first_last([call.five_hour_utilization for call in usage])
    seven = _first_last([call.seven_day_utilization for call in usage])
    return f"사용량: {total:.2f} USD · AI 호출 {len(usage)}번 · 5시간 {five} · 7일 {seven}"


def _first_last(values: Sequence[float | None]) -> str:
    # 호출 도중에 받은 계정 전체 값이라 한 박자 늦다 — 처음과 끝만 보인다 (DESIGN §4.2)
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
    # 저장 쪽은 resolve 한 경로를 쓴다 — 같은 글끼리 맞추려고 양쪽 다 resolve
    return str(path.resolve())


def _shorten(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= SHOULD_FIX_CHARS else flat[:SHOULD_FIX_CHARS] + "…"


def _display(path: Path) -> str:
    # 저장소 루트에서 그대로 붙여 넣을 수 있게
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def _when(moment: datetime) -> str:
    local = moment.astimezone(KST)
    return f"{local:%m-%d}({WEEKDAY_NAMES[local.weekday()]}) {local:%H:%M}"
