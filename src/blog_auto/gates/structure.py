import re
from collections.abc import Collection, Sequence
from itertools import pairwise

from blog_auto.config import FormatConfig, Topic
from blog_auto.models import (
    CARD_KINDS,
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

THUMBNAIL_LINE_COUNT = 2
SUMMARY_CARD_COUNT = 1
SCHEDULE_CARD_MAX = 1
CARD_LABEL_SEPARATOR = " · "
CARD_NAMES = {"summary": "요약 카드", "schedule": "일정 카드"}
TAG_PATTERN = re.compile(r"[0-9A-Za-z가-힣]+")


def body_length(draft: PostDraft) -> int:
    return sum(
        len("".join(line.split()))
        for block in draft.blocks
        if not isinstance(block, TableBlock | ImageBlock)
        for line in block.text_lines()
    )


def check_structure(
    draft: PostDraft,
    *,
    fmt: Topic,
    fmt_config: FormatConfig,
    illustration_max: int,
    photo_min: int,
    photo_max: int,
    photo_offset_max: float,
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
    if fmt_config.disclaimer and not (draft.blocks and isinstance(draft.blocks[-1], DisclaimerBlock)):
        reasons.append(f"{fmt_config.name}({fmt}) 글은 마지막 블록이 고지문(disclaimer)이어야 합니다")
    illustrations = sum(isinstance(block, ImageBlock) and block.kind == "illustration" for block in draft.blocks)
    if illustrations > illustration_max:
        reasons.append(f"일러스트가 {illustrations}개입니다 — 최대 {illustration_max}개")
    photos = sum(isinstance(block, ImageBlock) and block.kind == "photo" for block in draft.blocks)
    if photos > photo_max:
        reasons.append(f"생성 사진이 {photos}장입니다 — 최대 {photo_max}장. 이해를 가장 돕는 자리만 남기세요")
    elif photos < photo_min:
        reasons.append(
            f"생성 사진이 {photos}장입니다 — 최소 {photo_min}장. 다른 이미지 사이가 가장 넓게 빈 곳의 가운데쯤,"
            " 큰 절의 첫 문단 바로 뒤에 두세요"
        )
    else:
        reasons += check_photo_position(draft.blocks, photo_offset_max)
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
        reasons.append(
            f"본문이 공백 빼고 {length}자입니다 — {length_min} ~ {length_max}자로 맞추세요 (공백 · 표 · 이미지 제외)"
        )
    return reasons


def check_photo_position(blocks: Sequence[Block], offset_max: float) -> list[str]:
    photos = [index for index, block in enumerate(blocks) if isinstance(block, ImageBlock) and block.kind == "photo"]
    if len(photos) != 1:
        return []
    photo = photos[0]
    position = photo_at = 0
    anchors = [0]
    text_ends: list[tuple[int, int]] = []
    for index, block in enumerate(blocks):
        if index == photo:
            photo_at = position
        elif isinstance(block, ImageBlock):
            anchors.append(position)
        else:
            position += sum(len("".join(line.split())) for line in block.text_lines())
            text_ends.append((index, position))
    anchors.append(position)
    gaps = list(pairwise(anchors))
    if _evenly_placed(photo_at, gaps, offset_max):
        return []
    start, end = max(gaps, key=lambda gap: gap[1] - gap[0])
    middle = (start + end) / 2
    near = next((index for index, text_end in text_ends if text_end >= middle), None)
    if near is None:
        raise RuntimeError(f"내부 불변조건 위반: 가운데 {middle} 에 이르는 글 블록이 없음 (글 끝 {position})")
    return [
        f"블록 {photo}(생성 사진)이 다른 이미지와 고르게 떨어져 있지 않습니다"
        f" — 제목 카드(글 맨 앞) · 카드 · 차트 · 일러스트 사이가 가장 넓게 빈 곳의 가운데는 블록 {near} 근처입니다."
        " 사진을 지우지 말고 그 근처 왼쪽 정렬 문단 바로 뒤(되도록 큰 절의 첫 문단 뒤)로 옮기고,"
        " 장면(spec · alt)을 옮긴 자리의 절에 맞게 고치세요"
    ]


def _evenly_placed(photo_at: int, gaps: Sequence[tuple[int, int]], offset_max: float) -> bool:
    home = next((index for index, (start, end) in enumerate(gaps) if start <= photo_at <= end), None)
    if home is None:
        raise RuntimeError(f"내부 불변조건 위반: 사진 자리 {photo_at} 가 이미지 사이 구간 {list(gaps)} 밖")
    start, end = gaps[home]
    widest = max(gap_end - gap_start for gap_start, gap_end in gaps)
    centered = abs(photo_at - (start + end) / 2) <= offset_max * (end - start)
    return centered and end - start >= (1 - offset_max) * widest


def check_thumbnail(lines: Sequence[str], max_chars: int) -> list[str]:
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


def check_cards(blocks: Sequence[Block], *, lines_min: int, lines_max: int, line_chars_max: int) -> list[str]:
    cards = [
        (index, block)
        for index, block in enumerate(blocks)
        if isinstance(block, ImageBlock) and block.kind in CARD_KINDS
    ]
    reasons = []
    summaries = sum(block.kind == "summary" for _, block in cards)
    if summaries != SUMMARY_CARD_COUNT:
        reasons.append(
            f"요약 카드(image kind summary)가 {summaries}개입니다"
            f" — 마무리의 정리 바로 뒤에 정확히 {SUMMARY_CARD_COUNT}개 두세요"
        )
    schedules = sum(block.kind == "schedule" for _, block in cards)
    if schedules > SCHEDULE_CARD_MAX:
        reasons.append(f"일정 카드(image kind schedule)가 {schedules}개입니다 — 최대 {SCHEDULE_CARD_MAX}개")
    for index, block in cards:
        reasons += _card_problems(index, block, lines_min, lines_max, line_chars_max)
    return reasons


def schedule_row(line: str) -> tuple[str, str] | None:
    label, separator, value = line.partition(CARD_LABEL_SEPARATOR)
    return (label, value) if separator else None


def _card_problems(index: int, block: ImageBlock, lines_min: int, lines_max: int, line_chars_max: int) -> list[str]:
    where = f"블록 {index}({CARD_NAMES[block.kind]})"
    lines = block.card_lines()
    if not lines:
        return [
            f"{where}: spec 이 비었습니다 — 첫 줄은 카드 제목, 그 아래 {lines_min} ~ {lines_max}줄은 항목으로 쓰세요"
        ]
    reasons = []
    items = lines[1:]
    if not lines_min <= len(items) <= lines_max:
        reasons.append(
            f"{where}: 항목이 {len(items)}줄입니다 — 카드 제목(첫 줄) 아래 {lines_min} ~ {lines_max}줄로 쓰세요"
        )
    for line in lines:
        if len(line) > line_chars_max:
            reasons.append(f"{where}: 「{line}」이 {len(line)}자입니다 — {line_chars_max}자(공백 포함) 이하로 줄이세요")
    if block.kind == "schedule":
        for item in items:
            if schedule_row(item) is None:
                reasons.append(
                    f"{where}: 「{item}」 — 일정 카드 항목은 「라벨{CARD_LABEL_SEPARATOR}값」 꼴로 쓰세요"
                    f" (라벨은 개봉 · 기간 · 장소처럼 짧게)"
                )
    return reasons


def check_tags(tags: Sequence[str]) -> list[str]:
    bad = [tag for tag in tags if not TAG_PATTERN.fullmatch(tag)]
    if not bad:
        return []
    shown = ", ".join(f"「{tag}」" if tag.strip() else "빈 태그" for tag in bad)
    return [
        f"태그는 한글 · 영문 · 숫자만 붙여 씁니다: {shown} → 공백 · 기호를 빼고 붙여 쓰거나 그 태그를 빼세요."
        " 숫자에 붙은 기호(「15.4%」 · 「10%」)는 지우면 다른 값이 되니 숫자째 빼고 낱말만 남기세요"
    ]


def check_editor_shape(blocks: Sequence[Block]) -> list[str]:
    return order_problems(list(enumerate(blocks))) + _empty_blocks(blocks)


def order_problems(items: Sequence[tuple[int, Block]]) -> list[str]:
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
    return isinstance(block, DisclaimerBlock) or (isinstance(block, ParagraphBlock) and block.align == "left")


def is_picture(block: Block) -> bool:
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
