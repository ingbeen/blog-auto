from typing import Any

import pytest

from blog_auto.gates.location import INTRO, block_location
from blog_auto.models import HeadingBlock, ParagraphBlock, StickerBlock


def _p(text: str) -> ParagraphBlock:
    return ParagraphBlock(type="paragraph", text=text, align="left", source_ids=[], emphasis=[])


def _h(text: str) -> HeadingBlock:
    return HeadingBlock(type="heading", text=text)


BLOCKS: list[Any] = [
    _p("도입 문단"),
    StickerBlock(type="sticker", emotion="반가움"),
    _h("첫 소제목"),
    _p("첫 절 문단"),
    _h("둘째 소제목"),
    _p("둘째 절 문단 하나"),
    _p("둘째 절 문단 둘"),
]


@pytest.mark.parametrize(
    ("index", "expected"),
    [
        (0, INTRO),
        (1, INTRO),
        (3, "소제목 「첫 소제목」 아래"),
        (6, "소제목 「둘째 소제목」 아래"),
    ],
)
def test_block_is_located_by_the_nearest_heading_before_it(index: int, expected: str) -> None:
    assert block_location(BLOCKS, index) == expected


def test_heading_itself_is_named_without_below() -> None:
    assert block_location(BLOCKS, 4) == "소제목 「둘째 소제목」"


@pytest.mark.parametrize("index", [len(BLOCKS), -2])
def test_index_outside_the_post_is_shown_as_is(index: int) -> None:
    assert block_location(BLOCKS, index) == f"블록 {index}(글에 없는 번호)"
