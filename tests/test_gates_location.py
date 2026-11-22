"""사람에게 알리는 위치 — 블록 번호 대신 바로 앞 소제목 (D116)."""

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
    """블록 위치는 그 앞의 가장 가까운 소제목 — 첫 소제목 앞(스티커 포함)은 도입부.

    Given: 도입 문단 · 스티커 · 소제목 둘과 그 아래 문단들
    When: 각 블록의 위치를 물으면
    Then: 첫 소제목 앞은 「도입부」, 그 뒤는 가장 가까운 앞 소제목 「…」 아래
    """
    assert block_location(BLOCKS, index) == expected


def test_heading_itself_is_named_without_below() -> None:
    """소제목 블록 자체는 「아래」를 붙이지 않고 그 소제목으로 알린다.

    Given: 소제목 블록의 번호
    When: 위치를 물으면
    Then: 「소제목 「둘째 소제목」」
    """
    assert block_location(BLOCKS, 4) == "소제목 「둘째 소제목」"


@pytest.mark.parametrize("index", [len(BLOCKS), -2])
def test_index_outside_the_post_is_shown_as_is(index: int) -> None:
    """경계: AI 검증이 글에 없는 번호를 내면 번호를 그대로 보여 사람이 판단한다.

    Given: 마지막 블록 다음 번호 · 음수 번호
    When: 위치를 물으면
    Then: 「블록 N(글에 없는 번호)」
    """
    assert block_location(BLOCKS, index) == f"블록 {index}(글에 없는 번호)"
