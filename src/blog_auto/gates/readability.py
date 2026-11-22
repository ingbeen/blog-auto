"""가독성 — 문단 블록의 줄 · 블록 길이와 표 칸 글자 수가 상한을 넘으면 사람이 볼 알림 (D37 · D56 · D121).

재작성 사유가 아니라 알림이다 — 넘을 때마다 재작성 · 재검증이 붙으면 사용 한도를 크게 쓴다. 상한은 설정
(`[writer] line_chars_max` · `block_lines_max` · `table_cell_chars_max`)이고, 작성 프롬프트가 같은 값을 받는다.
"""

from collections.abc import Sequence

from blog_auto.gates.location import block_location
from blog_auto.models import Block, ParagraphBlock, TableBlock

QUOTE_CHARS = 20
# 칸 상한은 3열 표 칸(모바일 본문 335px 의 1/3)에서 잰 값 — 열이 적으면 칸이 넓어 열 수에 반비례로 늘린다 (D121)
CELL_LIMIT_COLUMNS = 3


def table_cell_limit(columns: int, chars_max: int) -> int:
    """그 표의 칸 하나가 모바일에서 한 줄로 들어가는 글자 수(근사)."""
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
    # 표 하나에 알림 하나 — 칸마다 알리면 행 수만큼 쌓인다. 칸 안 줄바꿈은 줄마다 잰다
    limit = table_cell_limit(len(block.headers), chars_max)
    over = [
        line for row in [block.headers, *block.rows] for cell in row for line in _cell_lines(cell) if len(line) > limit
    ]
    if not over:
        return []
    longest = max(over, key=len)
    where = block_location(blocks, index)
    return [
        f"[가독성] {where} 표: 칸 {len(over)}곳이 모바일 한 줄({limit}자)을 넘습니다 — "
        f"가장 긴 칸 「{longest[:QUOTE_CHARS]}…」 {len(longest)}자"
    ]


def _cell_lines(cell: str) -> list[str]:
    return [normalized for line in cell.split("\n") if (normalized := " ".join(line.split()))]
