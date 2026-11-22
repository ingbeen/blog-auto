"""가독성 — 문단 블록의 줄 · 블록 길이, 표 칸 글자 수가 상한을 넘으면 알림 (D37 · D121). 재작성 사유가 아니다.
위치는 앞 소제목 (D116)."""

from typing import Any

import pytest

from blog_auto.gates.readability import readability_notes, table_cell_limit
from blog_auto.models import DisclaimerBlock, HeadingBlock, ListBlock, ParagraphBlock, TableBlock


def _p(text: str) -> ParagraphBlock:
    return ParagraphBlock(type="paragraph", text=text, align="left", source_ids=[], emphasis=[])


def test_line_over_limit_is_noted_with_heading_length_and_quote() -> None:
    """상한을 넘은 줄은 앞 소제목 · 글자 수 · 앞부분과 함께 알린다 — 경계: 상한과 같은 길이는 통과.

    Given: 10자 상한, 소제목 「신청」 아래에 10자 줄 문단 · 11자 줄 문단
    When: 검사하면
    Then: 11자 줄 하나만 알림, 위치는 「소제목 「신청」 아래」
    """
    blocks: list[Any] = [HeadingBlock(type="heading", text="신청"), _p("가" * 10), _p("나" * 11)]

    notes = readability_notes(blocks, line_chars_max=10, block_lines_max=5, table_cell_chars_max=8)

    assert len(notes) == 1
    assert notes[0].startswith("[가독성] 소제목 「신청」 아래: 한 줄이 11자")
    assert "「나" in notes[0]


def test_block_with_too_many_lines_is_noted_with_its_first_line() -> None:
    """줄 수가 상한을 넘은 블록은 첫 줄 앞부분과 함께 알린다 — 같은 소제목 아래 문단끼리 가려 보게.

    경계: 상한과 같은 줄 수는 통과.

    Given: 줄 수 상한 2, 소제목 없는 두 줄 블록 · 세 줄 블록(첫 줄 「다라」)
    When: 검사하면
    Then: 세 줄 블록 하나만 알림, 위치는 「도입부」, 첫 줄 인용 포함
    """
    blocks: list[Any] = [_p("가\n나"), _p("다라\n나\n다")]

    notes = readability_notes(blocks, line_chars_max=50, block_lines_max=2, table_cell_chars_max=8)

    assert [note.split(":")[0] for note in notes] == ["[가독성] 도입부"]
    assert "「다라…」" in notes[0]


def test_only_paragraph_blocks_are_checked() -> None:
    """목록 · 고지문은 보지 않는다 — 고지문은 한 덩어리 문장이 정상이다.

    Given: 상한을 넘는 긴 목록 항목과 고지문
    When: 검사하면
    Then: 알림 없음
    """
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
    """경계: 칸 글자 수가 모바일 한 줄 상한과 같으면 통과, 넘으면 알림 — 3열은 8자, 2열은 8 × 3 ÷ 2 = 12자 (D121).

    Given: 상한 8(3열 기준), 칸 하나가 length 자인 columns 열 표
    When: 검사하면
    Then: 넘을 때만 알림 하나, 그 열 수의 상한을 밝힌다
    """
    headers = [f"머리{number}" for number in range(columns)]
    row = ["가" * length] + ["값"] * (columns - 1)

    notes = _notes([_p("앞"), _table(headers, row), _p("뒤")])

    assert len(notes) == int(noted)
    if noted:
        assert f"모바일 한 줄({8 * 3 // columns}자)" in notes[0]


def test_one_note_per_table_counting_header_cells() -> None:
    """표 하나에 알림 하나로 묶고 머리행 칸도 센다 — 칸 안 줄바꿈은 줄마다 잰다.

    Given: 소제목 「금액」 아래 3열 표 — 머리행 9자 칸, 행 둘에 9자 · 11자 칸, 8자 두 줄로 나눈 칸
    When: 검사하면
    Then: 알림 하나 — 위치 「소제목 「금액」 아래 표」, 넘은 칸 3곳, 가장 긴 칸 11자
    """
    table = _table(["가" * 9, "b", "c"], ["나" * 9, "x", "y"], ["다" * 11, "라" * 8 + "\n" + "마" * 8, "z"])

    notes = _notes([HeadingBlock(type="heading", text="금액"), _p("앞"), table, _p("뒤")])

    assert len(notes) == 1
    assert notes[0].startswith("[가독성] 소제목 「금액」 아래 표: 칸 3곳")
    assert notes[0].endswith("11자")


def test_table_cell_limit_needs_a_column() -> None:
    """경계: 열이 없는 표의 칸 상한은 정할 수 없다 — 입력 오류로 멈춘다.

    Given: 열 0
    When: 칸 상한을 구하면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="열 수"):
        table_cell_limit(0, 8)
