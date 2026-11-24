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
    blocks, dropped = accept_emphasis(
        [_p("신청은 5월 1일부터예요.\n늦으면 못 받아요.", ("5월  1일부터", "bold"))], LIMITS
    )

    assert _kept(blocks) == [(0, "5월 1일부터", "bold")]
    assert dropped == []


@pytest.mark.parametrize(
    "phrase", ["5월 2일부터", "1일부터예요. 늦으면", ""], ids=["not_in_text", "across_lines", "empty"]
)
def test_phrase_not_inside_one_line_is_dropped(phrase: str) -> None:
    blocks, dropped = accept_emphasis([_p("신청은 5월 1일부터예요.\n늦으면 못 받아요.", (phrase, "bold"))], LIMITS)

    assert _kept(blocks) == []
    assert len(dropped) == 1


@pytest.mark.parametrize(("length", "kept"), [(25, True), (26, False)])
def test_accent_is_at_most_the_char_limit(length: int, kept: bool) -> None:
    blocks, dropped = accept_emphasis([_p("가" * 26, ("가" * length, "accent"))], LIMITS)

    assert bool(_kept(blocks)) is kept
    assert (dropped == []) is kept
    if not kept:
        assert "25자까지" in dropped[0]


def test_caps_keep_the_first_ones_in_reading_order() -> None:
    bolds = [_p(f"굵게 {number}", (f"굵게 {number}", "bold")) for number in range(6)]
    accents = [_p(f"색 {number}", (f"색 {number}", "accent")) for number in range(3)]

    blocks, dropped = accept_emphasis([*bolds, *accents], LIMITS)

    kept = _kept(blocks)
    assert [text for _, text, style in kept if style == "bold"] == [f"굵게 {number}" for number in range(5)]
    assert [text for _, text, style in kept if style == "accent"] == ["색 0", "색 1"]
    assert len(dropped) == 2


def test_only_one_phrase_per_paragraph() -> None:
    blocks, dropped = accept_emphasis(
        [_p("기한은 30일, 금액은 50만 원", ("30일", "bold"), ("50만 원", "bold"))], LIMITS
    )

    assert _kept(blocks) == [(0, "30일", "bold")]
    assert "한 문단에 하나만" in dropped[0]


def test_text_and_other_blocks_stay_the_same() -> None:
    original: list[Block] = [HeadingBlock(type="heading", text="기한"), _p("30일까지", ("30일", "bold")), _p("끝")]

    blocks, _ = accept_emphasis(original, LIMITS)

    assert [block.text_lines() for block in blocks] == [block.text_lines() for block in original]
    assert blocks[0] == original[0]
    assert blocks[2] == original[2]
    assert isinstance(blocks[1], ParagraphBlock) and blocks[1].emphasis == [Emphasis(text="30일", style="bold")]
