import itertools
import re
from collections.abc import Callable

import pytest

from blog_auto.gates.structure import order_problems
from blog_auto.models import (
    TITLE_CARD_KEY,
    Block,
    DisclaimerBlock,
    DividerBlock,
    HeadingBlock,
    ImageBlock,
    ListBlock,
    ParagraphBlock,
    QuoteBlock,
    StickerBlock,
    TableBlock,
)
from blog_auto.publisher.plan import (
    BLANK,
    AlignPicture,
    BubbleQuote,
    FillCaption,
    FocusBody,
    ImageExpectation,
    InsertSticker,
    MarkAi,
    PasteHtml,
    PasteImage,
    TypeHeading,
    TypeTitle,
    plan_editor,
)

TITLE = "제목"
ACCENT = "#2A5D3C"
START = (TypeTitle(TITLE), FocusBody(), PasteImage(TITLE_CARD_KEY))
TITLE_ALIGN = AlignPicture("image", 0)
TITLE_CARD = ImageExpectation(TITLE_CARD_KEY, caption="", ai=False)


def _p(text: str = "문단", align: str = "left") -> ParagraphBlock:
    return ParagraphBlock.model_validate(
        {"type": "paragraph", "text": text, "align": align, "source_ids": [], "emphasis": []}
    )


def _em(text: str, phrase: str, style: str) -> ParagraphBlock:
    return ParagraphBlock.model_validate(
        {
            "type": "paragraph",
            "text": text,
            "align": "left",
            "source_ids": [],
            "emphasis": [{"text": phrase, "style": style}],
        }
    )


def _h(text: str = "소제목") -> HeadingBlock:
    return HeadingBlock(type="heading", text=text)


def _table(caption: str | None = None) -> TableBlock:
    return TableBlock.model_validate(
        {"type": "table", "headers": ["항목", "내용"], "rows": [["대상", "청년"]], "caption": caption, "source_ids": []}
    )


def _image(kind: str = "illustration", caption: str | None = None) -> ImageBlock:
    return ImageBlock.model_validate(
        {"type": "image", "kind": kind, "spec": "base_rate", "alt": "그림", "caption": caption}
    )


def _sticker(emotion: str = "반가움") -> StickerBlock:
    return StickerBlock(type="sticker", emotion=emotion)


DIVIDER = DividerBlock(type="divider")


def _paste(html: str, text: str, *, enter: bool, left: bool = False, heading: bool = False) -> PasteHtml:
    return PasteHtml(html=html, text=text, enter_before=enter, left_first=left, heading_last=heading)


def test_first_paragraph_goes_right_after_title_card() -> None:
    plan = plan_editor(TITLE, [_p("가\n나")], accent_color=ACCENT)

    assert plan.actions == (*START, _paste("<p>가</p><p>나</p>", "가\n나", enter=False), TITLE_ALIGN)
    assert plan.expected is not None
    assert plan.expected.lines == ("가", "나")
    assert plan.expected.blanks == 0
    assert plan.expected.images == (TITLE_CARD,)


def test_blank_line_between_blocks() -> None:
    plan = plan_editor(TITLE, [_p("앞"), _h("소제목"), _p("뒤")], accent_color=ACCENT)

    assert plan.actions[3:] == (
        _paste("<p>앞</p>", "앞", enter=False),
        TypeHeading("소제목", enter_before=True, left_first=False, blank_before=True),
        _paste(f"{BLANK}<p>뒤</p>", "뒤", enter=True),
        TITLE_ALIGN,
    )
    assert plan.expected is not None
    assert plan.expected.blanks == 2


def test_table_caption_and_following_paragraph_in_one_paste() -> None:
    plan = plan_editor(TITLE, [_p("앞"), _table(caption="표 설명"), _p("뒤")], accent_color=ACCENT)

    group = [action for action in plan.actions if isinstance(action, PasteHtml)][-1]
    assert group.html.startswith(f"{BLANK}<table")
    assert '</table><p><span style="color:#777777">표 설명</span></p>' in group.html
    assert group.html.endswith(f"{BLANK}<p>뒤</p>")
    assert plan.expected is not None
    assert plan.expected.lines == ("앞", "항목", "내용", "대상", "청년", "표 설명", "뒤")
    assert plan.expected.components["se-table"] == 1


