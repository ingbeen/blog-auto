"""본문 강조 고르기 — 규칙에 맞는 조각만 남기고 나머지는 사유와 함께 버린다 (D125).

기대값은 D125 에서 온다: 그 문단의 한 줄 안에 그대로 있는 조각만, 굵게는 글당 5곳 · 강조색은 2곳(25자 이내),
한 문단에 하나, 상한을 넘으면 글 순서대로 앞의 것을 남긴다. 본문 글자는 바꾸지 않는다.
"""

import pytest

from blog_auto.models import Block, Emphasis, HeadingBlock, ParagraphBlock
from blog_auto.writer.emphasis import EmphasisLimits, accept_emphasis

LIMITS = EmphasisLimits(bold_max=5, accent_max=2, accent_chars_max=25)


def _p(text: str, *marks: tuple[str, str]) -> ParagraphBlock:
    return ParagraphBlock.model_validate(
        {
            "type": "paragraph",
            "text": text,
            "align": "left",
            "source_ids": [],
            "emphasis": [{"text": phrase, "style": style} for phrase, style in marks],
        }
    )


def _kept(blocks: list[Block]) -> list[tuple[int, str, str]]:
    return [
        (index, item.text, item.style)
        for index, block in enumerate(blocks)
        if isinstance(block, ParagraphBlock)
        for item in block.emphasis
    ]


def test_phrase_inside_one_line_is_kept_with_spaces_tidied() -> None:
    """한 줄 안에 그대로 있는 조각은 남는다 — 겹친 공백은 줄 정리(text_lines)와 같게 하나로.

    Given: 두 줄 문단, 첫 줄의 「5월  1일부터」(공백 둘)를 굵게
    When: 고르면
    Then: 「5월 1일부터」 굵게가 남고 버린 것은 없다
    """
    blocks, dropped = accept_emphasis(
        [_p("신청은 5월 1일부터예요.\n늦으면 못 받아요.", ("5월  1일부터", "bold"))], LIMITS
    )

    assert _kept(blocks) == [(0, "5월 1일부터", "bold")]
    assert dropped == []


@pytest.mark.parametrize(
    "phrase", ["5월 2일부터", "1일부터예요. 늦으면", ""], ids=["not_in_text", "across_lines", "empty"]
)
def test_phrase_not_inside_one_line_is_dropped(phrase: str) -> None:
    """본문에 없거나 줄을 넘는 조각 · 빈 조각은 버린다 — 재작성하지 않고 사유만 남긴다.

    Given: 두 줄 문단과 맞지 않는 조각 하나
    When: 고르면
    Then: 남은 강조 없음, 사유 1개
    """
    blocks, dropped = accept_emphasis([_p("신청은 5월 1일부터예요.\n늦으면 못 받아요.", (phrase, "bold"))], LIMITS)

    assert _kept(blocks) == []
    assert len(dropped) == 1


@pytest.mark.parametrize(("length", "kept"), [(25, True), (26, False)])
def test_accent_is_at_most_the_char_limit(length: int, kept: bool) -> None:
    """경계: 강조색 조각은 상한(25자)과 같은 길이까지 — 넘으면 버린다.

    Given: 26자 줄에서 25자 · 26자 조각을 강조색으로
    When: 고르면
    Then: 25자는 남고 26자는 「25자까지」 사유로 버린다
    """
    blocks, dropped = accept_emphasis([_p("가" * 26, ("가" * length, "accent"))], LIMITS)

    assert bool(_kept(blocks)) is kept
    assert (dropped == []) is kept
    if not kept:
        assert "25자까지" in dropped[0]


def test_caps_keep_the_first_ones_in_reading_order() -> None:
    """글 전체 상한을 넘으면 글 순서대로 앞의 것을 남긴다 — 굵게 5곳 · 강조색 2곳.

    Given: 굵게 6곳 · 강조색 3곳인 문단 9개
    When: 고르면
    Then: 굵게는 앞 5곳 · 강조색은 앞 2곳이 남고, 버린 것 2개
    """
    bolds = [_p(f"굵게 {number}", (f"굵게 {number}", "bold")) for number in range(6)]
    accents = [_p(f"색 {number}", (f"색 {number}", "accent")) for number in range(3)]

    blocks, dropped = accept_emphasis([*bolds, *accents], LIMITS)

    kept = _kept(blocks)
    assert [text for _, text, style in kept if style == "bold"] == [f"굵게 {number}" for number in range(5)]
    assert [text for _, text, style in kept if style == "accent"] == ["색 0", "색 1"]
    assert len(dropped) == 2


def test_only_one_phrase_per_paragraph() -> None:
    """한 문단에는 조각 하나 — 둘째부터 버린다.

    Given: 조각 두 개를 표시한 문단
    When: 고르면
    Then: 첫 조각만 남고 「한 문단에 하나만」
    """
    blocks, dropped = accept_emphasis(
        [_p("기한은 30일, 금액은 50만 원", ("30일", "bold"), ("50만 원", "bold"))], LIMITS
    )

    assert _kept(blocks) == [(0, "30일", "bold")]
    assert "한 문단에 하나만" in dropped[0]


def test_text_and_other_blocks_stay_the_same() -> None:
    """강조를 골라도 본문 글자와 다른 블록은 그대로다 — 검사 · 저장 전 대조가 바뀌지 않게.

    Given: 소제목 · 강조 있는 문단 · 강조 없는 문단
    When: 고르면
    Then: 블록마다 독자가 읽는 글자가 같고, 소제목 · 강조 없는 문단은 같은 블록
    """
    original: list[Block] = [HeadingBlock(type="heading", text="기한"), _p("30일까지", ("30일", "bold")), _p("끝")]

    blocks, _ = accept_emphasis(original, LIMITS)

    assert [block.text_lines() for block in blocks] == [block.text_lines() for block in original]
    assert blocks[0] == original[0]
    assert blocks[2] == original[2]
    assert isinstance(blocks[1], ParagraphBlock) and blocks[1].emphasis == [Emphasis(text="30일", style="bold")]
