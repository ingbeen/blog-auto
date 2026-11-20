"""사람에게 알리는 글 속 위치 — 블록 번호 대신 바로 앞 소제목으로 적는다 (D116).

블록 번호는 0부터 세고 스티커 · 표 · 소제목도 한 칸이라 에디터 화면의 위치와 맞지 않는다.
재작성 AI 에게 넘기는 사유는 블록 번호 그대로 둔다 — 그 AI 는 번호로 고칠 자리를 찾는다.
"""

from collections.abc import Sequence

from blog_auto.models import Block, HeadingBlock

INTRO = "도입부"


def block_location(blocks: Sequence[Block], index: int) -> str:
    if not 0 <= index < len(blocks):
        # AI 검증이 글에 없는 번호를 낼 수 있음 → 번호를 그대로 보여 사람이 판단
        return f"블록 {index}(글에 없는 번호)"
    block = blocks[index]
    if isinstance(block, HeadingBlock):
        return f"소제목 「{block.text}」"
    for earlier in reversed(blocks[:index]):
        if isinstance(earlier, HeadingBlock):
            return f"소제목 「{earlier.text}」 아래"
    return INTRO
