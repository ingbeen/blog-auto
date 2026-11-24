"""에디터 동작 계획 — 시험한 모양(docs/EDITOR_NOTES.md 6 · 7절, docs/POC.md P12)과 D100 · D101 을 동작으로 옮긴다.

기대값은 에디터에서 시험한 모양에서 가져온다: 제목 카드 뒤 첫 문단은 Enter 없이, 이미지 · 스티커는 앞뒤 Enter 없이,
가운데 정렬 뒤 새 문단은 왼쪽으로 되돌림, 구분선은 앞뒤 문단과 한 번에, 빈 줄은 블록 사이에만.
"""

import itertools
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
START = (TypeTitle(TITLE), FocusBody(), PasteImage(TITLE_CARD_KEY))
# 글을 다 쓴 뒤 이미지 · 스티커를 가운데로 (D57) — 제목 카드는 모든 글에 있다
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
    """제목 → 본문 자리표시 → 제목 카드(대표) → 첫 문단은 Enter 없이, 블록 안 줄은 빈 줄 없이 붙인다 (P11 · D100).

    Given: 두 줄 문단 하나
    When: 계획하면
    Then: 제목 · 본문 커서 · 제목 카드 뒤 붙여넣기 한 번, 대조 기준은 두 줄 · 빈 문단 0 · 이미지는 제목 카드만
    """
    plan = plan_editor(TITLE, [_p("가\n나")])

    assert plan.actions == (*START, _paste("<p>가</p><p>나</p>", "가\n나", enter=False), TITLE_ALIGN)
    assert plan.expected is not None
    assert plan.expected.lines == ("가", "나")
    assert plan.expected.blanks == 0
    assert plan.expected.images == (TITLE_CARD,)


def test_blank_line_between_blocks() -> None:
    """빈 줄은 블록 사이에 하나 — 소제목 앞은 Enter 두 번, 붙여넣기 묶음은 빈 문단으로 시작 (D100 · P12).

    Given: 문단 → 소제목 → 문단
    When: 계획하면
    Then: 소제목 앞 빈 줄(Enter 한 번 더) · 뒤 문단은 빈 문단으로 시작하는 붙여넣기, 빈 문단 2
    """
    plan = plan_editor(TITLE, [_p("앞"), _h("소제목"), _p("뒤")])

    assert plan.actions[3:] == (
        _paste("<p>앞</p>", "앞", enter=False),
        TypeHeading("소제목", enter_before=True, left_first=False, blank_before=True),
        _paste(f"{BLANK}<p>뒤</p>", "뒤", enter=True),
        TITLE_ALIGN,
    )
    assert plan.expected is not None
    assert plan.expected.blanks == 2


def test_table_caption_and_following_paragraph_in_one_paste() -> None:
    """에디터 표는 캡션(표 바로 아래 회색 문단, D101)과 뒤 문단까지 한 번에 붙여넣는다 (P12).

    Given: 문단 → 캡션 있는 에디터 표 → 문단
    When: 계획하면
    Then: 표 묶음 붙여넣기 하나가 빈 문단 · 표 · 캡션 · 빈 문단 · 뒤 문단 순서, 본문 줄은 머리행 · 칸 · 캡션 · 뒤 문단
    """
    plan = plan_editor(TITLE, [_p("앞"), _table(caption="표 설명"), _p("뒤")])

    group = [action for action in plan.actions if isinstance(action, PasteHtml)][-1]
    assert group.html.startswith(f"{BLANK}<table")
    assert '</table><p><span style="color:#777777">표 설명</span></p>' in group.html
    assert group.html.endswith(f"{BLANK}<p>뒤</p>")
    assert plan.expected is not None
    assert plan.expected.lines == ("앞", "항목", "내용", "대상", "청년", "표 설명", "뒤")
    assert plan.expected.components["se-table"] == 1


