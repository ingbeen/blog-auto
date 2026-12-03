import html
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from blog_auto.gates.structure import is_picture, left_paragraph, order_problems
from blog_auto.models import (
    AI_IMAGE_KINDS,
    TITLE_CARD_KEY,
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
from blog_auto.text import reader_lines

BLANK = "<p><br></p>"
CAPTION_STYLE = "color:#777777"
TABLE_BORDER = "border:1px solid #333"
TABLE_HEADER_BACKGROUND = "background-color:#F2F2F2"

SECTION_TITLE = "se-sectionTitle"
QUOTATION = "se-quotation"
QUOTE_LAYOUTS = {"default": "default", "bubble": "quotation_bubble"}
HORIZONTAL_LINE = "se-horizontalLine"
TABLE = "se-table"
IMAGE = "se-image"
STICKER = "se-sticker"
COUNTED_COMPONENTS = (SECTION_TITLE, QUOTATION, HORIZONTAL_LINE, TABLE, IMAGE, STICKER)
PICTURE_ALIGN = "center"


@dataclass(frozen=True)
class TypeTitle:
    text: str


@dataclass(frozen=True)
class FocusBody:
    pass


@dataclass(frozen=True)
class PasteImage:
    key: str


@dataclass(frozen=True)
class PasteHtml:
    html: str
    text: str
    enter_before: bool
    left_first: bool
    heading_last: bool


@dataclass(frozen=True)
class TypeHeading:
    text: str
    enter_before: bool
    left_first: bool
    blank_before: bool


@dataclass(frozen=True)
class InsertSticker:
    block: int
    emotion: str


@dataclass(frozen=True)
class FillCaption:
    image: int
    text: str


@dataclass(frozen=True)
class MarkAi:
    image: int


@dataclass(frozen=True)
class AlignPicture:
    kind: Literal["image", "sticker"]
    ordinal: int


@dataclass(frozen=True)
class BubbleQuote:
    ordinal: int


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
    caption: str
    ai: bool


@dataclass(frozen=True)
class Expected:
    title: str
    lines: tuple[str, ...]
    components: Mapping[str, int]
    blanks: int
    images: tuple[ImageExpectation, ...]
    quote_layouts: tuple[str, ...] = ()


@dataclass(frozen=True)
class EditorPlan:
    actions: tuple[Action, ...]
    expected: Expected | None
    problems: tuple[str, ...]


Cursor = Literal["fresh", "text", "center", "heading"]


def plan_editor(title: str, blocks: Sequence[Block], *, accent_color: str, skip: Collection[int] = ()) -> EditorPlan:
    items = [(index, block) for index, block in enumerate(blocks) if index not in skip]
    problems = order_problems(items)
    if problems:
        return EditorPlan(actions=(), expected=None, problems=tuple(problems))
    builder = _Builder(title, accent_color)
    builder.write(items)
    return builder.finish()


@dataclass
class _Builder:
    title: str
    accent_color: str
    actions: list[Action] = field(default_factory=list)
    ai_marks: list[Action] = field(default_factory=list)
    captions: list[Action] = field(default_factory=list)
    aligns: list[Action] = field(default_factory=list)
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
            if is_picture(block):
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
            self._image(str(index), caption=" ".join(block.text_lines()), ai=block.kind in AI_IMAGE_KINDS)
        else:
            raise RuntimeError(f"내부 불변조건 위반: 그림이 아닌 블록 {index}({block.type})")
        self.cursor = "fresh"

    def _heading(self, block: HeadingBlock, blank: bool) -> None:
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
        index, block = items[position]
        parts: list[str] = []
        pasted: list[str] = []
        if blank:
            parts.append(BLANK)
            self.blanks += 1
        if isinstance(block, ListBlock | QuoteBlock | TableBlock):
            parts.append(self._structural(block, pasted))
            following = _following(items, position)
            if not left_paragraph(following):
                raise RuntimeError(f"내부 불변조건 위반: 블록 {index}({block.type}) 뒤가 왼쪽 정렬 문단이 아님")
            self._blank(parts, block, following)
            parts.append(_paragraph_html(following, pasted, self.accent_color))
            previous: Block = following
            position += 2
        elif isinstance(block, ParagraphBlock | DisclaimerBlock):
            parts.append(_paragraph_html(block, pasted, self.accent_color))
            previous = block
            position += 1
        else:
            raise RuntimeError(f"내부 불변조건 위반: 붙여넣기로 시작할 수 없는 블록 {index}({block.type})")
        centered = isinstance(previous, ParagraphBlock) and previous.align == "center"
        heading_last = False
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
            if not left_paragraph(following):
                raise RuntimeError(f"내부 불변조건 위반: 구분선 뒤 블록이 문단 · 소제목이 아님 ({following})")
            parts.append(_paragraph_html(following, pasted, self.accent_color))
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
        pasted += block.text_lines()
        cell = f'style="{TABLE_BORDER}"'
        head_cell = f'style="{TABLE_BORDER};{TABLE_HEADER_BACKGROUND}"'
        head = "<tr>" + "".join(f"<th {head_cell}>{_inline(header)}</th>" for header in block.headers) + "</tr>"
        rows = "".join(
            "<tr>" + "".join(f"<td {cell}>{_inline(value)}</td>" for value in row) + "</tr>" for row in block.rows
        )
        table = f'<table style="border-collapse:collapse;{TABLE_BORDER}">{head}{rows}</table>'
        if block.caption and block.caption.strip():
            table += f'<p><span style="{CAPTION_STYLE}">{_inline(block.caption)}</span></p>'
        return table


def _blank_between(before: Block, after: Block) -> bool:
    if is_picture(before) or is_picture(after):
        return False
    if isinstance(before, HeadingBlock) and isinstance(after, TableBlock):
        return False
    return not (isinstance(before, DividerBlock) and isinstance(after, HeadingBlock))


def _following(items: Sequence[tuple[int, Block]], position: int) -> Block:
    if position + 1 >= len(items):
        index, block = items[position]
        raise RuntimeError(f"내부 불변조건 위반: 블록 {index}({block.type}) 뒤에 블록이 없음")
    return items[position + 1][1]


def _inline(text: str) -> str:
    return "<br>".join(html.escape(line) for line in reader_lines(text))


def _paragraph_html(block: Block, pasted: list[str], accent_color: str) -> str:
    if not isinstance(block, ParagraphBlock | DisclaimerBlock):
        raise RuntimeError(f"내부 불변조건 위반: 문단이 아닌 블록 {block.type!r}")
    center = isinstance(block, ParagraphBlock) and block.align == "center"
    style = ' style="text-align:center"' if center else ""
    lines = block.text_lines()
    pasted += lines
    marks = _marks(lines, block.emphasis if isinstance(block, ParagraphBlock) else ())
    return "".join(
        f"<p{style}>{_line_html(line, marks.get(number), accent_color)}</p>" for number, line in enumerate(lines)
    )


def _marks(lines: Sequence[str], emphasis: Sequence[Emphasis]) -> dict[int, Emphasis]:
    marks: dict[int, Emphasis] = {}
    for item in emphasis:
        number = next((n for n, line in enumerate(lines) if item.text and item.text in line), None)
        if number is not None and number not in marks:
            marks[number] = item
    return marks


def _line_html(line: str, item: Emphasis | None, accent_color: str) -> str:
    if item is None:
        return html.escape(line)
    before, _, after = line.partition(item.text)
    inner = html.escape(item.text)
    if item.style == "accent":
        inner = f'<span style="color:{accent_color}">{inner}</span>'
    return f"{html.escape(before)}<b>{inner}</b>{html.escape(after)}"
