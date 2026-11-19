"""요약 알림 문구 — 저장한 글 · 건너뛴 글(사유) · 사람이 볼 것(D110) · 긴급 · 조치 필요 · 사용량 · 실패 갈래
(DESIGN §7.8)."""

from datetime import datetime
from pathlib import Path

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.db.runs import AgentCallUsage
from blog_auto.notify.message import (
    SHOULD_FIX_CHARS,
    CollectReport,
    RunReport,
    crash_message,
    refusal_message,
    summary_message,
)
from blog_auto.publisher.save import SaveOutcome, SaveReport
from blog_auto.writer.command import WriteOutcome
from blog_auto.writer.post import PostOutcome

STARTED = datetime(2026, 11, 20, 0, 30, tzinfo=KST)  # 금요일
COLLECTED = CollectReport(stored=120, warnings=(), error=None, urgent=False)
LONG_SHOULD_FIX = (
    "[검증 · misleading] 블록 30: 「은행이 돈을 조달하는 비용에\n먼저 영향을 주고, 그게 다시\n"
    "대출·예금 금리로 이어지는 구조거든요.」 — 기준금리가 은행 조달비용을 거쳐 대출·예금 금리로"
    " 이어진다는 경로 설명이 리서치 어디에도 없다 → 문장을 빼거나 근거를 단다"
)


def _post(run_dir: Path, number: int, **fields: object) -> PostOutcome:
    values: dict[str, object] = {
        "number": number,
        "keyword": f"키워드{number}",
        "format": "policy",
        "post_id": number,
        "post_dir": run_dir / f"post-0{number}-k{number}",
        "status": "DRAFTED",
        "reason": None,
        "title": f"제목 {number}",
        "failure": None,
        "rewrites": 0,
        "should_fix": (),
        "notes": (),
    }
    values.update(fields)
    return PostOutcome(**values)  # type: ignore[arg-type]


def _report(write: WriteOutcome, run_dir: Path, **fields: object) -> RunReport:
    values: dict[str, object] = {
        "run_key": run_dir.name,
        "run_dir": run_dir,
        "trigger": "SCHEDULE",
        "started_at": STARTED,
        "count": len(write.posts) or 1,
        "save": True,
        "collect": COLLECTED,
        "write": write,
        "usage": [],
        "backup": None,
        "warnings": (),
    }
    values.update(fields)
    return RunReport(**values)  # type: ignore[arg-type]


def _write(run_dir: Path, posts: list[PostOutcome], saves: list[SaveOutcome] | None, **fields: object) -> WriteOutcome:
    outcome = WriteOutcome(run_key=run_dir.name, run_dir=run_dir, posts=posts)
    outcome.saves = None if saves is None else SaveReport(outcomes=saves)
    for name, value in fields.items():
        setattr(outcome, name, value)
    return outcome


