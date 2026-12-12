from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.collector.pipeline import CollectSummary, TopicSummary
from blog_auto.commenter.flow import CommentOutcome, CommentReport, ReplyVisits, Result, ThemeVisits
from blog_auto.config import Topic
from blog_auto.db.runs import AgentCallUsage
from blog_auto.notify.message import (
    CollectReport,
    RunComments,
    RunReport,
    collect_failures,
    comment_failures,
    comment_run_message,
    crash_failure,
    crash_message,
    failure_alert,
    refusal_message,
    season_failures,
    summary_message,
    write_failures,
)
from blog_auto.publisher.save import SaveOutcome, SaveReport, resume_note
from blog_auto.season.refresh import SeasonReport
from blog_auto.writer.command import WriteOutcome
from blog_auto.writer.post import PostOutcome

STARTED = datetime(2026, 11, 20, 0, 30, tzinfo=KST)
HEADLINE = "[blog-auto] 11-20(금) 00:30 예약 실행"
CHECK = "\N{LARGE RED CIRCLE} 확인 필요 — "
COLLECTED = CollectReport(stored=120, warnings=(), error=None, urgent=False)
CATEGORIES: dict[Topic, str] = {"policy": "정책 · 지원금 · 세금", "economy": "경제 지표", "finance": "재테크"}


def _post(run_dir: Path, number: int, **fields: object) -> PostOutcome:
    base = PostOutcome(
        number=number,
        keyword=f"키워드{number}",
        format="policy",
        post_id=number,
        post_dir=run_dir / f"post-0{number}-k{number}",
        status="DRAFTED",
        reason=None,
        title=f"제목 {number}",
        failure=None,
        rewrites=0,
        notes=(),
    )
    return replace(base, **fields)


def _report(write: WriteOutcome, run_dir: Path, **fields: object) -> RunReport:
    base = RunReport(
        run_key=run_dir.name,
        run_dir=run_dir,
        trigger="SCHEDULE",
        started_at=STARTED,
        count=len(write.posts) or 1,
        save=True,
        collect=COLLECTED,
        write=write,
        usage=[],
        backup=None,
        warnings=(),
        categories=CATEGORIES,
    )
    return replace(base, **fields)


def _write(run_dir: Path, posts: list[PostOutcome], saves: list[SaveOutcome] | None, **fields: object) -> WriteOutcome:
    outcome = WriteOutcome(run_key=run_dir.name, run_dir=run_dir, posts=posts)
    outcome.saves = None if saves is None else SaveReport(outcomes=saves)
    for name, value in fields.items():
        setattr(outcome, name, value)
    return outcome


def test_headline_is_two_lines_and_each_section_has_a_name_line(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir)
    ).splitlines()

    assert lines[:4] == ["[blog-auto] 11-20(금) 00:30 예약 실행", "임시저장 1 / 목표 1편", "", "1. 제목 1"]
    assert lines[lines.index("수집") + 1] == "   후보 120개 저장 · 경고 0"
    assert lines[-2:] == ["실행 폴더", f"   {run_dir}"]


def test_post_block_shows_category_keyword_rewrites_and_state(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1, format="finance", rewrites=1)

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir)
    ).splitlines()

    start = lines.index("1. 제목 1")
    assert lines[start + 1 : start + 4] == [
        "   카테고리: 재테크 · 키워드: 키워드1",
        "   재작성 1번",
        "   상태: 임시저장",
    ]


def test_saved_post_shows_readability_as_count_and_other_notes_in_full(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    notes = (
        "[가독성] 도입부: 한 줄이 61자",
        "[가독성] 소제목 「가」 아래: 6줄",
        "AI 검증 실패 — 기계 검사만으로 판정했습니다",
    )
    post = _post(run_dir, 1, notes=notes)
    saved = SaveOutcome(
        post.post_dir, "제목 1", "SAVED", notes=("블록 7: 스티커 cafe_001-3 를 패널에서 찾지 못해 뺐습니다",)
    )

    text = summary_message(_report(_write(run_dir, [post], [saved]), run_dir))

    assert "   가독성 2건 (전문은 글 폴더의 gate.json)" in text
    assert "   [알림] AI 검증 실패 — 기계 검사만으로 판정했습니다" in text
    assert "   [저장] 블록 7: 스티커 cafe_001-3 를 패널에서 찾지 못해 뺐습니다" in text
    assert "한 줄이 61자" not in text


@pytest.mark.parametrize(("revised", "fixed", "kept"), [(3, 2, 1), (0, 0, 0)], ids=["revised_and_finalized", "none"])
def test_reviews_are_shown_only_as_the_revised_count(tmp_path: Path, revised: int, fixed: int, kept: int) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1, revised_reviews=revised, fixed_findings=fixed, kept_reviews=kept)

    text = summary_message(_report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir))

    assert ("   재작성에 넘긴 검토 3건" in text) is bool(revised)
    assert "남은 검토" not in text
    assert "마무리" not in text


