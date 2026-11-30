from collections.abc import Sequence

from blog_auto.models import Block, HeadingBlock, ParagraphBlock
from blog_auto.text import compact


def check_keyword(blocks: Sequence[Block], keyword: str, *, count_min: int, count_max: int) -> list[str]:
    target = compact(keyword)
    if not target:
        return []
    reasons = []
    count = _count(blocks, target)
    if count < count_min:
        reasons.append(
            f"키워드 「{keyword}」가 본문에 {count}번입니다 — 도입 1번 · 소제목이나 핵심 문장 1 ~ 3번 · 마무리 1번으로 "
            f"{count_min} ~ {count_max}번 자연스럽게 넣으세요 (띄어쓰기는 세지 않습니다)"
        )
    first, last = _intro(blocks)
    if last >= first and _count(blocks[first : last + 1], target) == 0:
        reasons.append(
            f"키워드 「{keyword}」가 도입(블록 {first} ~ {last}, 첫 소제목 앞)에 없습니다"
            " — 이 글에서 얻을 것을 말하는 도입 문장에 넣으세요"
        )
    return reasons


def _count(blocks: Sequence[Block], target: str) -> int:
    return sum(compact(line).count(target) for block in blocks for line in block.text_lines())


def _intro(blocks: Sequence[Block]) -> tuple[int, int]:
    heading = next((index for index, block in enumerate(blocks) if isinstance(block, HeadingBlock)), None)
    if heading is not None:
        return 0, heading - 1
    paragraph = next((index for index, block in enumerate(blocks) if isinstance(block, ParagraphBlock)), None)
    return (0, -1) if paragraph is None else (paragraph, paragraph)
