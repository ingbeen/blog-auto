from collections.abc import Sequence

from blog_auto.gates.location import block_location
from blog_auto.models import Block, ParagraphBlock, TableBlock
from blog_auto.text import reader_lines

QUOTE_CHARS = 20
CELL_LIMIT_COLUMNS = 3


def table_cell_limit(columns: int, chars_max: int) -> int:
    if columns < 1:
        raise ValueError(f"표의 열 수는 1 이상이어야 합니다 (받은 값: {columns})")
    return chars_max * CELL_LIMIT_COLUMNS // columns


def readability_notes(
    blocks: Sequence[Block], *, line_chars_max: int, block_lines_max: int, table_cell_chars_max: int
) -> list[str]:
    notes = []
    for index, block in enumerate(blocks):
        if isinstance(block, TableBlock) and block.headers:
            notes += _table_notes(blocks, index, block, table_cell_chars_max)
            continue
        if not isinstance(block, ParagraphBlock):
            continue
        lines = block.text_lines()
        where = block_location(blocks, index)
        if len(lines) > block_lines_max:
            notes.append(
                f"[가독성] {where}: {len(lines)}줄 — 상한 {block_lines_max}줄을 넘어 화면에서 덩어리가 큽니다 "
                f"「{lines[0][:QUOTE_CHARS]}…」"
            )
        for line in lines:
            if len(line) > line_chars_max:
                notes.append(
                    f"[가독성] {where}: 한 줄이 {len(line)}자 — 상한 {line_chars_max}자(모바일 두 줄)를 넘습니다: "
                    f"「{line[:QUOTE_CHARS]}…」"
                )
    return notes


def _table_notes(blocks: Sequence[Block], index: int, block: TableBlock, chars_max: int) -> list[str]:
    limit = table_cell_limit(len(block.headers), chars_max)
    over = [
        line for row in [block.headers, *block.rows] for cell in row for line in reader_lines(cell) if len(line) > limit
    ]
    if not over:
        return []
    longest = max(over, key=len)
    where = block_location(blocks, index)
    return [
        f"[가독성] {where} 표: 칸 {len(over)}곳이 모바일 한 줄({limit}자)을 넘습니다 — "
        f"가장 긴 칸 「{longest[:QUOTE_CHARS]}…」 {len(longest)}자"
    ]