def test_table_right_after_heading_has_no_blank_line_before_it() -> None:
    """소제목 바로 뒤 에디터 표는 빈 줄 없이 붙인다 — 표 뒤 · 다른 블록 사이 빈 줄은 그대로 (D117).

    Given: 문단 → 소제목 → 캡션 있는 에디터 표 → 문단
    When: 계획하면
    Then: 표 묶음은 Enter 뒤 빈 문단 없이 표로 시작, 표 뒤 문단 앞에는 빈 문단, 빈 문단은 소제목 앞 · 표 뒤 둘
    """
    plan = plan_editor(TITLE, [_p("앞"), _h("표로 보기"), _table(caption="표 설명"), _p("뒤")])

    group = [action for action in plan.actions if isinstance(action, PasteHtml)][-1]
    assert group.enter_before is True
    assert group.html.startswith("<table")
    assert group.html.endswith(f"{BLANK}<p>뒤</p>")
    assert plan.expected is not None
    assert plan.expected.blanks == 2


def test_centered_paragraph_then_back_to_left() -> None:
    """가운데 정렬은 다음 문단으로 이어져 새 문단을 왼쪽으로 되돌린 뒤 쓴다 — 문단 · 소제목 모두 (P6).

    Given: 가운데 문단 → 문단, 가운데 문단 → 소제목
    When: 계획하면
    Then: 뒤 블록이 왼쪽 되돌림을 갖는다
    """
    paragraph = plan_editor(TITLE, [_p("가운데", "center"), _p("왼쪽")])
    heading = plan_editor(TITLE, [_p("가운데", "center"), _h()])

    assert paragraph.actions[3:] == (
        _paste('<p style="text-align:center">가운데</p>', "가운데", enter=False),
        _paste(f"{BLANK}<p>왼쪽</p>", "왼쪽", enter=True, left=True),
        TITLE_ALIGN,
    )
    assert heading.actions[-2] == TypeHeading("소제목", enter_before=True, left_first=True, blank_before=True)


def test_divider_then_heading_pasted_together_without_blank_after_divider() -> None:
    """구분선은 앞 문단 · 뒤 소제목과 한 번에, 구분선 뒤에는 빈 줄을 넣지 않는다 — 에디터가 지운다 (P11 · P12).

    Given: 문단 → 구분선 → 소제목 → 문단
    When: 계획하면
    Then: 「문단 · 빈 줄 · 구분선 · 소제목」 붙여넣기 뒤 마지막 문단을 소제목으로, 다음 문단은 빈 줄로 시작
    """
    plan = plan_editor(TITLE, [_p("앞"), DIVIDER, _h("소제목"), _p("뒤")])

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
    """구분선 앞뒤가 문단이면 양쪽에 빈 줄 (P12 — 구분선 뒤 문단 앞 빈 줄은 남는다).

    Given: 문단 → 구분선 → 문단
    When: 계획하면
    Then: 붙여넣기 한 번에 빈 문단 2
    """
    plan = plan_editor(TITLE, [_p("앞"), DIVIDER, _p("뒤")])

    assert plan.actions[3:] == (_paste(f"<p>앞</p>{BLANK}<hr>{BLANK}<p>뒤</p>", "앞\n뒤", enter=False), TITLE_ALIGN)


def test_pictures_without_enter_or_blank_and_finishing_steps_last() -> None:
    """이미지 · 스티커는 문단 뒤에 Enter · 빈 줄 없이, 글을 다 쓴 뒤 AI 활용 설정 → 사진 설명 → 가운데 정렬
    (P6 · P12 · D41 · D101 · D57).

    Given: 문단 → 캡션 있는 일러스트 → 소제목 → 문단 → 스티커 → 문단 → 캡션 없는 차트 → 문단
    When: 계획하면
    Then: 그림 뒤 블록은 Enter 없이, 끝에 일러스트(이미지 1)의 AI 활용 설정 다음 사진 설명
          (설명 칸에 커서가 있으면 그 토글이 숨는다 — [실측] 2026-11-19), 그 뒤 이미지 · 스티커를 넣은 순서대로 가운데
    """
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

    plan = plan_editor(TITLE, blocks)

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


def _quote(text: str, style: str) -> QuoteBlock:
    return QuoteBlock.model_validate({"type": "quote", "text": text, "source_ids": [], "style": style})