def test_every_table_cell_carries_its_own_border_style() -> None:
    plan = plan_editor(TITLE, [_p("앞"), _table(), _p("뒤")], accent_color=ACCENT)

    group = [action for action in plan.actions if isinstance(action, PasteHtml)][-1]
    cells = re.findall(r"<t[hd]\b[^>]*>", group.html)
    assert len(cells) == 4
    assert all(re.search(r'style="[^"]*border:\s*1px solid', cell) for cell in cells)


def test_only_header_row_cells_carry_the_header_background() -> None:
    plan = plan_editor(TITLE, [_p("앞"), _table(), _p("뒤")], accent_color=ACCENT)

    group = [action for action in plan.actions if isinstance(action, PasteHtml)][-1]
    head_cells = re.findall(r"<th\b[^>]*>", group.html)
    body_cells = re.findall(r"<td\b[^>]*>", group.html)
    assert len(head_cells) == 2
    assert len(body_cells) == 2
    assert all(re.search(r'style="[^"]*background-color:\s*#F2F2F2', cell) for cell in head_cells)
    assert not any("background" in cell for cell in body_cells)
    assert group.html.count("background") == len(head_cells)


def test_table_right_after_heading_has_no_blank_line_before_it() -> None:
    plan = plan_editor(TITLE, [_p("앞"), _h("표로 보기"), _table(caption="표 설명"), _p("뒤")], accent_color=ACCENT)

    group = [action for action in plan.actions if isinstance(action, PasteHtml)][-1]
    assert group.enter_before is True
    assert group.html.startswith("<table")
    assert group.html.endswith(f"{BLANK}<p>뒤</p>")
    assert plan.expected is not None
    assert plan.expected.blanks == 2


def test_centered_paragraph_then_back_to_left() -> None:
    paragraph = plan_editor(TITLE, [_p("가운데", "center"), _p("왼쪽")], accent_color=ACCENT)
    heading = plan_editor(TITLE, [_p("가운데", "center"), _h()], accent_color=ACCENT)

    assert paragraph.actions[3:] == (
        _paste('<p style="text-align:center">가운데</p>', "가운데", enter=False),
        _paste(f"{BLANK}<p>왼쪽</p>", "왼쪽", enter=True, left=True),
        TITLE_ALIGN,
    )
    assert heading.actions[-2] == TypeHeading("소제목", enter_before=True, left_first=True, blank_before=True)


def test_divider_then_heading_pasted_together_without_blank_after_divider() -> None:
    plan = plan_editor(TITLE, [_p("앞"), DIVIDER, _h("소제목"), _p("뒤")], accent_color=ACCENT)

    assert plan.actions[3:] == (
        _paste(f"<p>앞</p>{BLANK}<hr><p>소제목</p>", "앞\n소제목", enter=False, heading=True),
        _paste(f"{BLANK}<p>뒤</p>", "뒤", enter=True),
        TITLE_ALIGN,
    )
    assert plan.expected is not None
    assert plan.expected.components["se-horizontalLine"] == 1
    assert plan.expected.components["se-sectionTitle"] == 1
    assert plan.expected.blanks == 2


def test_divider_between_paragraphs_keeps_blanks_on_both_sides() -> None:
    plan = plan_editor(TITLE, [_p("앞"), DIVIDER, _p("뒤")], accent_color=ACCENT)

    assert plan.actions[3:] == (_paste(f"<p>앞</p>{BLANK}<hr>{BLANK}<p>뒤</p>", "앞\n뒤", enter=False), TITLE_ALIGN)


def test_pictures_without_enter_or_blank_and_finishing_steps_last() -> None:
    blocks: list[Block] = [
        _p("앞"),
        _image("illustration", "설명"),
        _h("소제목"),
        _p("가"),
        _sticker(),
        _p("나"),
        _image("chart"),
        _p("다"),
    ]

    plan = plan_editor(TITLE, blocks, accent_color=ACCENT)

    assert plan.actions[3:] == (
        _paste("<p>앞</p>", "앞", enter=False),
        PasteImage("1"),
        TypeHeading("소제목", enter_before=False, left_first=False, blank_before=False),
        _paste(f"{BLANK}<p>가</p>", "가", enter=True),
        InsertSticker(4, "반가움"),
        _paste("<p>나</p>", "나", enter=False),
        PasteImage("6"),
        _paste("<p>다</p>", "다", enter=False),
        MarkAi(1),
        FillCaption(1, "설명"),
        TITLE_ALIGN,
        AlignPicture("image", 1),
        AlignPicture("sticker", 0),
        AlignPicture("image", 2),
    )
    assert plan.expected is not None
    assert plan.expected.images == (
        TITLE_CARD,
        ImageExpectation("1", caption="설명", ai=True),
        ImageExpectation("6", caption="", ai=False),
    )


