"""글 모양 검사 — 블록 순서 · 빈 블록 · 표 · 고지문 · 일러스트 개수 · 차트 데이터 · 스티커 · 본문 길이 ·
썸네일 문구 (DESIGN §7.3)."""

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
from blog_auto.text import one_line

# 대표 이미지 템플릿이 두 줄로 그린다 — 둘째 줄은 강조색 (D127)
THUMBNAIL_LINE_COUNT = 2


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
    thumbnail_line_chars_max: int,
    table_columns_max: int,
) -> list[str]:
    reasons = check_editor_shape(draft.blocks)
    reasons += check_thumbnail(draft.thumbnail_lines, thumbnail_line_chars_max)
    reasons += check_tags(draft.tags)
    for index, block in enumerate(draft.blocks):
        if isinstance(block, TableBlock) and len(block.headers) > table_columns_max:
            reasons.append(
                f"블록 {index}(table): 표가 {len(block.headers)}열입니다 — 모바일에서 가로로 밀립니다. "
                f"{table_columns_max}열 이하로 나누거나 목록으로 바꾸세요"
            )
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


def check_thumbnail(lines: Sequence[str], max_chars: int) -> list[str]:
    """썸네일 문구 — 정확히 두 줄, 줄마다 글자가 있고 max_chars 자(공백 포함) 이하."""
    if len(lines) != THUMBNAIL_LINE_COUNT:
        return [f"썸네일 문구(thumbnail_lines)가 {len(lines)}줄입니다 — {THUMBNAIL_LINE_COUNT}줄로 쓰세요"]
    reasons = []
    for number, line in enumerate(lines, start=1):
        text = one_line(line)
        if not text:
            reasons.append(f"썸네일 문구 {number}줄이 비었습니다")
        elif len(text) > max_chars:
            reasons.append(
                f"썸네일 문구 {number}줄 「{text}」이 {len(text)}자입니다 — {max_chars}자(공백 포함) 이하로 줄이세요"
            )
    return reasons


def check_tags(tags: Sequence[str]) -> list[str]:
    """태그는 발행 창 태그 칸에 글자 + Enter 로 그대로 친다 (D137) — 공백 · # 이 있거나 비면 칸이 나누거나 버린다."""
    bad = [tag for tag in tags if not tag.strip() or any(char.isspace() or char == "#" for char in tag)]
    if not bad:
        return []
    shown = ", ".join(f"「{tag}」" if tag.strip() else "빈 태그" for tag in bad)
    return [f"태그에 공백 · # 이 있거나 빈 태그가 있습니다: {shown} → 붙여 쓰거나 빼세요"]


def check_editor_shape(blocks: Sequence[Block]) -> list[str]:
    """에디터에 넣을 수 있는 모양인지 — 블록 순서 + 빈 블록 · 표 칸 수. 임시저장 전에도 쓴다 (사람이 고친 post.json)."""
    return order_problems(list(enumerate(blocks))) + _empty_blocks(blocks)


def order_problems(items: Sequence[tuple[int, Block]]) -> list[str]:
    """에디터에서 시험한 블록 순서가 아니면 블록 번호와 고칠 방향 — 재작성 프롬프트에 그대로 들어간다
    (`agent/prompts/write.md`). items 는 (원래 블록 번호, 블록) — 임시저장이 뺀 블록이 있어도 번호는 원래 것이다."""
    reasons = []
    if items and not isinstance(items[0][1], ParagraphBlock):
        index, block = items[0]
        reasons.append(f"블록 {index}({block.type}): 첫 블록은 문단(paragraph)이어야 합니다")
    for position, (index, block) in enumerate(items):
        before = items[position - 1][1] if position > 0 else None
        after = items[position + 1][1] if position + 1 < len(items) else None
        where = f"블록 {index}({block.type})"
        if isinstance(block, ListBlock | QuoteBlock | TableBlock) and not left_paragraph(after):
            reasons.append(f"{where} 바로 뒤는 왼쪽 정렬 문단이어야 합니다 — 읽는 법이나 눈여겨볼 점을 한두 문장으로")
        if isinstance(block, DividerBlock):
            if not left_paragraph(before):
                reasons.append(f"{where}: 구분선은 왼쪽 정렬 문단 바로 뒤에만 둡니다")
            if not (left_paragraph(after) or isinstance(after, HeadingBlock)):
                reasons.append(f"{where}: 구분선 바로 뒤는 왼쪽 정렬 문단이나 소제목이어야 합니다")
        if is_picture(block) and not left_paragraph(before):
            reasons.append(f"{where}: 이미지 · 스티커는 왼쪽 정렬 문단 바로 뒤에만 둡니다")
    return reasons


def left_paragraph(block: Block | None) -> bool:
    # 고지문도 왼쪽 정렬 문단으로 들어감
    return isinstance(block, DisclaimerBlock) or (isinstance(block, ParagraphBlock) and block.align == "left")


def is_picture(block: Block) -> bool:
    """에디터에서 컴포넌트로 들어가는 그림 — 앞 문단 뒤에 Enter 없이 들어가고 커서는 그 아래 빈 문단."""
    return isinstance(block, ImageBlock | StickerBlock)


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
