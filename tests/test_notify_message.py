"""요약 알림 문구 — 저장한 글 · 건너뛴 글(사유) · 사람이 볼 것(D110) · 긴급 · 조치 필요 · 사용량 · 실패 갈래
(DESIGN §7.8). 폰에서 읽게 묶음마다 이름 줄, 값은 한 줄에 하나 (D116)."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.config import Topic
from blog_auto.db.runs import AgentCallUsage
from blog_auto.notify.message import (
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
    """머리는 두 줄(시각 · 종류 / 결과), 글 · 수집 · 실행 폴더는 빈 줄로 나뉜 묶음이다 (D116).

    Given: 저장된 글 하나
    When: 요약을 만들면
    Then: 첫 두 줄이 머리, 그 뒤 빈 줄 · 글 묶음, 수집 묶음, 맨 끝 「실행 폴더」 + 들여 쓴 경로
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir)
    ).splitlines()

    assert lines[:4] == ["[blog-auto] 11-20(금) 00:30 예약 실행", "임시저장 1 / 목표 1편", "", "1. 제목 1"]
    assert lines[lines.index("수집") + 1] == "   후보 120개 저장 · 경고 0"
    assert lines[-2:] == ["실행 폴더", f"   {run_dir}"]


def test_post_block_shows_category_keyword_rewrites_and_state(tmp_path: Path) -> None:
    """글 묶음은 제목 줄 아래에 카테고리(설정의 이름) · 키워드, 재작성이 있으면 그 횟수, 상태를 한 줄씩 둔다 (D116).

    Given: 재작성 1번 하고 저장된 finance 글
    When: 요약을 만들면
    Then: 「카테고리: 재테크 · 키워드: 키워드1」 · 「재작성 1번」 · 「상태: 임시저장」 이 차례로
    """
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
    """저장한 글: [가독성] 은 개수만, 그 밖 알림은 전문 (D110).

    Given: 저장된 글 하나 — [가독성] 2건, AI 검증 실패 경고 1건, 스티커를 뺀 저장 알림 1건
    When: 요약을 만들면
    Then: 가독성 2건, 경고 · 저장 알림 전문, 가독성 본문은 없음
    """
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
    """검토 항목은 사람에게 가지 않는다 — 알림에는 「재작성에 넘긴 검토」 개수만, AI 마무리가 고치거나 둔 것은
    보이지 않는다 (D131 · D136).

    고쳐졌는지는 다음 AI 검증으로만 알 수 있어 「고쳤다」가 아니라 「넘겼다」로 쓴다.

    Given: 재작성에 넘긴 수 · AI 마무리가 고친 수 · 그대로 둔 수가 다른 저장된 글
    When: 요약을 만들면
    Then: 넘긴 수는 0 이 아닐 때만 보이고, 「남은 검토」 · AI 마무리는 어디에도 없다
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1, revised_reviews=revised, fixed_findings=fixed, kept_reviews=kept)

    text = summary_message(_report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir))

    assert ("   재작성에 넘긴 검토 3건" in text) is bool(revised)
    assert "남은 검토" not in text
    assert "마무리" not in text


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

    assert "   상태: 저장 실패(other): 저장 전 대조가 다릅니다" in text
    assert "   상태: 저장 안 함(other): 앞 글에서 멈춰 저장하지 않았습니다" in text
    assert f"   → blog save --post-dir {first.post_dir}" in text
    assert f"   → blog save --post-dir {second.post_dir}" in text
    assert "실패 갈래: other 1" in text


def test_skipped_post_shows_status_and_reason(tmp_path: Path) -> None:
    """검사에 끝내 걸린 글은 건너뛴 글로 상태 · 갈래 · 사유를 보인다 — 제목이 없으면 키워드를 제목 줄에.

    Given: 제목 없이 GATE_FAILED 로 끝난 글 하나
    When: 요약을 만들면
    Then: 제목 줄은 키워드, 「상태: 건너뜀 GATE_FAILED(quality): 사유」, blog save 줄 없음
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1, status="GATE_FAILED", failure=FailureKind.QUALITY, reason="본문이 짧습니다", title=None)

    text = summary_message(_report(_write(run_dir, [post], []), run_dir))

    assert "1. 키워드1\n" in text
    assert "   상태: 건너뜀 GATE_FAILED(quality): 본문이 짧습니다" in text
    assert "blog save" not in text


