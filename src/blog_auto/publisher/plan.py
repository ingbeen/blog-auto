"""에디터 동작 계획 — 글 패키지의 블록을 에디터 동작 목록 · 저장 전 대조 기준으로 바꾼다 (DESIGN §7.6).

순수 함수만 둔다 (브라우저 없음). 블록 순서 규칙(`order_problems`)도 여기 있다 — 07 검사(`gates.structure`)와
08 동작 계획이 같은 규칙을 지나, 한쪽만 바뀔 수 없게. 규칙은 에디터에서 시험한 모양만 받고
(docs/EDITOR_NOTES.md 6 · 7절, docs/POC.md P6 · P7 · P11 · P12), 계획은 규칙이 받은 모양에서만 동작을 만든다.
"""

import html
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from blog_auto.models import (
    Block,
    DisclaimerBlock,
    DividerBlock,
    Emphasis,
    HeadingBlock,
    ImageBlock,
    ListBlock,
    ParagraphBlock,
    QuoteBlock,
    StickerBlock,
    TableBlock,
)

TITLE_CARD_KEY = "title_card"
# 빈 문단 — <p></p> 는 에디터가 버린다 ([실측] 2026-11-19 P12)
BLANK = "<p><br></p>"
# 에디터 표에는 캡션 칸이 없어 표 바로 아래 회색 문단으로 (D101)
CAPTION_STYLE = "color:#777777"
# 본문 강조색 — 흰 바탕 명암비 4.63:1 (D125). 굵게와 함께 쓴다
ACCENT_STYLE = "color:#D9381E"
# 셀마다 테두리 inline style 이 있어야 테두리가 보인다 (P6)
TABLE_BORDER = "border:1px solid #333"

# 대조할 컴포넌트 — 에디터 클래스 이름 (docs/EDITOR_NOTES.md 4절)
SECTION_TITLE = "se-sectionTitle"
QUOTATION = "se-quotation"
# 인용구 모양 — 붙여넣은 인용구는 따옴표, 말풍선은 바꾼 뒤 (P19)
QUOTE_LAYOUTS = {"default": "default", "bubble": "quotation_bubble"}
HORIZONTAL_LINE = "se-horizontalLine"
TABLE = "se-table"
IMAGE = "se-image"
STICKER = "se-sticker"
COUNTED_COMPONENTS = (SECTION_TITLE, QUOTATION, HORIZONTAL_LINE, TABLE, IMAGE, STICKER)
# 이미지 · 스티커는 가운데, 본문은 왼쪽 (D57). 넣으면 앞 문단의 정렬(왼쪽)을 따라 들어가 — 글을 다 쓴 뒤 하나씩
# 골라 도구 막대의 「가운데 정렬」을 누른다
PICTURE_ALIGN = "center"


# ---------------------------------------------------------------- 블록 순서 규칙 (07 검사와 같이 씀)


def order_problems(blocks: Sequence[Block]) -> list[str]:
    """시험한 모양이 아니면 블록 번호와 고칠 방향 — 재작성 프롬프트에 그대로 들어간다 (`agent/prompts/write.md`)."""
    return _order_problems(list(enumerate(blocks)))


def _order_problems(items: Sequence[tuple[int, Block]]) -> list[str]:
    reasons = []
    if items and not isinstance(items[0][1], ParagraphBlock):
        index, block = items[0]
        reasons.append(f"블록 {index}({block.type}): 첫 블록은 문단(paragraph)이어야 합니다")
    for position, (index, block) in enumerate(items):
        before = items[position - 1][1] if position > 0 else None
        after = items[position + 1][1] if position + 1 < len(items) else None
        where = f"블록 {index}({block.type})"
        if isinstance(block, ListBlock | QuoteBlock | TableBlock) and not _left_paragraph(after):
            reasons.append(f"{where} 바로 뒤는 왼쪽 정렬 문단이어야 합니다 — 읽는 법이나 눈여겨볼 점을 한두 문장으로")
        if isinstance(block, DividerBlock):
            if not _left_paragraph(before):
                reasons.append(f"{where}: 구분선은 왼쪽 정렬 문단 바로 뒤에만 둡니다")
            if not (_left_paragraph(after) or isinstance(after, HeadingBlock)):
                reasons.append(f"{where}: 구분선 바로 뒤는 왼쪽 정렬 문단이나 소제목이어야 합니다")
        if _picture(block) and not _left_paragraph(before):
            reasons.append(f"{where}: 이미지 · 스티커는 왼쪽 정렬 문단 바로 뒤에만 둡니다")
    return reasons


