from collections.abc import Sequence
from dataclasses import dataclass

from blog_auto.models import Block, Emphasis, ParagraphBlock
from blog_auto.text import one_line

STYLE_SUBJECTS = {"bold": "굵게는", "accent": "강조색은"}


@dataclass(frozen=True)
class EmphasisLimits:
    bold_max: int
    accent_max: int
    accent_chars_max: int


def accept_emphasis(blocks: Sequence[Block], limits: EmphasisLimits) -> tuple[list[Block], list[str]]:
    used = {"bold": 0, "accent": 0}
    caps = {"bold": limits.bold_max, "accent": limits.accent_max}
    result: list[Block] = []
    dropped: list[str] = []
    for index, block in enumerate(blocks):
        if not isinstance(block, ParagraphBlock) or not block.emphasis:
            result.append(block)
            continue
        kept: list[Emphasis] = []
        for item in block.emphasis:
            text = one_line(item.text)
            problem = _problem(text, item.style, block, has_one=bool(kept), used=used[item.style], cap=caps[item.style])
            if problem is None and item.style == "accent" and len(text) > limits.accent_chars_max:
                problem = f"강조색은 {limits.accent_chars_max}자까지"
            if problem is not None:
                dropped.append(f"블록 {index} 강조 「{item.text}」 뺌 — {problem}")
                continue
            kept.append(Emphasis(text=text, style=item.style))
            used[item.style] += 1
        result.append(block.model_copy(update={"emphasis": kept}))
    return result, dropped


def _problem(text: str, style: str, block: ParagraphBlock, *, has_one: bool, used: int, cap: int) -> str | None:
    if not text:
        return "빈 조각"
    if not any(text in line for line in block.text_lines()):
        return "그 문단의 한 줄 안에 그대로 없음"
    if has_one:
        return "한 문단에 하나만"
    if used >= cap:
        return f"{STYLE_SUBJECTS[style]} 글당 {cap}곳까지"
    return None