@pytest.mark.parametrize(("resume_from", "suffix"), [("draft", " --keep-draft"), ("research", "")])
def test_post_stopped_by_limit_gets_the_rewrite_command(tmp_path: Path, resume_from: str, suffix: str) -> None:
    """한도로 멈춘 글은 남은 것에서 이어 쓰는 `blog rewrite` 한 줄을 준다 — 원고가 남았으면 그 원고에서(--keep-draft).

    Given: 검증 단계에서 한도로 멈춘 글(원고까지 남음) / 작성 단계에서 멈춘 글(리서치만 남음)
    When: 요약을 만들면
    Then: 상태 줄 다음에 「→ blog rewrite --post-dir <글 폴더>」, 원고가 남았으면 끝에 --keep-draft
    """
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
    """경계: 리서치 전에 한도로 멈춘 글(남은 것 없음)과 한도가 아닌 실패에는 다시 쓰기 줄을 주지 않는다.

    Given: 리서치에서 한도로 멈춘 글 / 원고가 남은 검사 실패 글 / 리서치가 남은 other 실패 글
    When: 요약을 만들면
    Then: 「blog rewrite」 없음
    """
    run_dir = tmp_path / "20261124-0030-abcd"
    post = _post(run_dir, 1, status="SKIPPED", failure=failure, reason="멈춤", resume_from=resume_from)

    text = summary_message(_report(_write(run_dir, [post], []), run_dir))

    assert "blog rewrite" not in text


def test_post_that_may_be_saved_gets_no_save_command(tmp_path: Path) -> None:
    """글 수 +1 을 본 뒤 확인하다 멈춘 글은 다시 저장 줄 대신 목록을 확인하라고 한다 — 따르면 임시저장 글이 둘이 된다.

    Given: 목록 항목을 찾지 못해 저장 실패(저장됐을 수 있음)로 끝난 글
    When: 요약을 만들면
    Then: 상태 줄 다음에 「→ 저장됐을 수 있음 — …」, blog save 줄 없음
    """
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
    """인증으로 멈춘 작성 · 저장은 [긴급], 다음 실행을 막는 이어쓰기 팝업은 [조치 필요] — 머리 두 줄 바로 아래.

    Given: 작성이 auth 로 멈춤, 저장 하나는 auth(로그인 화면), 하나는 남의 팝업
    When: 요약을 만들면
    Then: 셋째 줄부터 [긴급] 작성 · [긴급] 임시저장 · [조치 필요]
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

    assert lines[2:5] == [
        "[긴급] auth 실패로 남은 글을 멈췄습니다 — invalid auth token",
        "[긴급] 임시저장: 로그인 화면으로 넘어갔습니다",
        "[조치 필요] 다음 실행도 여기서 멈춥니다 — 「작성 중인 글이 있습니다」 — blog chrome login 으로 …",
    ]


def test_closing_a_running_chrome_is_flagged_at_the_top(tmp_path: Path) -> None:
    """켜져 있던 전용 크롬을 끄고 저장했으면 머리 바로 아래에 경고 — 그 창의 저장 안 한 수정이 사라졌을 수 있다 (D119).

    Given: 크롬을 끄고 저장한 글 하나
    When: 요약을 만들면
    Then: 셋째 줄이 「[경고] 켜져 있던 전용 크롬을 닫고 저장했습니다 — …」
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)
    write = _write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")])
    assert write.saves is not None
    write.saves.closed_chrome = True

    lines = summary_message(_report(write, run_dir)).splitlines()

    assert lines[2] == (
        "[경고] 켜져 있던 전용 크롬을 닫고 저장했습니다 — 그 창에서 저장하지 않은 수정은 사라졌을 수 있습니다"
    )