def test_bubble_quote_is_pasted_as_a_quote_and_switched_after_everything() -> None:
    """말풍선 인용구는 따옴표 인용구로 붙여넣고, 글을 다 쓴 뒤(가운데 정렬 다음) 모양 도구막대에서 말풍선으로 바꾼다 —
    인용구에서 빠져나와 다음 문단을 쓰는 일이 없게 (D126 · P19).

    Given: 문단 → 따옴표 인용구 → 문단 → 말풍선 인용구 → 문단
    When: 계획하면
    Then: 두 인용구 모두 <blockquote> 로 붙여넣고, 맨 끝에 두 번째 인용구(순번 1)만 바꾸기, 기대 모양은 순서대로
          default · quotation_bubble
    """
    blocks: list[Block] = [_p("앞"), _quote("공식", "default"), _p("가"), _quote("핵심", "bubble"), _p("나")]

    plan = plan_editor(TITLE, blocks)

    assert plan.expected is not None
    pasted = "".join(action.html for action in plan.actions if isinstance(action, PasteHtml))
    assert pasted.count("<blockquote>") == 2
    assert plan.actions[-2:] == (TITLE_ALIGN, BubbleQuote(1))
    assert plan.expected.quote_layouts == ("default", "quotation_bubble")


def test_default_quotes_need_no_switch() -> None:
    """경계: 따옴표 인용구만 있으면 바꾸는 동작이 없다 — 지금까지의 글과 같은 동작.

    Given: 문단 → 따옴표 인용구 → 문단
    When: 계획하면
    Then: 바꾸기 동작 없음, 기대 모양 default 하나
    """
    plan = plan_editor(TITLE, [_p("앞"), _quote("공식", "default"), _p("뒤")])

    assert plan.expected is not None
    assert not any(isinstance(action, BubbleQuote) for action in plan.actions)
    assert plan.expected.quote_layouts == ("default",)


def test_skipped_sticker_plans_as_if_it_was_never_there() -> None:
    """경계: 못 고른 스티커를 빼면 그 스티커가 없던 글과 같은 동작이고, 다른 블록 번호는 그대로다.

    Given: 문단 → 스티커 → 문단 → 일러스트 (스티커를 뺌), 스티커 없이 같은 글
    When: 계획하면
    Then: 일러스트 앞까지 동작이 같고, 이미지 키는 원래 블록 번호 3(없던 글은 2), 대조 기준의 줄 · 빈 문단이 같음
    """
    skipped = plan_editor(TITLE, [_p("가"), _sticker(), _p("나"), _image()], skip={1})
    absent = plan_editor(TITLE, [_p("가"), _p("나"), _image()])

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
            '<p>늦으면 <b><span style="color:#D9381E">못 받아요</span></b>.</p>',
        ),
        (_em("소득 A<B 인 가구", "A<B", "bold"), "<p>소득 <b>A&lt;B</b> 인 가구</p>"),
        (_em("30일\n다시 30일", "30일", "bold"), "<p><b>30일</b></p><p>다시 30일</p>"),
        (_em("30일까지", "31일", "bold"), "<p>30일까지</p>"),
    ],
    ids=["bold", "accent", "escaped", "first_line_only", "not_in_text"],
)
def test_emphasis_is_pasted_as_bold_or_accent(block: ParagraphBlock, expected: str) -> None:
    """강조는 붙여넣기 HTML 에서 굵게 · 굵게 + 강조색으로 감싼다 — 본문 대조 줄은 강조 없는 글과 같다 (D125 · P6).

    Given: 굵게 · 강조색 · 꺾쇠가 든 조각 · 두 줄에 나오는 조각 · 본문에 없는 조각(사람이 고친 post.json)
    When: 계획하면
    Then: 첫 붙여넣기가 기대한 문단 HTML, 대조 기준의 줄은 강조를 뺀 같은 글과 같다
    """
    plain = ParagraphBlock.model_validate(block.model_dump() | {"emphasis": []})

    plan = plan_editor(TITLE, [block])

    paste = next(action for action in plan.actions if isinstance(action, PasteHtml))
    assert paste.html == expected
    assert plan.expected == plan_editor(TITLE, [plain]).expected


def test_empty_post_has_only_title_and_title_card() -> None:
    """경계: 블록이 없으면 제목 · 제목 카드만 — 제목 카드 아래 커서가 있던 빈 문단 하나가 남는다.

    Given: 블록 0개
    When: 계획하면
    Then: 시작 동작 셋과 제목 카드 가운데 정렬, 본문 줄 없음, 빈 문단 1
    """
    plan = plan_editor(TITLE, [])

    assert plan.actions == (*START, TITLE_ALIGN)
    assert plan.expected is not None
    assert plan.expected.lines == ()
    assert plan.expected.blanks == 1