def _left_paragraph(block: Block | None) -> bool:
    # 고지문도 왼쪽 정렬 문단으로 들어감
    return isinstance(block, DisclaimerBlock) or (isinstance(block, ParagraphBlock) and block.align == "left")


def _picture(block: Block) -> bool:
    """에디터에서 컴포넌트로 들어가는 그림 — 앞 문단 뒤에 Enter 없이 들어가고 커서는 그 아래 빈 문단."""
    return isinstance(block, ImageBlock | StickerBlock)


# ---------------------------------------------------------------- 동작


@dataclass(frozen=True)
class TypeTitle:
    text: str


@dataclass(frozen=True)
class FocusBody:
    """본문 자리표시를 눌러 커서를 둔다."""


@dataclass(frozen=True)
class PasteImage:
    key: str  # 글 패키지 images 의 키 — 제목 카드 또는 블록 번호


@dataclass(frozen=True)
class PasteHtml:
    html: str
    text: str  # 붙여넣기의 text/plain 쪽
    enter_before: bool
    # 가운데 정렬은 다음 문단으로 이어지고 붙여넣기로는 안 되돌아감 → 새 문단을 Ctrl+⌥+L 로 (P6)
    left_first: bool
    heading_last: bool  # 붙여넣은 뒤 마지막 문단을 「소제목」으로


@dataclass(frozen=True)
class TypeHeading:
    text: str
    enter_before: bool
    left_first: bool
    blank_before: bool  # Enter 를 한 번 더 — 빈 문단 (D100)


@dataclass(frozen=True)
class InsertSticker:
    block: int  # 블록 번호 — 실제 스티커는 실행기가 매핑에서 고른다
    emotion: str


@dataclass(frozen=True)
class FillCaption:
    image: int  # 이미지 순번 — 0 은 제목 카드
    text: str


@dataclass(frozen=True)
class MarkAi:
    image: int


@dataclass(frozen=True)
class AlignPicture:
    kind: Literal["image", "sticker"]
    ordinal: int  # 그 종류 안의 순번 — 이미지 0 은 제목 카드


@dataclass(frozen=True)
class BubbleQuote:
    """따옴표로 붙여넣은 인용구를 모양 도구막대에서 말풍선으로 바꾼다 (D126 · P19)."""

    ordinal: int  # 인용구 안의 순번


Action = (
    TypeTitle
    | FocusBody
    | PasteImage
    | PasteHtml
    | TypeHeading
    | InsertSticker
    | FillCaption
    | MarkAi
    | AlignPicture
    | BubbleQuote
)


@dataclass(frozen=True)
class ImageExpectation:
    key: str
    caption: str  # 빈 문자열이면 사진 설명 칸을 비운다
    ai: bool  # 「AI 활용 설정」 — 일러스트만 (D41)


@dataclass(frozen=True)
class Expected:
    """저장 전 대조 기준. 첫 이미지(제목 카드)가 「대표」다."""

    title: str
    lines: tuple[str, ...]  # 에디터에 보일 본문 줄 — 빈 줄 빼고 공백 정리, 순서대로
    components: Mapping[str, int]
    blanks: int  # 빈 문단 수 (D100)
    images: tuple[ImageExpectation, ...]
    quote_layouts: tuple[str, ...] = ()  # 인용구마다 모양 클래스 se-l-<값> — 화면 순서 (P19)


@dataclass(frozen=True)
class EditorPlan:
    actions: tuple[Action, ...]
    expected: Expected | None  # 시험하지 않은 모양이 있으면 None
    problems: tuple[str, ...]


Cursor = Literal["fresh", "text", "center", "heading"]