def test_unsaved_post_gets_the_save_command(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    first, second = _post(run_dir, 1), _post(run_dir, 2)
    saves = [
        SaveOutcome(first.post_dir, "제목 1", "FAILED", failure=FailureKind.OTHER, reason="저장 전 대조가 다릅니다"),
        SaveOutcome(
            second.post_dir,
            "제목 2",
            "NOT_STARTED",
            failure=FailureKind.OTHER,
            reason="앞 글에서 멈춰 저장하지 않았습니다",
        ),
    ]

    text = summary_message(_report(_write(run_dir, [first, second], saves), run_dir, count=2))

    assert "   상태: 저장 실패(other): 저장 전 대조가 다릅니다" in text
    assert "   상태: 저장 안 함(other): 앞 글에서 멈춰 저장하지 않았습니다" in text
    assert f"   → blog save --post-dir {first.post_dir}" in text
    assert f"   → blog save --post-dir {second.post_dir}" in text
    assert "글 실패 갈래: other 1" in text


def test_skipped_post_shows_status_and_reason(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1, status="GATE_FAILED", failure=FailureKind.QUALITY, reason="본문이 짧습니다", title=None)

    text = summary_message(_report(_write(run_dir, [post], []), run_dir))

    assert "1. 키워드1\n" in text
    assert "   상태: 건너뜀 GATE_FAILED(quality): 본문이 짧습니다" in text
    assert "blog save" not in text


@pytest.mark.parametrize(("resume_from", "suffix"), [("draft", " --keep-draft"), ("research", "")])
def test_post_stopped_by_limit_gets_the_rewrite_command(tmp_path: Path, resume_from: str, suffix: str) -> None:
    run_dir = tmp_path / "20261124-0030-abcd"
    post = _post(
        run_dir, 2, status="SKIPPED", failure=FailureKind.LIMIT, reason="limit — 한도", resume_from=resume_from
    )

    lines = summary_message(_report(_write(run_dir, [post], []), run_dir)).splitlines()

    state = lines.index("   상태: 건너뜀 SKIPPED(limit): limit — 한도")
    assert lines[state + 1] == f"   → blog rewrite --post-dir {post.post_dir}{suffix}"


@pytest.mark.parametrize(
    ("failure", "resume_from"),
    [(FailureKind.LIMIT, None), (FailureKind.QUALITY, "draft"), (FailureKind.OTHER, "research")],
    ids=["limit_before_research", "quality", "other"],
)
def test_rewrite_command_only_for_limit_with_research(
    tmp_path: Path, failure: FailureKind, resume_from: str | None
) -> None:
    run_dir = tmp_path / "20261124-0030-abcd"
    post = _post(run_dir, 1, status="SKIPPED", failure=failure, reason="멈춤", resume_from=resume_from)

    text = summary_message(_report(_write(run_dir, [post], []), run_dir))

    assert "blog rewrite" not in text


def test_post_that_may_be_saved_gets_no_save_command(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261124-0030-abcd"
    post = _post(run_dir, 1)
    saves = [
        SaveOutcome(
            post.post_dir,
            "제목 1",
            "FAILED",
            failure=FailureKind.OTHER,
            reason="「저장」을 눌렀지만 목록에서 이 글을 찾지 못했습니다",
            maybe_saved=True,
        )
    ]

    lines = summary_message(_report(_write(run_dir, [post], saves), run_dir)).splitlines()

    state = lines.index("   상태: 저장 실패(other): 「저장」을 눌렀지만 목록에서 이 글을 찾지 못했습니다")
    assert lines[state + 1] == "   → 저장됐을 수 있음 — 임시저장 목록을 확인하세요 (다시 저장하면 둘이 됩니다)"
    assert not any("blog save" in line for line in lines)


def test_auth_stops_and_blocking_popup_are_flagged_at_the_top(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    first, second = _post(run_dir, 1), _post(run_dir, 2)
    saves = [
        SaveOutcome(
            first.post_dir, "제목 1", "FAILED", failure=FailureKind.AUTH, reason="로그인 화면으로 넘어갔습니다"
        ),
        SaveOutcome(
            second.post_dir,
            "제목 2",
            "FAILED",
            failure=FailureKind.OTHER,
            reason="「작성 중인 글이 있습니다」 — blog chrome login 으로 …",
            blocks_next_run=True,
        ),
    ]
    write = _write(
        run_dir,
        [first, second],
        saves,
        error="auth 실패로 남은 글을 멈췄습니다 — invalid auth token",
        stop_kind=FailureKind.AUTH,
    )

    lines = summary_message(_report(write, run_dir, count=3)).splitlines()

    assert lines[3:6] == [
        "[긴급] auth 실패로 남은 글을 멈췄습니다 — invalid auth token",
        "[긴급] 임시저장: 로그인 화면으로 넘어갔습니다",
        "[조치 필요] 다음 실행도 여기서 멈춥니다 — 「작성 중인 글이 있습니다」 — blog chrome login 으로 …",
    ]


def test_closing_a_running_chrome_is_flagged_at_the_top(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)
    write = _write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")])
    assert write.saves is not None
    write.saves.closed_chrome = True

    lines = summary_message(_report(write, run_dir)).splitlines()

    assert lines[3] == (
        "[경고] 켜져 있던 전용 크롬을 닫고 저장했습니다 — 그 창에서 저장하지 않은 수정은 사라졌을 수 있습니다"
    )


def test_collect_failure_is_flagged_and_writing_continued(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)
    collect = CollectReport(stored=None, warnings=(), error="인증에 실패해 수집을 멈췄습니다", urgent=True)

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, collect=collect)
    ).splitlines()

    assert lines[3] == "[긴급] 수집: 인증에 실패해 수집을 멈췄습니다 — 이전에 수집한 후보로 이어서 썼습니다"
    assert lines[lines.index("수집") + 1] == "   끝나지 못함"


def test_usage_block_sums_cost_and_shows_first_and_last_rates(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)
    usage = [
        AgentCallUsage(None, "SELECT", "m", "high", 0.05, 4.0, 0.49, 0.81, None),
        AgentCallUsage(1, "RESEARCH", "m", "high", 1.7, 160.0, None, 0.82, None),
        AgentCallUsage(1, "WRITE", "m", "high", None, 60.0, 0.72, 0.83, "other"),
    ]

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, usage=usage)
    ).splitlines()

    start = lines.index("사용량")
    assert lines[start : start + 7] == [
        "사용량",
        "   비용 1.75 USD (API 가격 환산 · 구독 청구액 아님)",
        "   AI 호출 3번",
        "",
        "한도 사용률 (계정 전체 · 이 실행 처음 → 끝)",
        "   5시간 49% → 72%",
        "   7일 81% → 83%",
    ]


def _call(post_id: int | None, step: str, account: str, five: float, seven: float, **fields: object) -> AgentCallUsage:
    base = AgentCallUsage(
        post_id=post_id,
        step=step,
        model="m",
        effort="high",
        cost_usd=0.1,
        elapsed_seconds=1.0,
        five_hour_utilization=five,
        seven_day_utilization=seven,
        failure_kind=None,
        account=account,
    )
    return replace(base, **fields)


