"""글 모양 검사 — 블록 순서 · 빈 블록 · 표 · 고지문 · 일러스트 개수 · 차트 데이터 · 스티커 · 본문 길이 (DESIGN §7.3)."""

from collections.abc import Collection, Sequence

from blog_auto.config import Topic
from blog_auto.models import (
    Block,
    DisclaimerBlock,
    DividerBlock,
    HeadingBlock,
    ImageBlock,
    ListBlock,
    ParagraphBlock,
    PostDraft,
    QuoteBlock,
    StickerBlock,
    TableBlock,
)


def body_length(draft: PostDraft) -> int:
    # 표 · 이미지 제외, 공백 포함
    return sum(
        len(line)
        for block in draft.blocks
        if not isinstance(block, TableBlock | ImageBlock)
        for line in block.text_lines()
    )


def check_structure(
    draft: PostDraft,
    *,
    fmt: Topic,
    illustration_max: int,
    chart_series: Collection[str],
    sticker_emotions: Collection[str],
    length_min: int,
    length_max: int,
) -> list[str]:
    reasons = check_block_order(draft.blocks)
    reasons += _empty_blocks(draft.blocks)
    if fmt == "finance" and not (draft.blocks and isinstance(draft.blocks[-1], DisclaimerBlock)):
        reasons.append("재테크(finance) 글은 마지막 블록이 고지문(disclaimer)이어야 합니다")
    illustrations = sum(isinstance(block, ImageBlock) and block.kind == "illustration" for block in draft.blocks)
    if illustrations > illustration_max:
        reasons.append(f"일러스트가 {illustrations}개입니다 — 최대 {illustration_max}개")
    for index, block in enumerate(draft.blocks):
        if isinstance(block, ImageBlock) and block.kind == "chart" and block.spec not in chart_series:
            reasons.append(
                f"블록 {index}: 차트의 series_id 「{block.spec}」는 쓸 수 있는 차트 데이터에 없습니다"
                " → 빼거나 목록의 id 를 쓰세요"
            )
        if isinstance(block, StickerBlock) and block.emotion not in sticker_emotions:
            reasons.append(f"블록 {index}: 스티커 감정 「{block.emotion}」는 쓸 수 없습니다 → 스티커를 빼세요")
    length = body_length(draft)
    if not length_min <= length <= length_max:
        reasons.append(f"본문이 {length}자입니다 — {length_min} ~ {length_max}자로 맞추세요 (표 · 이미지 제외)")
    return reasons


def check_block_order(blocks: Sequence[Block]) -> list[str]:
    """에디터로 옮길 때 시험한 모양만 허용한다 (`agent/prompts/write.md` 「블록을 놓는 순서」, poc/editor_notes.md)."""
    reasons = []
    if blocks and not isinstance(blocks[0], ParagraphBlock):
        reasons.append(f"블록 0({blocks[0].type}): 첫 블록은 문단(paragraph)이어야 합니다")
    for index, block in enumerate(blocks):
        before = blocks[index - 1] if index > 0 else None
        after = blocks[index + 1] if index + 1 < len(blocks) else None
        where = f"블록 {index}({block.type})"
        if isinstance(block, ListBlock | QuoteBlock | TableBlock) and not _left_paragraph(after):
            reasons.append(f"{where} 바로 뒤는 왼쪽 정렬 문단이어야 합니다 — 읽는 법이나 눈여겨볼 점을 한두 문장으로")
        if isinstance(block, DividerBlock):
            if not _left_paragraph(before):
                reasons.append(f"{where}: 구분선은 왼쪽 정렬 문단 바로 뒤에만 둡니다")
            if not (_left_paragraph(after) or isinstance(after, HeadingBlock)):
                reasons.append(f"{where}: 구분선 바로 뒤는 왼쪽 정렬 문단이나 소제목이어야 합니다")
        is_picture = isinstance(block, ImageBlock | StickerBlock) or (
            isinstance(block, TableBlock) and block.render == "image"
        )
        if is_picture and not _left_paragraph(before):
            reasons.append(f"{where}: 이미지 · 스티커는 왼쪽 정렬 문단 바로 뒤에만 둡니다")
    return reasons


def _left_paragraph(block: Block | None) -> bool:
    # 고지문도 왼쪽 정렬 문단으로 들어감
    return isinstance(block, DisclaimerBlock) or (isinstance(block, ParagraphBlock) and block.align == "left")


def _empty_blocks(blocks: Sequence[Block]) -> list[str]:
    reasons = []
    for index, block in enumerate(blocks):
        where = f"블록 {index}({block.type})"
        if isinstance(block, HeadingBlock | ParagraphBlock | QuoteBlock | DisclaimerBlock) and not block.text_lines():
            reasons.append(f"{where}: 글자가 없습니다")
        if isinstance(block, ListBlock) and (not block.items or any(not item.strip() for item in block.items)):
            reasons.append(f"{where}: 빈 목록이나 빈 항목이 있습니다")
        if isinstance(block, TableBlock):
            widths = {len(row) for row in block.rows}
            if not block.headers or not block.rows or widths != {len(block.headers)}:
                reasons.append(f"{where}: 머리행 {len(block.headers)}칸과 행의 칸 수 {sorted(widths)}가 맞지 않습니다")
    return reasons