def test_collect_failure_is_flagged_and_writing_continued(tmp_path: Path) -> None:
    """수집 실패는 맨 위에 — 키 · 인증 문제는 [긴급], 그 밖은 [수집 실패]. 이전 후보로 썼다고 알린다 (D112).

    Given: API 인증 실패로 끝난 수집, 글 하나는 저장됨
    When: 요약을 만들면
    Then: 셋째 줄이 [긴급] 수집 … 이전에 수집한 후보로 이어서 썼습니다, 수집 묶음은 「끝나지 못함」
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)
    collect = CollectReport(stored=None, warnings=(), error="인증에 실패해 수집을 멈췄습니다", urgent=True)

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, collect=collect)
    ).splitlines()

    assert lines[2] == "[긴급] 수집: 인증에 실패해 수집을 멈췄습니다 — 이전에 수집한 후보로 이어서 썼습니다"
    assert lines[lines.index("수집") + 1] == "   끝나지 못함"


def test_usage_block_sums_cost_and_shows_first_and_last_rates(tmp_path: Path) -> None:
    """사용량은 비용 합계(API 가격 환산) · 호출 수, 한도 사용률은 5시간과 7일의 처음 → 끝 — 값이 없는 호출은 건너뜀.

    Given: 호출 셋 — 비용 0.05 · 1.7 · 없음, 5시간 0.49 · 없음 · 0.72, 7일 0.81 · 0.82 · 0.83
    When: 요약을 만들면
    Then: 사용량 묶음과 한도 사용률 묶음이 한 줄에 한 값씩
    """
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
    """계정을 바꿔 부른 실행은 계정마다 처음 → 끝 — 계정이 섞인 한 줄은 뜻이 없다 (D140).

    Given: 수집 · 1편은 dbzoqltm3(5시간 0 → 26% · 7일 27 → 28%), 2편은 dbzoqltm1(0 → 5% · 41 → 42%)
    When: 요약을 만들면
    Then: 한도 사용률 묶음에 쓴 차례대로 계정 이름 줄과 그 아래 5시간 · 7일
    """
    run_dir = tmp_path / "20261125-0030-abcd"
    posts = [_post(run_dir, 1), _post(run_dir, 2)]
    usage = [
        _call(None, "USAGE_CHECK", "dbzoqltm3", 0.0, 0.27),
        _call(1, "RESEARCH", "dbzoqltm3", 0.26, 0.28),
        _call(2, "USAGE_CHECK", "dbzoqltm1", 0.0, 0.41),
        _call(2, "RESEARCH", "dbzoqltm1", 0.05, 0.42),
    ]
    saves = [SaveOutcome(post.post_dir, post.title or "", "SAVED") for post in posts]

    lines = summary_message(_report(_write(run_dir, posts, saves), run_dir, usage=usage)).splitlines()

    start = lines.index("한도 사용률 (계정 전체 · 이 실행 처음 → 끝)")
    assert lines[start + 1 : start + 7] == [
        "   dbzoqltm3",
        "      5시간 0% → 26%",
        "      7일 27% → 28%",
        "   dbzoqltm1",
        "      5시간 0% → 5%",
        "      7일 41% → 42%",
    ]


def test_post_block_names_the_accounts_that_wrote_it(tmp_path: Path) -> None:
    """글 묶음에 그 글을 쓴 계정 — 도중에 바꿨으면 차례대로, 재기만 하고 쓰지 않은 계정은 빼고 (D140).

    Given: 1편이 dbzoqltm3 에서 작성을 거부당한 뒤 dbzoqltm5(여유 없음 — 재기만)를 건너 dbzoqltm1 에서 이어 씀
    When: 요약을 만들면
    Then: 카테고리 줄 바로 아래 「계정: dbzoqltm3 → dbzoqltm1」
    """
    run_dir = tmp_path / "20261125-0030-abcd"
    post = _post(run_dir, 1)
    usage = [
        _call(1, "RESEARCH", "dbzoqltm3", 0.3, 0.3),
        _call(1, "WRITE", "dbzoqltm3", 1.02, 0.3, failure_kind="limit"),
        _call(1, "USAGE_CHECK", "dbzoqltm5", 0.7, 0.6),
        _call(1, "USAGE_CHECK", "dbzoqltm1", 0.0, 0.4),
        _call(1, "WRITE", "dbzoqltm1", 0.0, 0.4),
    ]

    lines = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, usage=usage)
    ).splitlines()

    start = lines.index("1. 제목 1")
    assert lines[start + 2] == "   계정: dbzoqltm3 → dbzoqltm1"


def test_usage_block_without_any_call(tmp_path: Path) -> None:
    """경계: AI 호출이 하나도 없으면 비용 0 · 호출 0번 · 사용률은 「-」.

    Given: 사용 기록 0건
    When: 요약을 만들면
    Then: 「비용 0.00 USD …」 · 「AI 호출 0번」 · 「5시간 -」 · 「7일 -」
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)

    text = summary_message(
        _report(_write(run_dir, [post], [SaveOutcome(post.post_dir, "제목 1", "SAVED")]), run_dir, usage=[])
    )

    assert "   비용 0.00 USD (API 가격 환산 · 구독 청구액 아님)\n   AI 호출 0번" in text
    assert "   5시간 -\n   7일 -" in text


def test_no_save_run_counts_packages(tmp_path: Path) -> None:
    """저장하지 않는 실행은 머리 둘째 줄이 글 패키지 수.

    Given: --no-save 실행, DRAFTED 글 하나
    When: 요약을 만들면
    Then: 「글 패키지 1 / 목표 1편 (저장 안 함)」, blog save 줄 없음
    """
    run_dir = tmp_path / "20261120-0030-abcd"
    post = _post(run_dir, 1)

    lines = summary_message(_report(_write(run_dir, [post], None), run_dir, save=False, trigger="MANUAL")).splitlines()

    assert lines[:2] == ["[blog-auto] 11-20(금) 00:30 수동 실행", "글 패키지 1 / 목표 1편 (저장 안 함)"]
    assert not any("blog save" in line for line in lines)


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
    assert f"   상태: {shortened}" in text
    assert "   상태: 저장 안 함(other): 앞 글에서 멈춰 저장하지 않았습니다" in text
    assert (
        "[저장 안 됨] 브라우저 문제 — BrowserType.connect_over_cdp: connect ECONNREFUSED … (전문은 run.jsonl)" in text
    )
    assert "Call log" not in text