def test_rates_are_shown_per_account_in_the_order_first_used(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261125-0030-abcd"
    posts = [_post(run_dir, 1), _post(run_dir, 2)]
    usage = [
        _call(None, "USAGE_CHECK", "sub3", 0.0, 0.27),
        _call(1, "RESEARCH", "sub3", 0.26, 0.28),
        _call(2, "USAGE_CHECK", "sub1", 0.0, 0.41),
        _call(2, "RESEARCH", "sub1", 0.05, 0.42),
    ]
    saves = [SaveOutcome(post.post_dir, post.title or "", "SAVED") for post in posts]

    lines = summary_message(_report(_write(run_dir, posts, saves), run_dir, usage=usage)).splitlines()

    start = lines.index("한도 사용률 (계정 전체 · 이 실행 처음 → 끝)")
    assert lines[start + 1 : start + 7] == [
        "   sub3",
        "      5시간 0% → 26%",
        "      7일 27% → 28%",
        "   sub1",
        "      5시간 0% → 5%",
        "      7일 41% → 42%",
    ]


def test_post_block_names_the_accounts_that_wrote_it(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261125-0030-abcd"
    post = _post(run_dir, 1)
    usage = [
        _call(1, "RESEARCH", "sub3", 0.3, 0.3),
        _call(1, "WRITE", "sub3", 1.02, 0.3, failure_kind="limit"),
        _call(1, "USAGE_CHECK", "sub5", 0.7, 0.6),
        _call(1, "USAGE_CHECK", "sub1", 0.0, 0.4),
        _call(1, "WRITE", "sub1", 0.0, 0.4),
    ]

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, usage=usage)
    ).splitlines()

    start = lines.index("1. 제목 1")
    assert lines[start + 2] == "   계정: sub3 → sub1"


def test_post_block_shows_its_cost_and_the_approximate_five_hour_rise_from_the_reading_before_it_to_its_last_call(
    tmp_path: Path,
) -> None:
    run_dir = tmp_path / "20261127-1912-abcd"
    posts = [_post(run_dir, 1), _post(run_dir, 2)]
    usage = [
        _call(None, "SELECT", "sub3", 0.01, 0.76),
        _call(1, "USAGE_CHECK", "sub3", 0.02, 0.76, cost_usd=0.1),
        _call(1, "USAGE_CHECK", "main", 0.99, 0.13, cost_usd=0.1),
        _call(1, "RESEARCH", "sub3", 0.15, 0.77, cost_usd=1.6),
        _call(1, "FACTCHECK", "sub3", 0.33, 0.78, cost_usd=0.25),
        _call(2, "RESEARCH", "sub3", 0.50, 0.79, cost_usd=1.0),
    ]
    saves = [SaveOutcome(post.post_dir, post.title or "", "SAVED") for post in posts]

    lines = summary_message(_report(_write(run_dir, posts, saves), run_dir, usage=usage)).splitlines()

    assert lines[lines.index("1. 제목 1") + 3] == "   사용량: 1.85 USD · 5시간 약 +31%p"
    assert lines[lines.index("2. 제목 2") + 3] == "   사용량: 1.00 USD · 5시간 약 +17%p"


def test_post_usage_names_each_account_when_the_post_switched_accounts(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261125-0030-abcd"
    post = _post(run_dir, 1)
    usage = [
        _call(None, "SELECT", "sub3", 0.30, 0.3),
        _call(1, "RESEARCH", "sub3", 0.35, 0.3, cost_usd=1.5),
        _call(1, "WRITE", "sub3", 1.02, 0.3, cost_usd=0.0, failure_kind="limit"),
        _call(1, "USAGE_CHECK", "sub1", 0.10, 0.4),
        _call(1, "WRITE", "sub1", 0.12, 0.4, cost_usd=0.5),
        _call(1, "FACTCHECK", "sub1", 0.15, 0.4, cost_usd=0.2),
    ]

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, usage=usage)
    ).splitlines()

    assert lines[lines.index("1. 제목 1") + 3] == ("   사용량: 2.20 USD · 5시간 sub3 약 +72%p · sub1 약 +5%p")


@pytest.mark.parametrize(
    ("usage", "cost"),
    [
        ([_call(1, "RESEARCH", "a", 0.15, 0.3), _call(1, "WRITE", "a", 0.30, 0.3)], "0.20"),
        ([_call(None, "SELECT", "a", 0.95, 0.3), _call(1, "RESEARCH", "a", 0.10, 0.3)], "0.10"),
        (
            [
                _call(None, "SELECT", "a", 0.02, 0.3),
                _call(1, "RESEARCH", "a", 0.0, 0.3, five_hour_utilization=None),
            ],
            "0.10",
        ),
        (
            [
                _call(None, "SELECT", "a", 0.10, 0.3),
                _call(1, "RESEARCH", "a", 0.40, 0.3),
                _call(1, "FACTCHECK", "a", 0.05, 0.3),
                _call(1, "FACTCHECK", "a", 0.35, 0.3),
            ],
            "0.30",
        ),
    ],
    ids=[
        "no_reading_before_the_post",
        "window_refilled_during_the_post",
        "post_calls_without_a_reading",
        "window_refilled_and_climbed_back_above_the_reading_before",
    ],
)
def test_post_usage_says_the_five_hour_rise_is_unmeasured_when_the_readings_cannot_bound_it(
    tmp_path: Path, usage: list[AgentCallUsage], cost: str
) -> None:
    run_dir = tmp_path / "20261125-0030-abcd"
    post = _post(run_dir, 1)

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, usage=usage)
    ).splitlines()

    assert lines[lines.index("1. 제목 1") + 3] == f"   사용량: {cost} USD · 5시간 잴 수 없음"


def test_usage_block_without_any_call_shows_zero_and_dashes(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)

    text = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, usage=[])
    )

    assert "   비용 0.00 USD (API 가격 환산 · 구독 청구액 아님)\n   AI 호출 0번" in text
    assert "   5시간 -\n   7일 -" in text


def test_no_save_run_counts_packages(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)

    lines = summary_message(_report(_write(run_dir, [post], None), run_dir, save=False, trigger="MANUAL")).splitlines()

    assert lines[:2] == ["[blog-auto] 11-20(금) 00:30 수동 실행", "글 패키지 1 / 목표 1편 (저장 안 함)"]
    assert not any("blog save" in line for line in lines)