@pytest.mark.parametrize(
    ("kind", "ai"), [("photo", True), ("illustration", True), ("chart", False), ("summary", False)]
)
def test_ai_use_label_is_set_only_on_pictures_ai_made(kind: str, ai: bool) -> None:
    plan = plan_editor(TITLE, [_p("앞"), _image(kind), _p("뒤")], accent_color=ACCENT)

    assert plan.expected is not None
    assert plan.expected.images[1].ai is ai
    assert (MarkAi(1) in plan.actions) is ai


def _quote(text: str, style: str) -> QuoteBlock:
    return QuoteBlock.model_validate({"type": "quote", "text": text, "source_ids": [], "style": style})


def test_bubble_quote_is_pasted_as_a_quote_and_switched_after_everything() -> None:
    blocks: list[Block] = [_p("앞"), _quote("공식", "default"), _p("가"), _quote("핵심", "bubble"), _p("나")]

    plan = plan_editor(TITLE, blocks, accent_color=ACCENT)

    assert plan.expected is not None
    pasted = "".join(action.html for action in plan.actions if isinstance(action, PasteHtml))
    assert pasted.count("<blockquote>") == 2
    assert plan.actions[-2:] == (TITLE_ALIGN, BubbleQuote(1))
    assert plan.expected.quote_layouts == ("default", "quotation_bubble")


def test_default_quotes_need_no_switch() -> None:
    plan = plan_editor(TITLE, [_p("앞"), _quote("공식", "default"), _p("뒤")], accent_color=ACCENT)

    assert plan.expected is not None
    assert not any(isinstance(action, BubbleQuote) for action in plan.actions)
    assert plan.expected.quote_layouts == ("default",)


def test_skipped_sticker_plans_as_if_it_was_never_there() -> None:
    skipped = plan_editor(TITLE, [_p("가"), _sticker(), _p("나"), _image()], skip={1}, accent_color=ACCENT)
    absent = plan_editor(TITLE, [_p("가"), _p("나"), _image()], accent_color=ACCENT)

    assert skipped.actions[:5] == absent.actions[:5]
    assert (skipped.actions[5], absent.actions[5]) == (PasteImage("3"), PasteImage("2"))
    assert skipped.expected is not None
    assert absent.expected is not None
    assert skipped.expected.lines == absent.expected.lines
    assert skipped.expected.blanks == absent.expected.blanks


@pytest.mark.parametrize(
    ("block", "expected"),
    [
        (_em("신청은 5월 1일부터예요.", "5월 1일부터", "bold"), "<p>신청은 <b>5월 1일부터</b>예요.</p>"),
        (
            _em("늦으면 못 받아요.", "못 받아요", "accent"),
            f'<p>늦으면 <b><span style="color:{ACCENT}">못 받아요</span></b>.</p>',
        ),
        (_em("소득 A<B 인 가구", "A<B", "bold"), "<p>소득 <b>A&lt;B</b> 인 가구</p>"),
        (_em("30일\n다시 30일", "30일", "bold"), "<p><b>30일</b></p><p>다시 30일</p>"),
        (_em("30일까지", "31일", "bold"), "<p>30일까지</p>"),
    ],
    ids=["bold", "accent", "escaped", "first_line_only", "not_in_text"],
)
def test_emphasis_is_pasted_as_bold_or_accent(block: ParagraphBlock, expected: str) -> None:
    plain = ParagraphBlock.model_validate(block.model_dump() | {"emphasis": []})

    plan = plan_editor(TITLE, [block], accent_color=ACCENT)

    paste = next(action for action in plan.actions if isinstance(action, PasteHtml))
    assert paste.html == expected
    assert plan.expected == plan_editor(TITLE, [plain], accent_color=ACCENT).expected


