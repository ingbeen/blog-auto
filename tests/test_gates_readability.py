"""가독성 — 문단 블록의 줄 · 블록 길이가 상한을 넘으면 알림 (D37). 재작성 사유가 아니다. 위치는 앞 소제목 (D116)."""

from typing import Any

from blog_auto.gates.readability import readability_notes
from blog_auto.models import DisclaimerBlock, HeadingBlock, ListBlock, ParagraphBlock


def _p(text: str) -> ParagraphBlock:
    return ParagraphBlock(type="paragraph", text=text, align="left", source_ids=[], emphasis=[])


def test_line_over_limit_is_noted_with_heading_length_and_quote() -> None:
    """상한을 넘은 줄은 앞 소제목 · 글자 수 · 앞부분과 함께 알린다 — 경계: 상한과 같은 길이는 통과.

    Given: 10자 상한, 소제목 「신청」 아래에 10자 줄 문단 · 11자 줄 문단
    When: 검사하면
    Then: 11자 줄 하나만 알림, 위치는 「소제목 「신청」 아래」
    """
    blocks: list[Any] = [HeadingBlock(type="heading", text="신청"), _p("가" * 10), _p("나" * 11)]

    notes = readability_notes(blocks, line_chars_max=10, block_lines_max=5)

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

    notes = readability_notes(blocks, line_chars_max=50, block_lines_max=2)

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

    assert readability_notes(blocks, line_chars_max=50, block_lines_max=5) == []
