from typing import Any

import pytest

from blog_auto.config import REPO_ROOT, Topic, load_settings
from blog_auto.gates.structure import body_length, check_editor_shape, check_structure, order_problems
from blog_auto.models import (
    Block,
    DisclaimerBlock,
    DividerBlock,
    HeadingBlock,
    ImageBlock,
    ListBlock,
    ParagraphBlock,
    PostDraft,
    StickerBlock,
    TableBlock,
)


def _p(text: str = "문단", align: str = "left") -> ParagraphBlock:
    return ParagraphBlock.model_validate(
        {"type": "paragraph", "text": text, "align": align, "source_ids": [], "emphasis": []}
    )


def _h(text: str = "소제목") -> HeadingBlock:
    return HeadingBlock(type="heading", text=text)


def _table(rows: list[list[str]] | None = None) -> TableBlock:
    return TableBlock.model_validate(
        {
            "type": "table",
            "headers": ["항목", "내용"],
            "rows": rows if rows is not None else [["대상", "청년"]],
            "caption": None,
            "source_ids": [],
        }
    )


def _image(kind: str = "illustration", spec: str = "신청 절차 3단계") -> ImageBlock:
    return ImageBlock.model_validate({"type": "image", "kind": kind, "spec": spec, "alt": "그림", "caption": None})


DIVIDER = DividerBlock(type="divider")
LIST = ListBlock(type="list", items=["하나", "둘"], ordered=True, source_ids=[])
DISCLAIMER = DisclaimerBlock(type="disclaimer", text="투자를 권유하지 않습니다.")
FORMATS = load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", REPO_ROOT / "config" / "missing.env").formats


def _draft(blocks: list[Block], thumbnail: tuple[str, ...] = ("근로장려금", "5월에 신청")) -> PostDraft:
    return PostDraft(
        title="t", title_candidates=[], thumbnail_lines=list(thumbnail), tags=[], summary="s", blocks=blocks
    )


def _check(draft: PostDraft, fmt: Topic = "policy", **overrides: Any) -> list[str]:
    options: dict[str, Any] = {
        "illustration_max": 1,
        "chart_series": ("base_rate",),
        "sticker_emotions": (),
        "length_min": 1,
        "length_max": 10_000,
        "thumbnail_line_chars_max": 10,
        "table_columns_max": 3,
    }
    options.update(overrides)
    return check_structure(draft, fmt=fmt, fmt_config=FORMATS[fmt], **options)


def test_tested_editor_shapes_pass() -> None:
    blocks: list[Block] = [_p(), _h(), _p(), _table(), _p(), DIVIDER, _h(), _p(), _image(), LIST, _p(), DIVIDER, _p()]

    assert _check(_draft([*blocks, DISCLAIMER]), "finance") == []


@pytest.mark.parametrize(
    ("blocks", "index"),
    [
        ([_h(), _p()], 0),
        ([_p(), _table(), _h()], 1),
        ([_p(), LIST, _p(align="center")], 1),
        ([_p(), _h(), DIVIDER, _p()], 2),
        ([_p(), DIVIDER], 1),
        ([_p(), _h(), _image()], 2),
        ([_p(align="center"), _image()], 1),
    ],
    ids=[
        "first_is_heading",
        "table_then_heading",
        "list_then_centered",
        "divider_after_heading",
        "divider_last",
        "image_after_heading",
        "image_after_centered",
    ],
)
def test_untested_shapes_fail_at_their_block(blocks: list[Block], index: int) -> None:
    reasons = order_problems(list(enumerate(blocks)))

    assert any(reason.startswith(f"블록 {index}(") for reason in reasons)


@pytest.mark.parametrize("fmt", ["finance", "realestate"])
def test_finance_and_realestate_need_disclaimer_last(fmt: Topic) -> None:
    draft = _draft([_p(), _h(), _p()])

    assert any("고지문" in reason for reason in _check(draft, fmt))


@pytest.mark.parametrize("fmt", ["policy", "economy"])
def test_policy_and_economy_pass_without_disclaimer(fmt: Topic) -> None:
    draft = _draft([_p(), _h(), _p()])

    assert _check(draft, fmt) == []