def plan_editor(title: str, blocks: Sequence[Block], *, skip: Collection[int] = ()) -> EditorPlan:
    """제목 · 블록 → 에디터 동작과 대조 기준. skip 은 넣지 않을 블록 번호(못 고른 스티커) — 번호는 그대로 둔다
    (`images` 의 키가 블록 번호라서). 시험하지 않은 모양이면 동작 없이 사유만 돌려준다."""
    items = [(index, block) for index, block in enumerate(blocks) if index not in skip]
    problems = _order_problems(items)
    if problems:
        return EditorPlan(actions=(), expected=None, problems=tuple(problems))
    builder = _Builder(title)
    builder.write(items)
    return builder.finish()


@dataclass
class _Builder:
    title: str
    actions: list[Action] = field(default_factory=list)
    # 글을 다 쓴 뒤 — 「AI 활용 설정」을 모두 켠 다음 사진 설명. 사진 설명 칸에 커서가 있으면 그 이미지의 토글이
    # 숨는다 ([실측] 2026-11-19 시험 패키지) — P12 는 토글 → 설명 순서로 시험했다
    ai_marks: list[Action] = field(default_factory=list)
    captions: list[Action] = field(default_factory=list)
    # 사진 설명까지 넣은 뒤 — 고르는 동작이 사진 설명 칸 · 토글을 건드리지 않게 맨 끝
    aligns: list[Action] = field(default_factory=list)
    # 가운데 정렬까지 끝낸 뒤 — 인용구를 눌러 커서가 인용구 안에 남아도 뒤에 쓸 것이 없게 (P19)
    bubbles: list[Action] = field(default_factory=list)
    quote_layouts: list[str] = field(default_factory=list)
    stickers: int = 0
    lines: list[str] = field(default_factory=list)
    blanks: int = 0
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(COUNTED_COMPONENTS, 0))
    images: list[ImageExpectation] = field(default_factory=list)
    cursor: Cursor = "fresh"

    def write(self, items: Sequence[tuple[int, Block]]) -> None:
        self.actions += [TypeTitle(self.title), FocusBody(), PasteImage(TITLE_CARD_KEY)]
        self._image(TITLE_CARD_KEY, caption="", ai=False)
        previous: Block | None = None
        position = 0
        while position < len(items):
            index, block = items[position]
            blank = previous is not None and _blank_between(previous, block)
            if _picture(block):
                self._picture(index, block)
                previous = block
                position += 1
            elif isinstance(block, HeadingBlock):
                self._heading(block, blank)
                previous = block
                position += 1
            else:
                previous, position = self._paste_group(items, position, blank)

    def finish(self) -> EditorPlan:
        # 그림으로 끝나면 커서가 있던 빈 문단이 그 아래 남는다 (docs/EDITOR_NOTES.md 7절)
        trailing = 1 if self.cursor == "fresh" else 0
        expected = Expected(
            title=self.title,
            lines=tuple(self.lines),
            components=dict(self.counts),
            blanks=self.blanks + trailing,
            images=tuple(self.images),
            quote_layouts=tuple(self.quote_layouts),
        )
        actions = (*self.actions, *self.ai_marks, *self.captions, *self.aligns, *self.bubbles)
        return EditorPlan(actions=actions, expected=expected, problems=())

    def _image(self, key: str, *, caption: str, ai: bool) -> None:
        ordinal = len(self.images)
        self.images.append(ImageExpectation(key, caption, ai))
        self.counts[IMAGE] += 1
        if caption:
            self.captions.append(FillCaption(ordinal, caption))
        if ai:
            self.ai_marks.append(MarkAi(ordinal))
        self.aligns.append(AlignPicture("image", ordinal))

    def _picture(self, index: int, block: Block) -> None:
        if self.cursor != "text":
            raise RuntimeError(
                f"내부 불변조건 위반: 블록 {index}({block.type}) 앞이 왼쪽 정렬 문단이 아님 — {self.cursor}"
            )
        if isinstance(block, StickerBlock):
            self.actions.append(InsertSticker(index, block.emotion))
            self.counts[STICKER] += 1
            self.aligns.append(AlignPicture("sticker", self.stickers))
            self.stickers += 1
        elif isinstance(block, ImageBlock):
            self.actions.append(PasteImage(str(index)))
            self._image(str(index), caption=" ".join(block.text_lines()), ai=block.kind == "illustration")
        else:
            raise RuntimeError(f"내부 불변조건 위반: 그림이 아닌 블록 {index}({block.type})")
        self.cursor = "fresh"

    def _heading(self, block: HeadingBlock, blank: bool) -> None:
        # 키 입력이라 줄바꿈이 Enter 가 되지 않게 한 줄로
        text = " ".join(block.text_lines())
        fresh = self.cursor == "fresh"
        self.actions.append(
            TypeHeading(text, enter_before=not fresh, left_first=self.cursor == "center", blank_before=blank)
        )
        self.lines.append(text)
        self.blanks += blank
        self.counts[SECTION_TITLE] += 1
        self.cursor = "heading"

    def _paste_group(self, items: Sequence[tuple[int, Block]], position: int, blank: bool) -> tuple[Block, int]:
        """한 번에 붙여넣을 묶음 — 문단, (목록 | 인용구 | 에디터 표) + 뒤 문단, 문단 + 구분선 + (문단 | 소제목) …"""
        index, block = items[position]
        parts: list[str] = []
        pasted: list[str] = []
        if blank:
            parts.append(BLANK)
            self.blanks += 1
        if isinstance(block, ListBlock | QuoteBlock | TableBlock):
            parts.append(self._structural(block, pasted))
            following = _following(items, position)
            if not _left_paragraph(following):
                raise RuntimeError(f"내부 불변조건 위반: 블록 {index}({block.type}) 뒤가 왼쪽 정렬 문단이 아님")
            self._blank(parts, block, following)
            parts.append(_paragraph_html(following, pasted))
            previous: Block = following
            position += 2
        elif isinstance(block, ParagraphBlock | DisclaimerBlock):
            parts.append(_paragraph_html(block, pasted))
            previous = block
            position += 1
        else:
            raise RuntimeError(f"내부 불변조건 위반: 붙여넣기로 시작할 수 없는 블록 {index}({block.type})")
        centered = isinstance(previous, ParagraphBlock) and previous.align == "center"
        heading_last = False
        # 구분선은 앞 문단 · 뒤 문단(또는 소제목)과 한 번에 — 시험한 모양 「<p>앞</p><hr><p>뒤</p>」 (P6 · P11)
        while not centered and position < len(items) and isinstance(items[position][1], DividerBlock):
            divider = items[position][1]
            following = _following(items, position)
            self._blank(parts, previous, divider)
            parts.append("<hr>")
            self.counts[HORIZONTAL_LINE] += 1
            self._blank(parts, divider, following)
            position += 2
            previous = following
            if isinstance(following, HeadingBlock):
                text = " ".join(following.text_lines())
                parts.append(f"<p>{html.escape(text)}</p>")
                pasted.append(text)
                self.counts[SECTION_TITLE] += 1
                heading_last = True
                break
            if not _left_paragraph(following):
                raise RuntimeError(f"내부 불변조건 위반: 구분선 뒤 블록이 문단 · 소제목이 아님 ({following})")
            parts.append(_paragraph_html(following, pasted))
        self.actions.append(
            PasteHtml(
                html="".join(parts),
                text="\n".join(pasted),
                enter_before=self.cursor != "fresh",
                left_first=self.cursor == "center",
                heading_last=heading_last,
            )
        )
        self.lines += pasted
        self.cursor = "heading" if heading_last else "center" if centered else "text"
        return previous, position

    def _blank(self, parts: list[str], before: Block, after: Block) -> None:
        if _blank_between(before, after):
            parts.append(BLANK)
            self.blanks += 1

    def _structural(self, block: ListBlock | QuoteBlock | TableBlock, pasted: list[str]) -> str:
        if isinstance(block, ListBlock):
            tag = "ol" if block.ordered else "ul"
            pasted += block.text_lines()
            return f"<{tag}>" + "".join(f"<li>{_inline(item)}</li>" for item in block.items) + f"</{tag}>"
        if isinstance(block, QuoteBlock):
            if block.style == "bubble":
                self.bubbles.append(BubbleQuote(len(self.quote_layouts)))
            self.quote_layouts.append(QUOTE_LAYOUTS[block.style])
            self.counts[QUOTATION] += 1
            pasted += block.text_lines()
            return f"<blockquote>{_inline(block.text)}</blockquote>"
        self.counts[TABLE] += 1
        # 머리행 · 칸 · 캡션 순서 — TableBlock.text_lines 와 같다
        pasted += block.text_lines()
        cell = f'style="{TABLE_BORDER}"'
        head = "<tr>" + "".join(f"<th {cell}>{_inline(header)}</th>" for header in block.headers) + "</tr>"
        rows = "".join(
            "<tr>" + "".join(f"<td {cell}>{_inline(value)}</td>" for value in row) + "</tr>" for row in block.rows
        )
        table = f'<table style="border-collapse:collapse;{TABLE_BORDER}">{head}{rows}</table>'
        if block.caption and block.caption.strip():
            table += f'<p><span style="{CAPTION_STYLE}">{_inline(block.caption)}</span></p>'
        return table


