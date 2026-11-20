"""가독성 — 문단 블록의 줄 · 블록 길이가 상한을 넘으면 사람이 볼 알림 (D37 · D56).

재작성 사유가 아니라 알림이다 — 넘을 때마다 재작성 · 재검증이 붙으면 사용 한도를 크게 쓴다. 상한은 설정
(`[writer] line_chars_max` · `block_lines_max`)이고, 작성 프롬프트가 같은 값을 받는다.
"""

from collections.abc import Sequence

from blog_auto.gates.location import block_location
from blog_auto.models import Block, ParagraphBlock

QUOTE_CHARS = 20


def readability_notes(blocks: Sequence[Block], *, line_chars_max: int, block_lines_max: int) -> list[str]:
    notes = []
    for index, block in enumerate(blocks):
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
