"""가독성 — 문단 블록의 줄 · 블록 길이가 상한을 넘으면 알림 (D37). 재작성 사유가 아니다."""

from typing import Any

from blog_auto.gates.readability import readability_notes
from blog_auto.models import DisclaimerBlock, ListBlock, ParagraphBlock


def _p(text: str) -> ParagraphBlock:
    return ParagraphBlock(type="paragraph", text=text, align="left", source_ids=[])


def test_line_over_limit_is_noted_with_block_and_length() -> None:
    """상한을 넘은 줄은 블록 번호 · 글자 수 · 앞부분과 함께 알린다 — 경계: 상한과 같은 길이는 통과.

    Given: 10자 상한, 블록 0 은 10자 줄 · 블록 1 은 11자 줄
    When: 검사하면
    Then: 블록 1 의 줄 하나만 알림
    """
    blocks: list[Any] = [_p("가" * 10), _p("나" * 11)]

    notes = readability_notes(blocks, line_chars_max=10, block_lines_max=5)

    assert len(notes) == 1
    assert "블록 1" in notes[0] and "11자" in notes[0]


def test_block_with_too_many_lines_is_noted() -> None:
    """줄 수가 상한을 넘은 블록은 알린다 — 경계: 상한과 같은 줄 수는 통과.

    Given: 줄 수 상한 2, 두 줄 블록 · 세 줄 블록
    When: 검사하면
    Then: 세 줄 블록 하나만 알림
    """
    blocks: list[Any] = [_p("가\n나"), _p("가\n나\n다")]

    notes = readability_notes(blocks, line_chars_max=50, block_lines_max=2)

    assert [note.split(":")[0] for note in notes] == ["[가독성] 블록 1"]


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
