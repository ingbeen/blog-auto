from typing import Any

import pytest

from blog_auto.gates.readability import readability_notes, table_cell_limit
from blog_auto.models import DisclaimerBlock, HeadingBlock, ListBlock, ParagraphBlock, TableBlock


def _p(text: str) -> ParagraphBlock:
    return ParagraphBlock(type="paragraph", text=text, align="left", source_ids=[], emphasis=[])


def test_line_over_limit_is_noted_with_heading_length_and_quote() -> None:
    blocks: list[Any] = [HeadingBlock(type="heading", text="신청"), _p("가" * 10), _p("나" * 11)]

    notes = readability_notes(blocks, line_chars_max=10, block_lines_max=5, table_cell_chars_max=8)

    assert len(notes) == 1
    assert notes[0].startswith("[가독성] 소제목 「신청」 아래: 한 줄이 11자")
    assert "「나" in notes[0]


def test_block_with_too_many_lines_is_noted_with_its_first_line() -> None:
    blocks: list[Any] = [_p("가\n나"), _p("다라\n나\n다")]

    notes = readability_notes(blocks, line_chars_max=50, block_lines_max=2, table_cell_chars_max=8)

    assert [note.split(":")[0] for note in notes] == ["[가독성] 도입부"]
    assert "「다라…」" in notes[0]


def test_only_paragraph_blocks_are_checked() -> None:
    blocks: list[Any] = [
        _p("짧은 문단"),
        ListBlock(type="list", items=["다" * 80], ordered=False, source_ids=[]),
        DisclaimerBlock(type="disclaimer", text="라" * 120),
    ]

    assert readability_notes(blocks, line_chars_max=50, block_lines_max=5, table_cell_chars_max=8) == []


def _table(headers: list[str], *rows: list[str]) -> TableBlock:
    return TableBlock(type="table", headers=headers, rows=list(rows), caption=None, source_ids=[])


def _notes(blocks: list[Any]) -> list[str]:
    return readability_notes(blocks, line_chars_max=50, block_lines_max=5, table_cell_chars_max=8)


@pytest.mark.parametrize(
    ("columns", "length", "noted"),
    [(3, 8, False), (3, 9, True), (2, 12, False), (2, 13, True)],
    ids=["3col_at_limit", "3col_over", "2col_at_limit", "2col_over"],
)
def test_table_cell_over_one_mobile_line_is_noted(columns: int, length: int, noted: bool) -> None:
    headers = [f"머리{number}" for number in range(columns)]
    row = ["가" * length] + ["값"] * (columns - 1)

    notes = _notes([_p("앞"), _table(headers, row), _p("뒤")])

    assert len(notes) == int(noted)
    if noted:
        assert f"모바일 한 줄({8 * 3 // columns}자)" in notes[0]


def test_one_note_per_table_counting_header_cells() -> None:
    table = _table(["가" * 9, "b", "c"], ["나" * 9, "x", "y"], ["다" * 11, "라" * 8 + "\n" + "마" * 8, "z"])

    notes = _notes([HeadingBlock(type="heading", text="금액"), _p("앞"), table, _p("뒤")])

    assert len(notes) == 1
    assert notes[0].startswith("[가독성] 소제목 「금액」 아래 표: 칸 3곳")
    assert notes[0].endswith("11자")


def test_table_cell_limit_needs_a_column() -> None:
    with pytest.raises(ValueError, match="열 수"):
        table_cell_limit(0, 8)
