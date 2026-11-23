"""숫자 · 날짜 대조 — 글의 숫자는 리서치 facts 에 있어야 한다 (D36 ①, docs/POC.md P11 「0원」)."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from blog_auto.gates.numbers import allowed_values, flag_numbers
from blog_auto.models import Fact, HeadingBlock, ParagraphBlock, PostDraft, Research

TODAY = date(2026, 11, 18)
ALLOWED = allowed_values(TODAY, ["연말정산 미리보기"])


def check_numbers(draft: PostDraft, research: Research, allowed: frozenset[Decimal]) -> list[str]:
    return [flag.reason() for flag in flag_numbers(draft, research, allowed)]


def _research(*claims: str, **fields: Any) -> Research:
    facts = [
        Fact(claim=claim, value=fields.get("value"), unit=None, as_of=fields.get("as_of"), source_ids=["s1"])
        for claim in claims
    ]
    return Research(queries=[], sources=[], facts=facts, reader_questions=[], conflicts=[], unverified=[])


def _draft(*paragraphs: str, title: str = "제목", heading: str | None = None, **fields: Any) -> PostDraft:
    blocks: list[Any] = [
        ParagraphBlock(type="paragraph", text=text, align="left", source_ids=["s1"], emphasis=[]) for text in paragraphs
    ]
    if heading is not None:
        blocks.insert(1, HeadingBlock(type="heading", text=heading))
    return PostDraft(
        title=title,
        title_candidates=fields.get("title_candidates", []),
        thumbnail_lines=fields.get("thumbnail_lines", []),
        tags=fields.get("tags", []),
        summary=fields.get("summary", "요약"),
        blocks=blocks,
    )


def test_number_missing_from_research_fails_even_in_a_heading() -> None:
    """리서치에 없는 숫자는 소제목에 있어도 실패다 — P11 에서 LLM 검증이 놓친 「0원」.

    Given: 카드 사용액 기준만 있는 리서치, 소제목에 「0원」이 든 글
    When: 대조하면
    Then: 사유 하나 — 「0원」의 숫자와 블록 1(heading)
    """
    research = _research("신용카드 사용액이 총급여의 25%를 넘어야 공제된다")
    draft = _draft("총급여의 25%를 넘게 써야 공제돼요.", heading="카드 사용액이 0원이거나 적다면")

    reasons = check_numbers(draft, research, ALLOWED)

    assert len(reasons) == 1
    assert "「0」" in reasons[0]
    assert "블록 1(heading)" in reasons[0]


@pytest.mark.parametrize(
    ("fact", "sentence"),
    [
        ("지원 금액은 1,000,000원이다", "최대 100만 원까지 받을 수 있어요."),
        ("기준금리는 연 3%다", "기준금리는 연 3.00%예요."),
        ("총 지원 한도는 120,000,000원이다", "한도는 1억 2천만 원이에요."),
        ("총 지원 한도는 1억 2천만 원이다", "한도는 120,000,000원이에요."),
        ("신청은 2026-12-18 까지", "12월 18일까지 신청하세요."),
        ("신청은 12월 18일까지", "마감은 2026.12.18 이에요."),
        ("신청은 12월 18일까지", "마감은 12.18 이에요."),
    ],
    ids=["man_won", "trailing_zeros", "compound_to_plain", "plain_to_compound", "iso_date", "dotted_date", "month_day"],
)
def test_same_value_in_other_notation_passes(fact: str, sentence: str) -> None:
    """같은 값을 다른 꼴로 써도 근거가 있다 — 만 · 억 환산, 소수 끝의 0, 이어 쓴 금액, 날짜 꼴.

    Given: 리서치 사실 하나와 같은 값을 다른 꼴로 쓴 문장 (오늘은 2026-11-18 — 2026 은 허용 값)
    When: 대조하면
    Then: 사유 없음
    """
    assert check_numbers(_draft(sentence), _research(fact), ALLOWED) == []


def test_percent_is_not_read_as_a_date() -> None:
    """「3.25%」는 3월 25일로 읽지 않는다 — 리서치에 3 과 25 가 따로 있어도 금리 3.25 는 근거가 없다.

    Given: 3월 25일 사실만 있는 리서치, 금리 3.25% 를 쓴 문장
    When: 대조하면
    Then: 「3.25」가 근거 없음
    """
    reasons = check_numbers(_draft("금리는 3.25%예요."), _research("발표일은 3월 25일이다"), ALLOWED)

    assert len(reasons) == 1
    assert "「3.25」" in reasons[0]


@pytest.mark.parametrize(
    ("sentence", "flagged"),
    [
        ("신청은 3단계로 끝나요.", None),
        ("확인할 것은 2가지예요.", None),
        ("자격 요건은 12단계로 나뉘어요.", "12"),
        ("결과는 3개월 뒤에 나와요.", "3"),
    ],
    ids=["steps", "kinds", "over_counter_max", "months_is_not_a_counter"],
)
def test_small_counters_are_structure_not_facts(sentence: str, flagged: str | None) -> None:
    """경계: 10 이하의 셈말(단계 · 가지 …)은 글의 구성이라 대조하지 않는다 — 10 을 넘거나 「개월」이면 사실이다.

    Given: 아무 숫자도 없는 리서치와 셈말 · 기간이 든 문장
    When: 대조하면
    Then: 셈말은 통과, 12단계(오늘의 연 · 월 2026 · 11 과 겹치지 않는 값)와 3개월은 근거 없음
    """
    reasons = check_numbers(_draft(sentence), _research("관련 사실"), ALLOWED)

    if flagged is None:
        assert reasons == []
    else:
        assert len(reasons) == 1
        assert f"「{flagged}」" in reasons[0]


def test_today_and_keyword_numbers_are_allowed() -> None:
    """오늘의 연 · 월(「2026년 11월 기준」)과 키워드 · 검색 의도의 숫자는 리서치에 없어도 된다 — 다른 해는 아니다.

    Given: 오늘 2026-11-18, 검색 의도에 「4대보험」, 숫자 없는 리서치
    When: 「2026년 11월 기준」 · 「4대보험」 · 「2025년」이 든 글을 대조하면
    Then: 2025 만 근거 없음
    """
    allowed = allowed_values(TODAY, ["4대보험 계산 방법"])
    draft = _draft("2026년 11월 기준으로 정리했어요.", "4대보험 요율이에요.", "2025년과 비교해요.")

    reasons = check_numbers(draft, _research("요율은 고용노동부가 고시한다"), allowed)

    assert len(reasons) == 1
    assert "「2025」" in reasons[0]


def test_today_day_is_not_allowed() -> None:
    """기준일은 월까지만 쓴다 — 오늘의 일(日)은 리서치 없이 쓸 수 있는 값이 아니다 (D134).

    Given: 오늘 2026-11-18, 숫자 없는 리서치
    When: 「2026년 11월 18일 기준」이 든 글을 대조하면
    Then: 18 만 근거 없음 — 연 · 월은 통과
    """
    draft = _draft("2026년 11월 18일 기준으로 정리했어요.")

    reasons = check_numbers(draft, _research("요율은 고용노동부가 고시한다"), ALLOWED)

    assert len(reasons) == 1
    assert "「18」" in reasons[0]


def test_title_candidates_and_summary_are_checked_too() -> None:
    """사람이 고를 수 있는 제목 후보 · 알림 요약의 숫자도 근거가 있어야 한다.

    Given: 본문은 근거 있는 숫자뿐이고, 제목 후보 2 와 요약에 리서치에 없는 숫자
    When: 대조하면
    Then: 사유 2개 — 제목 후보 2 와 요약
    """
    draft = _draft(
        "최대 50만 원이에요.",
        title_candidates=["근로장려금 정리", "근로장려금 최대 300만 원"],
        summary="지원은 7일 안에 들어와요.",
    )

    reasons = check_numbers(draft, _research("최대 지급액은 50만 원"), ALLOWED)

    assert len(reasons) == 2
    assert "제목 후보 2" in reasons[0]
    assert "요약" in reasons[1]


def test_thumbnail_lines_are_checked_too() -> None:
    """대표 이미지에 크게 들어가는 썸네일 문구의 숫자도 근거가 있어야 한다 (D127).

    Given: 본문은 근거 있는 숫자뿐이고, 썸네일 둘째 줄에 리서치에 없는 숫자
    When: 대조하면
    Then: 사유 1개 — 썸네일 문구
    """
    draft = _draft("최대 50만 원이에요.", thumbnail_lines=["근로장려금", "최대 300만 원"])

    reasons = check_numbers(draft, _research("최대 지급액은 50만 원"), ALLOWED)

    assert len(reasons) == 1
    assert "썸네일 문구" in reasons[0]


def test_number_idiom_is_not_a_fact_but_other_numbers_still_are() -> None:
    """숫자가 든 관용 표현(「13월의 월급」)은 띄어쓰기와 상관없이 대조하지 않는다 — 같은 숫자의 다른 문장은 대조한다.

    Given: 13 이 없는 리서치, 태그 「13월의월급」 · 제목 후보 「13월의 월급 미리 계산」 · 문단 「13일부터 열려요」
    When: 대조하면
    Then: 문단의 13 만 근거 없음
    """
    draft = _draft("13일부터 열려요.", title_candidates=["13월의 월급 미리 계산"], tags=["13월의월급"])

    reasons = check_numbers(draft, _research("미리보기는 국세청 홈택스에서 연다"), ALLOWED)

    assert len(reasons) == 1
    assert "블록 0(paragraph)" in reasons[0]


def test_conflict_numbers_are_known_but_unverified_ones_are_not() -> None:
    """출처끼리 다른 내용(conflicts)의 숫자는 바로잡는 문장에 쓸 수 있다 — 확인 못 한 것(unverified)의 숫자는 안 된다.

    Given: conflicts 에 「일부 기사는 13일 개통」, unverified 에 「15일까지 연장 검토」가 든 리서치
    When: 13 · 15 를 쓴 문장을 대조하면
    Then: 15 만 근거 없음
    """
    research = _research("국세청은 18일 개통을 안내했다").model_copy(
        update={
            "conflicts": ["일부 기사는 13일 개통, 국세청 카드뉴스는 18일 — 국세청 쪽이 공식"],
            "unverified": ["신청을 15일까지 연장하는 것을 검토 중이라는 보도"],
        }
    )
    draft = _draft("일부 기사에는 13일부터라고 나오지만 국세청 안내는 18일이에요.", "15일까지 늘어날 수 있어요.")

    reasons = check_numbers(draft, research, ALLOWED)

    assert len(reasons) == 1
    assert "「15」" in reasons[0]


def test_text_without_numbers_passes() -> None:
    """경계: 숫자가 없는 글은 통과 — 리서치 사실이 비어 있어도.

    Given: 사실이 없는 리서치와 숫자 없는 글
    When: 대조하면
    Then: 사유 없음
    """
    research = Research(queries=[], sources=[], facts=[], reader_questions=[], conflicts=[], unverified=[])

    assert check_numbers(_draft("자격을 먼저 확인하세요."), research, ALLOWED) == []