def test_saved_post_shows_review_items_shortened_and_readability_as_count(tmp_path: Path) -> None:
    """저장한 글: should_fix 는 항목마다 앞 100자(줄바꿈은 공백으로), [가독성] 은 개수만, 그 밖 알림은 전문 (D110).

    Given: 저장된 글 하나 — should_fix 1건(긴 것), [가독성] 2건, AI 검증 실패 경고 1건, 스티커를 뺀 저장 알림 1건
    When: 요약을 만들면
    Then: 머리줄에 날짜 · 예약 · 임시저장 1 / 목표 1편, 검토는 100자 + 「…」, 가독성 2건, 경고 · 저장 알림 전문
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    notes = ("[가독성] 블록 3: 한 줄이 61자", "[가독성] 블록 5: 6줄", "AI 검증 실패 — 기계 검사만으로 판정했습니다")
    post = _post(run_dir, 1, should_fix=(LONG_SHOULD_FIX,), notes=notes)
    saved = SaveOutcome(
        post.post_dir, "제목 1", "SAVED", notes=("블록 7: 스티커 cafe_001-3 를 패널에서 찾지 못해 뺐습니다",)
    )

    text = summary_message(_report(_write(run_dir, [post], [saved]), run_dir))

    flat = " ".join(LONG_SHOULD_FIX.split())
    assert text.splitlines()[0] == "[blog-auto] 11-20(금) 00:30 예약 실행 — 임시저장 1 / 목표 1편"
    assert "1. 「제목 1」 policy · 키워드1 — 임시저장" in text
    assert f"   - {flat[:SHOULD_FIX_CHARS]}…" in text
    assert "   가독성 2건 (미리보기 맨 위)" in text
    assert "   [알림] AI 검증 실패 — 기계 검사만으로 판정했습니다" in text
    assert "   [저장] 블록 7: 스티커 cafe_001-3 를 패널에서 찾지 못해 뺐습니다" in text
    assert "한 줄이 61자" not in text


def test_unsaved_post_gets_the_save_command(tmp_path: Path) -> None:
    """저장하지 못한 글은 사유와 함께 `blog save --post-dir` 한 줄을 준다 (D109).

    Given: 첫 글은 저장 실패, 둘째 글은 앞 글에서 멈춰 시작 안 함
    When: 요약을 만들면
    Then: 두 글 모두 상태 · 사유와 blog save 줄, 실패 갈래에 other 1(저장 실패만 셈)
    """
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

    assert "1. 「제목 1」 policy · 키워드1 — 저장 실패(other): 저장 전 대조가 다릅니다" in text
    assert "2. 「제목 2」 policy · 키워드2 — 저장 안 함(other): 앞 글에서 멈춰 저장하지 않았습니다" in text
    assert f"   → blog save --post-dir {first.post_dir}" in text
    assert f"   → blog save --post-dir {second.post_dir}" in text
    assert "실패 갈래: other 1" in text


def test_skipped_post_shows_status_and_reason(tmp_path: Path) -> None:
    """검사에 끝내 걸린 글은 건너뛴 글로 상태 · 갈래 · 사유를 보인다.

    Given: GATE_FAILED 글 하나
    When: 요약을 만들면
    Then: 「건너뜀 GATE_FAILED(quality): 사유」, blog save 줄 없음
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1, status="GATE_FAILED", failure=FailureKind.QUALITY, reason="본문이 짧습니다", title=None)

    text = summary_message(_report(_write(run_dir, [post], []), run_dir))

    assert "1. 「키워드1」 policy · 키워드1 — 건너뜀 GATE_FAILED(quality): 본문이 짧습니다" in text
    assert "blog save" not in text


def test_auth_stops_and_blocking_popup_are_flagged_at_the_top(tmp_path: Path) -> None:
    """인증으로 멈춘 작성 · 저장은 [긴급], 다음 실행을 막는 이어쓰기 팝업은 [조치 필요] — 머리줄 바로 아래.

    Given: 작성이 auth 로 멈춤, 저장 하나는 auth(로그인 화면), 하나는 남의 팝업
    When: 요약을 만들면
    Then: 둘째 줄부터 [긴급] 작성 · [긴급] 임시저장 · [조치 필요]
    """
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

    assert lines[1:4] == [
        "[긴급] auth 실패로 남은 글을 멈췄습니다 — invalid auth token",
        "[긴급] 임시저장: 로그인 화면으로 넘어갔습니다",
        "[조치 필요] 다음 실행도 여기서 멈춥니다 — 「작성 중인 글이 있습니다」 — blog chrome login 으로 …",
    ]