def _blank_between(before: Block, after: Block) -> bool:
    """블록 사이 빈 문단 (D100). 이미지 · 스티커 앞뒤에는 넣지 않는다 — 앞뒤 빈 줄은 시험하지 않았다."""
    if _picture(before) or _picture(after):
        return False
    # 소제목 바로 뒤 에디터 표 — 빈 줄이 있으면 소제목과 표가 떨어져 보임 (D117)
    if isinstance(before, HeadingBlock) and isinstance(after, TableBlock):
        return False
    # 구분선 바로 뒤 빈 문단 + 소제목은 「소제목」을 적용하면 빈 문단이 사라진다 (P12)
    return not (isinstance(before, DividerBlock) and isinstance(after, HeadingBlock))


def _following(items: Sequence[tuple[int, Block]], position: int) -> Block:
    if position + 1 >= len(items):
        index, block = items[position]
        raise RuntimeError(f"내부 불변조건 위반: 블록 {index}({block.type}) 뒤에 블록이 없음")
    return items[position + 1][1]


def _lines(text: str) -> list[str]:
    return [normalized for line in text.split("\n") if (normalized := " ".join(line.split()))]


def _inline(text: str) -> str:
    # 목록 항목 · 칸 · 인용구 안의 줄바꿈은 <br> — text_lines 가 줄로 나누는 것과 맞춤
    return "<br>".join(html.escape(line) for line in _lines(text))