def test_refusal_shows_its_reason_and_crash_is_urgent_with_the_log_path(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"

    refusal = refusal_message("SCHEDULE", STARTED, "daily_posts 가 0", paused=True)
    crash = crash_message("SCHEDULE", STARTED, "RuntimeError: 깨짐", run_dir).splitlines()

    assert refusal == "[blog-auto] 11-20(금) 00:30 예약 실행을 시작하지 않았습니다 — daily_posts 가 0"
    assert crash[0] == f"{CHECK}예외로 끝남"
    assert crash[1] == "[blog-auto] [긴급] 11-20(금) 00:30 예약 실행이 예외로 끝났습니다 — RuntimeError: 깨짐"
    assert str(run_dir / "run.jsonl") in "\n".join(crash)


def test_a_refusal_of_a_schedule_that_is_not_paused_is_flagged_for_checking() -> None:
    refusal = refusal_message("SCHEDULE", STARTED, "Claude 키 파일 — 파일이 없습니다", paused=False)

    assert refusal.splitlines() == [
        f"{CHECK}실행 시작 안 함",
        "[blog-auto] 11-20(금) 00:30 예약 실행을 시작하지 않았습니다 — Claude 키 파일 — 파일이 없습니다",
    ]


PLAYWRIGHT_REASON = (
    "Locator.click: Timeout 30000ms exceeded.\nCall log:\n"
    '  - waiting for locator(".se-panel-tab-sticker").get_by_role("button", name="다음", exact=True)\n'
    "    - element is not enabled"
)


def test_save_reasons_show_only_the_first_line(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    first, second = _post(run_dir, 1), _post(run_dir, 2)
    saves = [
        SaveOutcome(first.post_dir, "제목 1", "FAILED", failure=FailureKind.OTHER, reason=PLAYWRIGHT_REASON),
        SaveOutcome(
            second.post_dir,
            "제목 2",
            "NOT_STARTED",
            failure=FailureKind.OTHER,
            reason="앞 글에서 멈춰 저장하지 않았습니다",
        ),
    ]
    write = _write(run_dir, [first, second], saves)
    assert write.saves is not None
    write.saves.error = "BrowserType.connect_over_cdp: connect ECONNREFUSED\nCall log:\n  - <ws preparing>"

    text = summary_message(_report(write, run_dir, count=2))

    shortened = "저장 실패(other): Locator.click: Timeout 30000ms exceeded. … (전문은 run.jsonl)"
    assert f"   상태: {shortened}" in text
    assert "   상태: 저장 안 함(other): 앞 글에서 멈춰 저장하지 않았습니다" in text
    assert (
        "[저장 안 됨] 브라우저 문제 — BrowserType.connect_over_cdp: connect ECONNREFUSED … (전문은 run.jsonl)" in text
    )
    assert "Call log" not in text


def _comment(result: Result, **fields: Any) -> CommentOutcome:
    base = CommentOutcome(address="l", blog_id="a_blog", log_no="1", title="칼국수 후기", result=result)
    return replace(base, **fields)


def _saved_run(tmp_path: Path, comments: RunComments | None) -> list[str]:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)
    write = _write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")])
    return summary_message(_report(write, run_dir, comments=comments)).splitlines()


def _section(lines: list[str]) -> list[str]:
    start = lines.index("댓글")
    return lines[start + 1 : lines.index("", start)]


def test_comment_section_shows_only_counts_skip_reasons_and_the_stop(tmp_path: Path) -> None:
    text = "와 웨이팅 11팀이라니 진짜 맛집인가 봐요ㅎㅎ"
    outcomes = [
        _comment("COMMENTED", comment=text, liked=True, clicked=True, posted=True),
        _comment("SKIPPED", skip_kind="short"),
        _comment("SKIPPED", skip_kind="liked"),
        _comment("SKIPPED", skip_kind="short"),
        _comment("FAILED", reason="RuntimeError: 본문을 읽지 못했습니다"),
    ]
    report = CommentReport(outcomes=outcomes, stopped="오늘 댓글 상한(10개)에 닿았습니다 — 나머지는 …")

    lines = _saved_run(tmp_path, RunComments(report=report))

    assert _section(lines) == [
        "   등록 1 · 건너뜀 3 · 실패 1",
        "   건너뜀: 본문 짧음 2 · 이미 공감 1",
        "   [멈춤] 오늘 댓글 상한(10개)에 닿았습니다 — 나머지는 …",
    ]
    assert not any(text in line for line in lines)


def test_comment_section_counts_clicked_comments_that_ended_badly_by_whether_they_were_seen_posted(
    tmp_path: Path,
) -> None:
    outcomes = [
        _comment("FAILED", clicked=True, posted=True),
        _comment("FAILED", clicked=True, posted=True),
        _comment("STOPPED", clicked=True, posted=False),
    ]
    report = CommentReport(outcomes=outcomes, stopped="캡차가 떴습니다", stop_kind=FailureKind.OTHER)

    lines = _saved_run(tmp_path, RunComments(report=report))

    assert _section(lines)[0] == "   등록 0 · 건너뜀 0 · 실패 2 · 등록됨 2 · 등록 확인 못 함 1"


def test_comment_section_shows_how_many_commenters_were_found_and_how_many_got_a_reply_visit(
    tmp_path: Path,
) -> None:
    outcomes = [
        _comment("COMMENTED", clicked=True, posted=True, source="REPLY"),
        _comment("SKIPPED", skip_kind="liked", source="REPLY"),
        _comment("COMMENTED", clicked=True, posted=True, source="REPLY"),
        _comment("COMMENTED", clicked=True, posted=True),
    ]
    report = CommentReport(outcomes=outcomes, reply=ReplyVisits(days=7, commenters=13))

    lines = _saved_run(tmp_path, RunComments(report=report))

    assert _section(lines)[:3] == [
        "   등록 3 · 건너뜀 1 · 실패 0",
        "   답방: 최근 7일 댓글 13명 · 등록 2",
        "   건너뜀: 이미 공감 1",
    ]


def test_comment_section_says_the_reply_visits_were_skipped_when_the_admin_list_was_unreadable(
    tmp_path: Path,
) -> None:
    reply = ReplyVisits(days=7, error="관리 화면의 댓글 목록을 읽지 못해 답방을 건너뛰었습니다 — 표 없음\n자세히")
    report = CommentReport(outcomes=[_comment("COMMENTED", clicked=True, posted=True)], reply=reply)

    lines = _saved_run(tmp_path, RunComments(report=report))

    assert _section(lines)[1] == (
        "   답방: [오류] 관리 화면의 댓글 목록을 읽지 못해 답방을 건너뛰었습니다 — 표 없음 … (전문은 run.jsonl)"
    )


@pytest.mark.parametrize(
    ("theme", "line"),
    [
        (ThemeVisits(pages=2), "   이웃 찾기: 목록 2쪽 · 등록 1 · 서로이웃 신청 1"),
        (
            ThemeVisits(pages=1, error="주제별 보기 2쪽 목록을 읽지 못해 이웃 찾기를 멈췄습니다\n자세히"),
            "   이웃 찾기: 목록 1쪽 · 등록 1 · 서로이웃 신청 1"
            " · [오류] 주제별 보기 2쪽 목록을 읽지 못해 이웃 찾기를 멈췄습니다 … (전문은 run.jsonl)",
        ),
    ],
    ids=["read", "unreadable_after_a_page"],
)
def test_comment_section_shows_the_neighbor_finding_pages_and_comments_after_the_reply_visits(
    tmp_path: Path, theme: ThemeVisits, line: str
) -> None:
    outcomes = [
        _comment("COMMENTED", clicked=True, posted=True, source="REPLY"),
        _comment("COMMENTED", clicked=True, posted=True, buddy="REQUESTED"),
    ]
    report = CommentReport(outcomes=outcomes, reply=ReplyVisits(days=7, commenters=1), theme=theme)

    lines = _saved_run(tmp_path, RunComments(report=report))

    assert _section(lines)[1:3] == ["   답방: 최근 7일 댓글 1명 · 등록 1", line]


def test_neighbor_finding_line_counts_each_request_result_and_says_when_the_request_cap_ended_it(
    tmp_path: Path,
) -> None:
    outcomes = [
        _comment("COMMENTED", clicked=True, posted=True, buddy="REQUESTED"),
        _comment("COMMENTED", clicked=True, posted=True, buddy="NOT_ACCEPTING"),
        _comment("COMMENTED", clicked=True, posted=True, buddy="REQUESTED"),
        _comment("COMMENTED", clicked=True, posted=True, buddy="PENDING"),
        _comment("COMMENTED", clicked=True, posted=True, buddy="SPAM_BLOCKED"),
    ]
    report = CommentReport(outcomes=outcomes, theme=ThemeVisits(pages=1, buddy_cap=2))

    lines = _saved_run(tmp_path, RunComments(report=report))

    assert _section(lines)[1] == (
        "   이웃 찾기: 목록 1쪽 · 등록 5 · 서로이웃 신청 2 · 서로이웃 받지 않음 1 · 이미 신청 중 1 · 스팸 차단 1"
        " · 오늘 신청 상한 2건에 닿아 멈춤"
    )


def test_failed_request_is_flagged_at_the_top_with_its_post(tmp_path: Path) -> None:
    failed = _comment(
        "COMMENTED", clicked=True, posted=True, buddy="FAILED", buddy_reason="RuntimeError: 창이 닫혔습니다\n자세히"
    )
    report = CommentReport(outcomes=[failed], theme=ThemeVisits(pages=1))

    lines = _saved_run(tmp_path, RunComments(report=report))

    assert lines[3] == "[신청 실패] 이웃 찾기: RuntimeError: 창이 닫혔습니다 … (전문은 run.jsonl) (l)"


def test_neighbor_finding_warning_is_flagged_at_the_top_and_alerts_even_a_successful_comment_run(
    tmp_path: Path,
) -> None:
    warning = "글 화면의 이웃 버튼이 「이웃 신청중」이라 건너뜁니다 — 처음 보는 버튼 글자입니다 (https://blog.naver.com/a_blog/1)"
    report = CommentReport(outcomes=[_comment("SKIPPED", skip_kind="buddy_unknown", warning=warning)])

    lines = _saved_run(tmp_path, RunComments(report=report))

    assert lines[3] == f"[경고] 이웃 찾기: {warning}"
    assert f"[경고] 이웃 찾기: {warning}" in comment_failures(report, exit_code=0).lines


@pytest.mark.parametrize(
    ("comments", "line"),
    [
        (RunComments(not_run="2편 중 1편 저장"), "   댓글 안 함 — 2편 중 1편 저장"),
        (
            RunComments(error="RuntimeError: 크롬이 죽었습니다\n호출 기록"),
            "   [오류] RuntimeError: 크롬이 죽었습니다 … (전문은 run.jsonl)",
        ),
    ],
    ids=["not_run", "error"],
)
def test_comment_section_says_why_no_comment_results_came(tmp_path: Path, comments: RunComments, line: str) -> None:
    lines = _saved_run(tmp_path, comments)

    assert _section(lines) == [line]


def test_comment_stop_on_a_login_screen_is_also_flagged_urgent_at_the_top(tmp_path: Path) -> None:
    report = CommentReport(stopped="로그인 화면으로 넘어갔습니다", stop_kind=FailureKind.AUTH)

    lines = _saved_run(tmp_path, RunComments(report=report))

    assert lines[3] == "[긴급] 댓글: 로그인 화면으로 넘어갔습니다"


def test_post_only_run_has_no_comment_section(tmp_path: Path) -> None:
    lines = _saved_run(tmp_path, None)

    assert "댓글" not in lines


def test_failure_alert_names_the_manual_command_and_ends_with_the_ai_cost_and_run_folder(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    usage = [_call(None, "SEASON_ANNUAL", "sub", 0.5, 0.2, cost_usd=1.84)]

    lines = failure_alert(
        command="blog season --refresh",
        moment=STARTED,
        alert=season_failures(SeasonReport()),
        usage=usage,
        run_dir=run_dir,
    ).splitlines()

    assert lines[0] == "[blog-auto] 11-20(금) 00:30 수동 blog season --refresh 실패 알림"
    assert lines[-5:] == [
        "",
        "AI 비용 1.84 USD (API 가격 환산 · 구독 청구액 아님) · 호출 1번",
        "",
        "실행 폴더",
        f"   {run_dir}",
    ]


def test_collect_alerts_only_when_an_api_or_ai_failed() -> None:
    clean = CollectSummary(topics={"policy": TopicSummary(stored=3)})
    warned = replace(clean, warnings=["[SEARCHAD] 하루 상한 300회에 닿았습니다"])

    assert collect_failures(clean, None).lines == []
    assert collect_failures(warned, None).lines == [
        "",
        "수집",
        "   후보 3개 저장 · 경고 1",
        "   - [SEARCHAD] 하루 상한 300회에 닿았습니다",
    ]
    assert collect_failures(None, "인증에 실패해 수집을 멈췄습니다").lines[:3] == [
        "[긴급] 수집: 인증에 실패해 수집을 멈췄습니다",
        "",
        "수집",
    ]


def test_season_alerts_only_when_the_refresh_warned_and_then_does_not_say_nothing_was_due() -> None:
    assert season_failures(SeasonReport(fetched=["특일 2026-12 7건"])).lines == []
    assert season_failures(SeasonReport(warnings=["뉴스 일정 AI: [SEASON_SCHEDULE] 응답 모양"])).lines == [
        "",
        "시즌 갱신",
        "   받은 것 없음",
        "   - [경고] 뉴스 일정 AI: [SEASON_SCHEDULE] 응답 모양",
    ]


@pytest.mark.parametrize(
    ("fields", "exit_code", "expected"),
    [
        ({"notes": ("[가독성] 도입부: 한 줄이 61자",)}, 0, None),
        (
            {"notes": ("블로그 검색 실패(limit) — 상한 — 제목은 최근 내 글과만 견줬습니다",)},
            0,
            "   [알림] 블로그 검색 실패(limit)",
        ),
        (
            {"status": "SKIPPED", "failure": FailureKind.QUALITY, "reason": "리서치 검사 실패"},
            1,
            "글 실패 갈래: quality 1",
        ),
    ],
    ids=["readability_only", "search_api_failed", "post_failed"],
)
def test_write_alerts_on_a_failed_run_or_a_note_for_a_person_but_not_on_readability_alone(
    tmp_path: Path, fields: dict[str, object], exit_code: int, expected: str | None
) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1, **fields)
    write = _write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")], exit_code=exit_code)

    lines = write_failures(write, save=True, categories=CATEGORIES).lines

    assert (lines == []) is (expected is None)
    assert expected is None or any(line.startswith(expected) for line in lines)


def test_comment_alerts_when_stopped_even_by_the_usage_limit_but_not_for_skips_or_the_daily_cap() -> None:
    skipped = CommentReport(outcomes=[_comment("SKIPPED", skip_kind="short")])
    capped = CommentReport(stopped="오늘 댓글 상한(10개)에 닿았습니다", stop_kind=FailureKind.LIMIT, daily_cap=True)
    limited = CommentReport(stopped="여유 있는 계정이 없습니다", stop_kind=FailureKind.LIMIT)

    assert comment_failures(skipped, exit_code=0).lines == []
    assert comment_failures(capped, exit_code=0).lines == []
    assert "   [멈춤] 여유 있는 계정이 없습니다" in comment_failures(limited, exit_code=0).lines


def _scheduled_comments(tmp_path: Path, report: CommentReport, *, closed_chrome: bool = False) -> list[str]:
    usage = [_call(None, "COMMENT", "sub", 0.2, 0.3, cost_usd=0.42)]
    return comment_run_message(
        trigger="SCHEDULE",
        started_at=STARTED,
        report=report,
        usage=usage,
        run_dir=tmp_path / "20261120-0030-abcd",
        closed_chrome=closed_chrome,
    ).splitlines()


def test_a_scheduled_comment_summary_shows_the_comment_section_usage_and_run_folder_even_when_all_went_well(
    tmp_path: Path,
) -> None:
    report = CommentReport(outcomes=[_comment("COMMENTED", liked=True, clicked=True, posted=True)])

    lines = _scheduled_comments(tmp_path, report)

    assert lines[0] == "[blog-auto] 11-20(금) 00:30 예약 blog comment 실행"
    assert _section(lines) == ["   등록 1 · 건너뜀 0 · 실패 0"]
    assert "   비용 0.42 USD (API 가격 환산 · 구독 청구액 아님)" in lines
    assert lines[-2:] == ["실행 폴더", f"   {tmp_path / '20261120-0030-abcd'}"]


@pytest.mark.parametrize(
    ("report", "first"),
    [
        (CommentReport(outcomes=[_comment("FAILED", reason="본문을 읽지 못했습니다")]), f"{CHECK}댓글 실패 1"),
        (CommentReport(stopped="여유 있는 계정이 없습니다", stop_kind=FailureKind.LIMIT), f"{CHECK}댓글 멈춤(한도)"),
        (
            CommentReport(stopped="오늘 댓글 상한(10개)에 닿았습니다", stop_kind=FailureKind.LIMIT, daily_cap=True),
            "[blog-auto] 11-20(금) 00:30 예약 blog comment 실행",
        ),
        (
            CommentReport(stopped="설정 [comment] daily_limit 가 0 이라 댓글을 달지 않았습니다"),
            "[blog-auto] 11-20(금) 00:30 예약 blog comment 실행",
        ),
    ],
    ids=["failure", "usage_limit", "daily_cap", "comments_off"],
)
def test_a_scheduled_comment_summary_asks_for_a_check_only_when_something_went_wrong(
    tmp_path: Path, report: CommentReport, first: str
) -> None:
    assert _scheduled_comments(tmp_path, report)[0] == first


def test_closing_a_running_chrome_before_scheduled_comments_is_flagged_at_the_top(tmp_path: Path) -> None:
    lines = _scheduled_comments(tmp_path, CommentReport(), closed_chrome=True)

    assert lines[0] == f"{CHECK}크롬 닫고 댓글"
    assert lines[2].startswith("[경고] 켜져 있던 전용 크롬을 닫고 댓글을 시작했습니다")


def test_crash_alert_carries_only_the_first_line_of_a_long_error(tmp_path: Path) -> None:
    error = "Error: Page.click: Timeout 30000ms exceeded.\nCall log:\n  - waiting for locator"

    lines = crash_failure(error, tmp_path / "runs").lines

    assert lines[0] == "[긴급] 끝나지 못했습니다 — Error: Page.click: Timeout 30000ms exceeded. …"


def _one(
    run_dir: Path,
    *,
    post: dict[str, Any] | None = None,
    saved: dict[str, Any] | None = None,
    write: dict[str, Any] | None = None,
    **report: Any,
) -> RunReport:
    outcome = _post(run_dir, 1, **(post or {}))
    fields: dict[str, Any] = {"result": "SAVED", **(saved or {})}
    save = SaveOutcome(outcome.post_dir, "제목 1", **fields)
    return _report(_write(run_dir, [outcome], [save], **(write or {})), run_dir, **report)


def _commented(**fields: Any) -> RunComments:
    return RunComments(report=CommentReport(**fields))


def _closed_chrome(run_dir: Path) -> RunReport:
    report = _one(run_dir)
    assert report.write.saves is not None
    report.write.saves.closed_chrome = True
    return report


def _browser_error_after_saving(run_dir: Path) -> RunReport:
    report = _one(run_dir)
    assert report.write.saves is not None
    report.write.saves.error = "크롬이 10초 안에 닫히지 않았습니다 — 디버깅 포트가 열려 있을 수 있습니다"
    return report


Build = Callable[[Path], RunReport]


@pytest.mark.parametrize(
    "build",
    [
        lambda d: _one(d),
        lambda d: _one(d, post={"notes": ("[가독성] 도입부: 한 줄이 61자",)}),
        lambda d: _one(d, saved={"notes": (resume_note(STARTED, ours=True),)}),
        lambda d: _one(
            d,
            comments=_commented(
                stopped="오늘 댓글 상한(10개)에 닿았습니다", stop_kind=FailureKind.LIMIT, daily_cap=True
            ),
        ),
        lambda d: _one(d, comments=_commented(stopped="이 실행의 댓글 수(5개)에 닿았습니다")),
        lambda d: _one(d, comments=_commented(outcomes=[_comment("SKIPPED", skip_kind="short")])),
        lambda d: _report(
            _write(d, [_post(d, 1)], None), d, save=False, comments=RunComments(not_run="저장하지 않는 실행")
        ),
    ],
    ids=["all_saved", "readability", "own_earlier_save", "daily_cap", "run_cap", "comment_skips", "no_save"],
)
def test_a_run_that_ended_normally_has_no_line_asking_a_person_to_check(tmp_path: Path, build: Build) -> None:
    report = build(tmp_path / "20261120-0030-abcd")

    lines = summary_message(report).splitlines()

    assert lines[0] == HEADLINE


@pytest.mark.parametrize(
    ("build", "checks"),
    [
        (
            lambda d: _one(d, collect=CollectReport(stored=None, warnings=(), error="인증 실패", urgent=True)),
            "수집 실패",
        ),
        (lambda d: _one(d, write={"error": "선정 단계 실패"}), "작성 멈춤"),
        (lambda d: _one(d, write={"error": "멈춤", "stop_kind": FailureKind.LIMIT}), "작성 멈춤(한도)"),
        (lambda d: _one(d, write={"error": "멈춤", "stop_kind": FailureKind.AUTH}), "작성 멈춤(인증)"),
        (
            lambda d: _one(d, saved={"result": "FAILED", "failure": FailureKind.AUTH, "reason": "로그인 화면"}),
            "저장 멈춤(인증) · 저장 못 한 글 1편",
        ),
        (
            lambda d: _one(d, saved={"result": "FAILED", "reason": "팝업이 남음", "blocks_next_run": True}),
            "다음 실행 막힘 · 저장 못 한 글 1편",
        ),
        (_browser_error_after_saving, "브라우저 문제"),
        (_closed_chrome, "크롬 닫고 저장"),
        (lambda d: _one(d, comments=_commented(stopped="로그인 화면", stop_kind=FailureKind.AUTH)), "댓글 멈춤(인증)"),
        (
            lambda d: _one(
                d, comments=_commented(outcomes=[_comment("SKIPPED", skip_kind="buddy_unknown", warning="w")])
            ),
            "이웃 찾기 경고 1",
        ),
        (
            lambda d: _one(
                d, comments=_commented(outcomes=[_comment("COMMENTED", clicked=True, posted=True, buddy="FAILED")])
            ),
            "신청 실패 1",
        ),
        (lambda d: _one(d, count=3), "선정 부족 2편"),
        (
            lambda d: _report(
                _write(d, [_post(d, 1, status="GATE_FAILED", failure=FailureKind.QUALITY, reason="짧음")], []), d
            ),
            "건너뛴 글 1편",
        ),
        (lambda d: _report(_write(d, [_post(d, 1)], None), d), "저장 못 한 글 1편"),
        (
            lambda d: _one(d, saved={"result": "FAILED", "reason": "목록에 없음", "maybe_saved": True}),
            "저장 확인 1편",
        ),
        (lambda d: _one(d, post={"notes": ("AI 검증 실패 — 기계 검사만으로 판정했습니다",)}), "발행 전 확인 1편"),
        (
            lambda d: _one(d, saved={"notes": ("블록 7: 스티커 cafe_001-3 를 패널에서 찾지 못해 뺐습니다",)}),
            "발행 전 확인 1편",
        ),
        (lambda d: _one(d, saved={"notes": (resume_note(STARTED, ours=False),)}), "발행 전 확인 1편"),
        (
            lambda d: _one(d, write={"select_problems": ["모르는 id 버림: c9", "같은 후보를 두 번 고름: c3"]}),
            "선정 응답 문제 2",
        ),
        (
            lambda d: _one(d, comments=_commented(outcomes=[_comment("FAILED"), _comment("FAILED")])),
            "댓글 실패 2",
        ),
        (
            lambda d: _one(d, comments=_commented(stopped="여유 있는 계정이 없습니다", stop_kind=FailureKind.LIMIT)),
            "댓글 멈춤(한도)",
        ),
        (
            lambda d: _one(d, comments=_commented(stopped="모르는 오류가 2번", stop_kind=FailureKind.OTHER)),
            "댓글 멈춤",
        ),
        (lambda d: _one(d, comments=_commented(reply=ReplyVisits(days=7, error="표 없음"))), "답방 오류"),
        (lambda d: _one(d, comments=_commented(theme=ThemeVisits(pages=1, error="목록 없음"))), "이웃 찾기 오류"),
        (lambda d: _one(d, comments=RunComments(error="RuntimeError: 크롬이 죽었습니다")), "댓글 오류"),
        (
            lambda d: _one(d, collect=CollectReport(stored=3, warnings=("a", "b"), error=None, urgent=False)),
            "수집 경고 2",
        ),
        (lambda d: _one(d, season=SeasonReport(warnings=["연례 행사 AI: 응답 모양"])), "시즌 경고 1"),
        (lambda d: _one(d, warnings=("주간 DB 백업 실패 — 디스크가 가득 찼습니다",)), "실행 경고 1"),
    ],
    ids=[
        "collect_failed",
        "write_stopped",
        "write_limit",
        "write_auth",
        "save_auth",
        "blocks_next_run",
        "browser_error_after_saving",
        "closed_chrome",
        "comment_auth",
        "neighbor_warning",
        "request_failed",
        "selection_short",
        "skipped_post",
        "unsaved_post",
        "maybe_saved",
        "post_note",
        "save_note",
        "human_draft_cancelled",
        "select_problems",
        "comments_failed",
        "comment_usage_limit",
        "comment_stopped",
        "reply_error",
        "theme_error",
        "comment_step_error",
        "collect_warned",
        "season_warned",
        "run_warned",
    ],
)
def test_each_thing_a_person_must_check_is_named_on_a_red_first_line(tmp_path: Path, build: Build, checks: str) -> None:
    report = build(tmp_path / "20261120-0030-abcd")

    lines = summary_message(report).splitlines()

    assert lines[:2] == [f"{CHECK}{checks}", HEADLINE]


def test_the_red_first_line_names_the_checks_in_the_order_the_message_shows_them(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    noted = _post(run_dir, 1, notes=("AI 검증 실패 — 기계 검사만으로 판정했습니다",))
    second, third = _post(run_dir, 2), _post(run_dir, 3)
    skipped = _post(run_dir, 4, status="SKIPPED", failure=FailureKind.LIMIT, reason="limit", resume_from="draft")
    saves = [
        SaveOutcome(noted.post_dir, "제목 1", "SAVED"),
        SaveOutcome(second.post_dir, "제목 2", "FAILED", failure=FailureKind.AUTH, reason="로그인 화면"),
        SaveOutcome(third.post_dir, "제목 3", "NOT_STARTED", failure=FailureKind.AUTH, reason="앞 글에서 멈춤"),
    ]
    write = _write(
        run_dir,
        [noted, second, third, skipped],
        saves,
        error="limit 실패로 남은 글을 멈췄습니다",
        stop_kind=FailureKind.LIMIT,
        select_problems=["모르는 id 버림: c9"],
    )
    assert write.saves is not None
    write.saves.closed_chrome = True
    comments = _commented(
        outcomes=[_comment("SKIPPED", skip_kind="buddy_unknown", warning="처음 보는 버튼"), _comment("FAILED")],
        stopped="여유 있는 계정이 없습니다",
        stop_kind=FailureKind.LIMIT,
        reply=ReplyVisits(days=7, error="표 없음"),
    )
    report = _report(
        write,
        run_dir,
        count=5,
        collect=CollectReport(stored=40, warnings=("[DATALAB] HTTP 503",), error="모르는 예외", urgent=False),
        comments=comments,
        season=SeasonReport(warnings=["연례 행사 AI: 응답 모양"]),
        warnings=("주간 DB 백업 실패 — 디스크가 가득 찼습니다",),
    )

    first = summary_message(report).splitlines()[0]

    assert first == CHECK + " · ".join(
        [
            "수집 실패",
            "작성 멈춤(한도)",
            "저장 멈춤(인증)",
            "크롬 닫고 저장",
            "이웃 찾기 경고 1",
            "선정 부족 1편",
            "건너뛴 글 1편",
            "저장 못 한 글 2편",
            "발행 전 확인 1편",
            "선정 응답 문제 1",
            "댓글 실패 1",
            "답방 오류",
            "댓글 멈춤(한도)",
            "수집 경고 1",
            "시즌 경고 1",
            "실행 경고 1",
        ]
    )


@pytest.mark.parametrize(
    ("build", "checks"),
    [
        (lambda d: collect_failures(None, "인증에 실패해 수집을 멈췄습니다"), ["수집 실패"]),
        (
            lambda d: collect_failures(
                CollectSummary(topics={"policy": TopicSummary(stored=3)}, warnings=["[SEARCHAD] 하루 상한"]), None
            ),
            ["수집 경고 1"],
        ),
        (lambda d: season_failures(SeasonReport(warnings=["뉴스 일정 AI: 응답 모양"])), ["시즌 경고 1"]),
        (
            lambda d: write_failures(
                _write(
                    d, [_post(d, 1, status="GATE_FAILED", failure=FailureKind.QUALITY, reason="짧음")], [], exit_code=1
                ),
                save=True,
                categories=CATEGORIES,
            ),
            ["건너뛴 글 1편"],
        ),
        (
            lambda d: write_failures(_write(d, [_post(d, 1)], None, exit_code=1), save=True, categories=CATEGORIES),
            ["저장 못 한 글 1편"],
        ),
        (
            lambda d: comment_failures(
                CommentReport(stopped="여유 있는 계정이 없습니다", stop_kind=FailureKind.LIMIT), exit_code=0
            ),
            ["댓글 멈춤(한도)"],
        ),
        (
            lambda d: comment_failures(CommentReport(stopped="로그인 화면", stop_kind=FailureKind.AUTH), exit_code=1),
            ["댓글 멈춤(인증)"],
        ),
        (
            lambda d: comment_failures(CommentReport(outcomes=[_comment("FAILED"), _comment("FAILED")]), exit_code=1),
            ["댓글 실패 2"],
        ),
        (lambda d: crash_failure("Error: 고장", d), ["예외로 끝남"]),
    ],
    ids=[
        "collect_failed",
        "collect_warned",
        "season_warned",
        "write_skipped",
        "write_unsaved",
        "comment_usage_limit",
        "comment_auth",
        "comments_failed",
        "crash",
    ],
)
def test_a_manual_failure_alert_carries_its_checks_on_a_red_line_above_the_command_line(
    tmp_path: Path, build: Callable[[Path], Any], checks: list[str]
) -> None:
    alert = build(tmp_path / "20261120-0030-abcd")

    lines = failure_alert(command="blog x", moment=STARTED, alert=alert, usage=None, run_dir=None).splitlines()

    assert lines[:2] == [CHECK + " · ".join(checks), "[blog-auto] 11-20(금) 00:30 수동 blog x 실패 알림"]


def test_a_manual_write_whose_only_note_is_about_an_earlier_save_attempt_is_sent_without_a_red_line(
    tmp_path: Path,
) -> None:
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)
    saved = SaveOutcome(post.post_dir, "제목 1", "SAVED", notes=(resume_note(STARTED, ours=True),))
    alert = write_failures(_write(run_dir, [post], [saved], exit_code=0), save=True, categories=CATEGORIES)

    lines = failure_alert(command="blog write", moment=STARTED, alert=alert, usage=None, run_dir=None).splitlines()

    assert alert.lines != []
    assert lines[0] == "[blog-auto] 11-20(금) 00:30 수동 blog write 실패 알림"