def test_collect_failure_is_flagged_and_writing_continued(tmp_path: Path) -> None:
    """수집 실패는 맨 위에 — 키 · 인증 문제는 [긴급], 그 밖은 [수집 실패]. 이전 후보로 썼다고 알린다 (D112).

    Given: API 인증 실패로 끝난 수집, 글 하나는 저장됨
    When: 요약을 만들면
    Then: 둘째 줄이 [긴급] 수집 … 이전에 수집한 후보로 이어서 썼습니다, 수집 줄은 「끝나지 못함」
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)
    collect = CollectReport(stored=None, warnings=(), error="인증에 실패해 수집을 멈췄습니다", urgent=True)

    text = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, collect=collect)
    )

    assert text.splitlines()[1] == "[긴급] 수집: 인증에 실패해 수집을 멈췄습니다 — 이전에 수집한 후보로 이어서 썼습니다"
    assert "수집: 끝나지 못함" in text


def test_usage_line_sums_cost_and_shows_first_and_last_rates(tmp_path: Path) -> None:
    """사용량은 비용 합계 · 호출 수 · 5시간과 7일 사용률의 처음 → 끝 (값이 없는 호출은 건너뜀).

    Given: 호출 셋 — 비용 0.05 · 1.7 · 없음, 5시간 0.49 · 없음 · 0.72, 7일 0.81 · 0.82 · 0.83
    When: 요약을 만들면
    Then: 「사용량: 1.75 USD · AI 호출 3번 · 5시간 49% → 72% · 7일 81% → 83%」
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)
    usage = [
        AgentCallUsage(None, "SELECT", "m", "high", 0.05, 4.0, 0.49, 0.81, None),
        AgentCallUsage(1, "RESEARCH", "m", "high", 1.7, 160.0, None, 0.82, None),
        AgentCallUsage(1, "WRITE", "m", "high", None, 60.0, 0.72, 0.83, "other"),
    ]

    text = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, usage=usage)
    )

    assert "사용량: 1.75 USD · AI 호출 3번 · 5시간 49% → 72% · 7일 81% → 83%" in text


def test_no_save_run_counts_packages(tmp_path: Path) -> None:
    """저장하지 않는 실행은 머리줄이 글 패키지 수.

    Given: --no-save 실행, DRAFTED 글 하나
    When: 요약을 만들면
    Then: 「글 패키지 1 / 목표 1편 (저장 안 함)」, blog save 줄 없음
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)

    text = summary_message(_report(_write(run_dir, [post], None), run_dir, save=False, trigger="MANUAL"))

    assert text.splitlines()[0] == "[blog-auto] 11-20(금) 00:30 수동 실행 — 글 패키지 1 / 목표 1편 (저장 안 함)"
    assert "blog save" not in text


def test_refusal_and_crash_messages(tmp_path: Path) -> None:
    """시작 거부는 사유를, 예외 종료는 [긴급] · 오류 · 실행 로그 위치를 준다.

    Given: 거부 사유 하나, 예외 하나
    When: 문구를 만들면
    Then: 거부는 「예약 실행을 시작하지 않았습니다 — 사유」, 예외는 [긴급] 과 run.jsonl 경로
    """
    run_dir = tmp_path / "20261120-0030-abcd"

    refusal = refusal_message("SCHEDULE", STARTED, "daily_drafts 가 0")
    crash = crash_message("SCHEDULE", STARTED, "RuntimeError: 깨짐", run_dir)

    assert refusal == "[blog-auto] 11-20(금) 00:30 예약 실행을 시작하지 않았습니다 — daily_drafts 가 0"
    assert crash.startswith("[blog-auto] [긴급] 11-20(금) 00:30 예약 실행이 예외로 끝났습니다 — RuntimeError: 깨짐")
    assert str(run_dir / "run.jsonl") in crash


PLAYWRIGHT_REASON = (
    "Locator.click: Timeout 30000ms exceeded.\nCall log:\n"
    '  - waiting for locator(".se-panel-tab-sticker").get_by_role("button", name="다음", exact=True)\n'
    "    - element is not enabled"
)


def test_save_reasons_show_only_the_first_line(tmp_path: Path) -> None:
    """저장 사유 · 브라우저 오류는 첫 줄만 싣고 전문은 run.jsonl 에 있다고 알린다 (D115).

    [실측] 2026-11-19 첫 blog run 알림에 Playwright 호출 로그 18줄 · 704자가 그대로 실렸다.

    Given: 여러 줄 사유로 실패한 저장 하나, 여러 줄 브라우저 오류, 한 줄 사유로 시작 안 한 저장 하나
    When: 요약을 만들면
    Then: 여러 줄 사유는 첫 줄 + 「… (전문은 run.jsonl)」, 호출 로그는 없음, 한 줄 사유는 그대로
    """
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
    assert f"1. 「제목 1」 policy · 키워드1 — {shortened}" in text
    assert "2. 「제목 2」 policy · 키워드2 — 저장 안 함(other): 앞 글에서 멈춰 저장하지 않았습니다" in text
    assert (
        "[저장 안 됨] 브라우저 문제 — BrowserType.connect_over_cdp: connect ECONNREFUSED … (전문은 run.jsonl)" in text
    )
    assert "Call log" not in text