def test_empty_post_has_only_title_and_title_card() -> None:
    plan = plan_editor(TITLE, [], accent_color=ACCENT)

    assert plan.actions == (*START, TITLE_ALIGN)
    assert plan.expected is not None
    assert plan.expected.lines == ()
    assert plan.expected.blanks == 1


def test_line_breaks_are_br_in_quote_and_list_but_heading_is_one_line() -> None:
    quote = QuoteBlock(type="quote", text="가\n나", source_ids=[], style="default")
    items = ListBlock(type="list", items=["하나\n둘", "셋"], ordered=False, source_ids=[])

    plan = plan_editor(TITLE, [_p(), quote, _p(), _h("위\n아래"), _p(), items, _p()], accent_color=ACCENT)

    pasted = [action.html for action in plan.actions if isinstance(action, PasteHtml)]
    assert "<blockquote>가<br>나</blockquote>" in pasted[1]
    assert "<ul><li>하나<br>둘</li><li>셋</li></ul>" in pasted[3]
    assert TypeHeading("위 아래", enter_before=True, left_first=False, blank_before=True) in plan.actions
    assert plan.expected is not None
    assert plan.expected.lines[1:3] == ("가", "나")


def test_untested_shape_gets_reasons_and_no_actions() -> None:
    first = plan_editor(TITLE, [_h(), _p()], accent_color=ACCENT)
    shifted = plan_editor(TITLE, [_p(), _sticker(), _h(), _image()], skip={1}, accent_color=ACCENT)

    assert first.actions == ()
    assert first.expected is None
    assert any(reason.startswith("블록 0(heading)") for reason in first.problems)
    assert any(reason.startswith("블록 3(image)") for reason in shifted.problems)


ALPHABET: dict[str, Callable[[], Block]] = {
    "P": lambda: _p("문단"),
    "C": lambda: _p("가운데", "center"),
    "H": lambda: _h(),
    "L": lambda: ListBlock(type="list", items=["항목"], ordered=False, source_ids=[]),
    "Q": lambda: QuoteBlock(type="quote", text="인용", source_ids=[], style="default"),
    "T": lambda: _table(caption="표 설명"),
    "D": lambda: DIVIDER,
    "I": lambda: _image("illustration", "설명"),
    "S": lambda: _sticker(),
    "X": lambda: DisclaimerBlock(type="disclaimer", text="고지"),
}
MAX_LENGTH = 4


def _is_picture(block: Block) -> bool:
    return isinstance(block, ImageBlock | StickerBlock)


def _editor_lines(block: Block) -> list[str]:
    if _is_picture(block):
        return []
    if isinstance(block, HeadingBlock):
        return [" ".join(block.text_lines())]
    return block.text_lines()


def _blanks_by_rule(blocks: list[Block]) -> int:
    between = sum(
        not (_is_picture(before) or _is_picture(after))
        and not (isinstance(before, DividerBlock) and isinstance(after, HeadingBlock))
        and not (isinstance(before, HeadingBlock) and isinstance(after, TableBlock))
        for before, after in itertools.pairwise(blocks)
    )
    ends_with_picture = not blocks or _is_picture(blocks[-1])
    return between + ends_with_picture


@pytest.mark.parametrize("length", range(1, MAX_LENGTH + 1))
def test_every_accepted_shape_has_a_plan(length: int) -> None:
    for symbols in itertools.product(ALPHABET, repeat=length):
        blocks = [ALPHABET[symbol]() for symbol in symbols]
        reasons = order_problems(list(enumerate(blocks)))

        plan = plan_editor(TITLE, blocks, accent_color=ACCENT)

        shape = "".join(symbols)
        if reasons:
            assert plan.problems == tuple(reasons), shape
            assert plan.actions == (), shape
            continue
        assert plan.expected is not None, shape
        assert plan.expected.lines == tuple(line for block in blocks for line in _editor_lines(block)), shape
        assert plan.expected.blanks == _blanks_by_rule(blocks), shape
        counts = plan.expected.components
        assert counts["se-sectionTitle"] == symbols.count("H"), shape
        assert counts["se-quotation"] == symbols.count("Q"), shape
        assert counts["se-horizontalLine"] == symbols.count("D"), shape
        assert counts["se-table"] == symbols.count("T"), shape
        assert counts["se-image"] == 1 + symbols.count("I"), shape
        assert counts["se-sticker"] == symbols.count("S"), shape
