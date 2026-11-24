from collections.abc import Sequence

from blog_auto.models import Block, HeadingBlock

INTRO = "도입부"


def block_location(blocks: Sequence[Block], index: int) -> str:
    if not 0 <= index < len(blocks):
        return f"블록 {index}(글에 없는 번호)"
    block = blocks[index]
    if isinstance(block, HeadingBlock):
        return f"소제목 「{block.text}」"
    for earlier in reversed(blocks[:index]):
        if isinstance(earlier, HeadingBlock):
            return f"소제목 「{earlier.text}」 아래"
    return INTRO