def _paragraph_html(block: Block, pasted: list[str]) -> str:
    if not isinstance(block, ParagraphBlock | DisclaimerBlock):
        raise RuntimeError(f"내부 불변조건 위반: 문단이 아닌 블록 {block.type!r}")
    center = isinstance(block, ParagraphBlock) and block.align == "center"
    style = ' style="text-align:center"' if center else ""
    lines = block.text_lines()
    pasted += lines
    marks = _marks(lines, block.emphasis if isinstance(block, ParagraphBlock) else ())
    # 블록 안의 줄은 빈 줄 없이 붙인다 (D100)
    return "".join(f"<p{style}>{_line_html(line, marks.get(number))}</p>" for number, line in enumerate(lines))


def _marks(lines: Sequence[str], emphasis: Sequence[Emphasis]) -> dict[int, Emphasis]:
    """줄 번호 → 감쌀 조각. 조각마다 처음 나오는 줄 하나, 한 줄에 하나.
    본문에 없는 조각은 감싸지 않는다 — 사람이 고친 post.json."""
    marks: dict[int, Emphasis] = {}
    for item in emphasis:
        number = next((n for n, line in enumerate(lines) if item.text and item.text in line), None)
        if number is not None and number not in marks:
            marks[number] = item
    return marks


def _line_html(line: str, item: Emphasis | None) -> str:
    if item is None:
        return html.escape(line)
    before, _, after = line.partition(item.text)
    inner = html.escape(item.text)
    if item.style == "accent":
        inner = f'<span style="{ACCENT_STYLE}">{inner}</span>'
    return f"{html.escape(before)}<b>{inner}</b>{html.escape(after)}"