@pytest.mark.parametrize(
    ("thumbnail", "word"),
    [
        (("가" * 10, "나"), None),
        (("가" * 11, "나"), "1줄 「가가가가가가가가가가가」이 11자"),
        (("가", "나 " * 5 + "다"), "2줄"),
        (("하나뿐",), "1줄입니다"),
        (("가", "나", "다"), "3줄입니다"),
        (("가", "  "), "2줄이 비었습니다"),
    ],
    ids=["ten_chars", "eleven_chars", "spaces_count", "one_line", "three_lines", "blank_line"],
)
def test_thumbnail_is_two_lines_within_the_limit(thumbnail: tuple[str, ...], word: str | None) -> None:
    reasons = _check(_draft([_p()], thumbnail))

    if word is None:
        assert reasons == []
    else:
        assert any(word in reason for reason in reasons), reasons


def _wide_table(columns: int) -> TableBlock:
    return TableBlock(
        type="table",
        headers=[f"머리{number}" for number in range(columns)],
        rows=[["값"] * columns],
        caption=None,
        source_ids=[],
    )


@pytest.mark.parametrize(("columns", "passes"), [(3, True), (4, False)])
def test_table_is_at_most_three_columns(columns: int, passes: bool) -> None:
    reasons = _check(_draft([_p(), _wide_table(columns), _p()]))

    if passes:
        assert reasons == []
    else:
        assert any(reason.startswith("블록 1(table): 표가 4열") for reason in reasons), reasons


def test_wide_table_edited_by_a_person_can_still_be_saved() -> None:
    assert check_editor_shape([_p(), _wide_table(4), _p()]) == []


def test_illustrations_pass_up_to_the_limit_and_fail_above_it() -> None:
    draft = _draft([_p(), _image(), _p(), _image(), _p()])

    assert _check(draft, illustration_max=2) == []
    assert any("일러스트가 2개" in reason for reason in _check(draft, illustration_max=1))


def test_chart_must_use_offered_series() -> None:
    draft = _draft([_p(), _image("chart", "base_rate"), _p(), _image("chart", "usd_krw"), _p()])

    reasons = _check(draft)

    assert len(reasons) == 1
    assert "usd_krw" in reasons[0]


def test_sticker_needs_a_mapped_emotion() -> None:
    draft = _draft([_p(), StickerBlock(type="sticker", emotion="반가움"), _p()])

    assert len(_check(draft, sticker_emotions=())) == 1
    assert _check(draft, sticker_emotions=("반가움",)) == []


@pytest.mark.parametrize(
    ("block", "word"),
    [
        (_p("   \n "), "글자가 없습니다"),
        (ListBlock(type="list", items=["하나", " "], ordered=False, source_ids=[]), "빈 목록"),
        (_table(rows=[["대상"]]), "칸 수"),
        (_table(rows=[]), "칸 수"),
    ],
    ids=["blank_paragraph", "blank_item", "short_row", "no_rows"],
)
def test_empty_blocks_and_ragged_tables_fail(block: Block, word: str) -> None:
    reasons = _check(_draft([_p(), block, _p()]))

    assert any(word in reason for reason in reasons)


def test_body_length_excludes_spaces_tables_and_images() -> None:
    image = ImageBlock(type="image", kind="illustration", spec="그림", alt="a", caption="캡션은 세지 않음")
    draft = _draft([_p("가나 다"), _table(), _p("라"), image])

    assert body_length(draft) == 4
    assert _check(draft, length_min=4, length_max=4) == []
    assert any("본문이 공백 빼고 4자" in reason for reason in _check(draft, length_min=5, length_max=9))


def test_body_length_is_the_same_however_the_text_is_spaced() -> None:
    spaced = _draft([_p("종합소득세 중간예납은\n11월 말까지 내요")])
    packed = _draft([_p("종합소득세중간예납은\n11월말까지내요")])

    assert body_length(spaced) == body_length(packed)


@pytest.mark.parametrize(
    ("tags", "word"),
    [
        (["근로장려금", "정기 신청"], "정기 신청"),
        (["근로장려금", "#자녀장려금"], "#자녀장려금"),
        (["근로장려금", " "], "빈 태그"),
    ],
    ids=["space", "hash", "empty"],
)
def test_tags_must_be_typeable_into_the_tag_box(tags: list[str], word: str) -> None:
    draft = _draft([ParagraphBlock(type="paragraph", text="문단", align="left", source_ids=[], emphasis=[])])

    reasons = _check(draft.model_copy(update={"tags": tags}))

    assert len(reasons) == 1
    assert word in reasons[0]


def test_tags_without_spaces_or_hash_pass() -> None:
    draft = _draft([ParagraphBlock(type="paragraph", text="문단", align="left", source_ids=[], emphasis=[])])

    assert _check(draft.model_copy(update={"tags": ["근로장려금", "2026연말정산"]})) == []
