from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from blog_auto.gates.numbers import allowed_values, card_numbers_outside_body, flag_numbers
from blog_auto.models import Fact, HeadingBlock, ImageBlock, ParagraphBlock, PostDraft, Research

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
    assert check_numbers(_draft(sentence), _research(fact), ALLOWED) == []


def test_percent_is_not_read_as_a_date() -> None:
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
    reasons = check_numbers(_draft(sentence), _research("관련 사실"), ALLOWED)

    if flagged is None:
        assert reasons == []
    else:
        assert len(reasons) == 1
        assert f"「{flagged}」" in reasons[0]


def test_today_and_keyword_numbers_are_allowed() -> None:
    allowed = allowed_values(TODAY, ["4대보험 계산 방법"])
    draft = _draft("2026년 11월 기준으로 정리했어요.", "4대보험 요율이에요.", "2025년과 비교해요.")

    reasons = check_numbers(draft, _research("요율은 고용노동부가 고시한다"), allowed)

    assert len(reasons) == 1
    assert "「2025」" in reasons[0]


def test_today_day_is_not_allowed() -> None:
    draft = _draft("2026년 11월 18일 기준으로 정리했어요.")

    reasons = check_numbers(draft, _research("요율은 고용노동부가 고시한다"), ALLOWED)

    assert len(reasons) == 1
    assert "「18」" in reasons[0]


def test_title_candidates_and_summary_are_checked_too() -> None:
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
    draft = _draft("최대 50만 원이에요.", thumbnail_lines=["근로장려금", "최대 300만 원"])

    reasons = check_numbers(draft, _research("최대 지급액은 50만 원"), ALLOWED)

    assert len(reasons) == 1
    assert "썸네일 문구" in reasons[0]


def test_number_idiom_is_not_a_fact_but_other_numbers_still_are() -> None:
    draft = _draft("13일부터 열려요.", title_candidates=["13월의 월급 미리 계산"], tags=["13월의월급"])

    reasons = check_numbers(draft, _research("미리보기는 국세청 홈택스에서 연다"), ALLOWED)

    assert len(reasons) == 1
    assert "블록 0(paragraph)" in reasons[0]


def test_conflict_numbers_are_known_but_unverified_ones_are_not() -> None:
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
    research = Research(queries=[], sources=[], facts=[], reader_questions=[], conflicts=[], unverified=[])

    assert check_numbers(_draft("자격을 먼저 확인하세요."), research, ALLOWED) == []


def _with_card(draft: PostDraft, *lines: str) -> PostDraft:
    card = ImageBlock(type="image", kind="summary", spec="\n".join(lines), alt="요약", caption=None)
    return draft.model_copy(update={"blocks": [*draft.blocks, card]})


def test_card_number_missing_from_research_is_flagged_with_the_card_named() -> None:
    draft = _with_card(_draft("최대 330만 원까지 받아요."), "한눈에 정리", "최대 500만 원")

    flags = flag_numbers(draft, _research("최대 330만 원"), ALLOWED)

    assert [(flag.text, flag.where) for flag in flags] == [("500만", "블록 1(요약 카드)")]


def test_card_number_also_in_the_body_passes() -> None:
    draft = _with_card(_draft("최대 330만 원까지 받아요."), "한눈에 정리", "최대 330만 원")

    assert card_numbers_outside_body(draft, ALLOWED) == []


def test_card_number_missing_from_the_body_is_refused() -> None:
    draft = _with_card(_draft("최대 330만 원까지 받아요."), "한눈에 정리", "5월 31일까지 신청")

    reasons = card_numbers_outside_body(draft, ALLOWED)

    assert len(reasons) == 2
    assert all("본문 글에 없습니다" in reason for reason in reasons)


def test_card_may_carry_the_current_year_without_the_body_saying_it() -> None:
    draft = _with_card(_draft("최대 330만 원까지 받아요."), "2026년 정리", "최대 330만 원")

    assert card_numbers_outside_body(draft, ALLOWED) == []