def test_line_breaks_inside_quote_heading_and_list_item() -> None:
    """인용구 · 목록 항목 안 줄바꿈은 <br>, 소제목은 키 입력이라 한 줄로 — 대조 줄은 text_lines 와 같게.

    Given: 두 줄 인용구 + 뒤 문단, 두 줄 소제목, 두 줄 항목이 든 목록 + 뒤 문단
    When: 계획하면
    Then: <br> 로 이어 붙이고, 소제목은 공백으로 이은 한 줄
    """
    quote = QuoteBlock(type="quote", text="가\n나", source_ids=[], style="default")
    items = ListBlock(type="list", items=["하나\n둘", "셋"], ordered=False, source_ids=[])

    plan = plan_editor(TITLE, [_p(), quote, _p(), _h("위\n아래"), _p(), items, _p()])

    pasted = [action.html for action in plan.actions if isinstance(action, PasteHtml)]
    assert "<blockquote>가<br>나</blockquote>" in pasted[1]
    assert "<ul><li>하나<br>둘</li><li>셋</li></ul>" in pasted[3]
    assert TypeHeading("위 아래", enter_before=True, left_first=False, blank_before=True) in plan.actions
    assert plan.expected is not None
    assert plan.expected.lines[1:3] == ("가", "나")


def test_untested_shape_gets_reasons_and_no_actions() -> None:
    """시험하지 않은 모양이면 브라우저 전에 멈출 수 있게 동작 없이 사유만 — 사유의 블록 번호는 원래 번호다.

    Given: 소제목으로 시작하는 글, 스티커를 빼면 소제목 뒤에 일러스트가 오는 글
    When: 계획하면
    Then: 동작 · 대조 기준 없음, 사유에 블록 0 · 블록 3
    """
    first = plan_editor(TITLE, [_h(), _p()])
    shifted = plan_editor(TITLE, [_p(), _sticker(), _h(), _image()], skip={1})

    assert first.actions == ()
    assert first.expected is None
    assert any(reason.startswith("블록 0(heading)") for reason in first.problems)
    assert any(reason.startswith("블록 3(image)") for reason in shifted.problems)


# ---------------------------------------------------------------- 07 검사가 받는 모양이면 언제나 계획이 있다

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
    # 에디터 본문에 보이는 줄 — 그림 안 글자 · 사진 설명은 빼고, 소제목은 한 줄로
    if _is_picture(block):
        return []
    if isinstance(block, HeadingBlock):
        return [" ".join(block.text_lines())]
    return block.text_lines()


def _blanks_by_rule(blocks: list[Block]) -> int:
    # D100 — 이웃한 두 블록 사이마다 하나, 그림 앞뒤와 「구분선 → 소제목」 · 「소제목 → 에디터 표」(D117)는 없음
    between = sum(
        not (_is_picture(before) or _is_picture(after))
        and not (isinstance(before, DividerBlock) and isinstance(after, HeadingBlock))
        and not (isinstance(before, HeadingBlock) and isinstance(after, TableBlock))
        for before, after in itertools.pairwise(blocks)
    )
    # 그림(제목 카드 포함)으로 끝나면 커서가 있던 빈 문단이 남는다 (docs/EDITOR_NOTES.md 7절)
    ends_with_picture = not blocks or _is_picture(blocks[-1])
    return between + ends_with_picture


@pytest.mark.parametrize("length", range(1, MAX_LENGTH + 1))
def test_every_accepted_shape_has_a_plan(length: int) -> None:
    """07 검사(블록 순서)가 받는 모양이면 동작 계획이 언제나 만들어지고, 대조 기준이 규칙과 맞는다.

    규칙을 넓히고 계획을 고치지 않으면 여기서 「내부 불변조건 위반」으로 걸린다 — 두 벌이 갈라지지 않게.

    Given: 블록 10종으로 만든 길이 length 의 모든 배열
    When: 계획하면
    Then: 검사 사유가 없으면 계획이 있고 본문 줄 · 빈 문단 · 컴포넌트 수가 규칙대로, 사유가 있으면 동작 없이 같은 사유
    """
    for symbols in itertools.product(ALPHABET, repeat=length):
        blocks = [ALPHABET[symbol]() for symbol in symbols]
        reasons = order_problems(list(enumerate(blocks)))

        plan = plan_editor(TITLE, blocks)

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
