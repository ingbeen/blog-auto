from blog_auto.gates.keyword import check_keyword
from blog_auto.models import Block, HeadingBlock, ParagraphBlock


def _p(text: str) -> ParagraphBlock:
    return ParagraphBlock(type="paragraph", text=text, align="left", source_ids=[], emphasis=[])


def _h(text: str = "신청 방법") -> HeadingBlock:
    return HeadingBlock(type="heading", text=text)


def _check(blocks: list[Block], keyword: str = "근로장려금") -> list[str]:
    return check_keyword(blocks, keyword, count_min=3, count_max=5)


def test_keyword_used_three_times_with_one_in_the_intro_passes() -> None:
    blocks: list[Block] = [
        _p("근로장려금 신청 시기예요."),
        _h("근로장려금 대상"),
        _p("정리하면 근로장려금은 5월이에요."),
    ]

    assert _check(blocks) == []


def test_keyword_used_fewer_than_the_minimum_is_a_reason_with_the_count() -> None:
    blocks: list[Block] = [_p("근로장려금 신청 시기예요."), _h(), _p("정리하면 근로장려금은 5월이에요.")]

    reasons = _check(blocks)

    assert len(reasons) == 1
    assert "2번" in reasons[0]


def test_keyword_never_used_gives_both_the_count_and_the_intro_reason() -> None:
    reasons = _check([_p("일하는 가구를 돕는 제도예요."), _h(), _p("5월에 신청해요.")])

    assert len(reasons) == 2


def test_keyword_count_ignores_spacing_and_letter_case() -> None:
    blocks: list[Block] = [_p("isa 계좌를 처음 연다면"), _h("ISA 한도"), _p("Isa 는 3년 의무 기간이 있어요.")]
    spaced: list[Block] = [
        _p("종합소득세 중간예납 대상"),
        _h("종합소득세 중간예납 기한"),
        _p("종합 소득세중간예납 정리"),
    ]

    assert _check(blocks, "ISA") == []
    assert _check(spaced, "종합소득세중간예납") == []


def test_keyword_only_after_the_first_heading_is_an_intro_reason() -> None:
    blocks: list[Block] = [_p("인사드려요."), _p("5월 신청이에요."), _h("근로장려금 대상"), _p("근로장려금 근로장려금")]

    reasons = _check(blocks)

    assert len(reasons) == 1
    assert "도입" in reasons[0]
    assert "블록 0 ~ 1" in reasons[0]


def test_without_headings_the_first_paragraph_is_the_intro() -> None:
    later_only: list[Block] = [_p("5월 신청이에요."), _p("근로장려금 대상"), _p("근로장려금 근로장려금")]
    first_too: list[Block] = [_p("근로장려금 신청이에요."), _p("근로장려금 대상"), _p("근로장려금 정리")]

    assert any("도입" in reason for reason in _check(later_only))
    assert _check(first_too) == []


def test_keyword_over_the_maximum_is_not_a_reason() -> None:
    blocks: list[Block] = [_p("근로장려금 " * 4), _h("근로장려금"), _p("근로장려금 " * 4)]

    assert _check(blocks) == []


def test_keyword_without_letters_or_digits_is_not_counted() -> None:
    assert _check([_p("문단")], keyword="!!") == []
