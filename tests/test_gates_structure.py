"""글 모양 검사 — 블록 순서 · 빈 블록 · 표 · 고지문 · 일러스트 · 차트 · 스티커 · 길이 (DESIGN §7.3)."""

from typing import Any

import pytest

from blog_auto.config import Topic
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
    return check_structure(draft, fmt=fmt, **options)


def test_tested_editor_shapes_pass() -> None:
    """에디터에서 시험한 모양만으로 된 글은 통과한다.

    Given: 문단 → 소제목 → 문단 → 표 → 문단 → 구분선 → 소제목 → 문단 → 일러스트 → 목록 → 문단 → 구분선 → 문단 → 고지문
    When: finance 형식으로 검사하면
    Then: 사유 없음
    """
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
    """에디터에서 시험하지 않은 모양은 그 블록 번호로 실패한다 (write.md 「블록을 놓는 순서」).

    Given: 순서 규칙을 하나씩 어긴 블록 목록
    When: 순서를 검사하면
    Then: 어긴 블록 번호가 사유에 있다
    """
    reasons = order_problems(list(enumerate(blocks)))

    assert any(reason.startswith(f"블록 {index}(") for reason in reasons)


def test_finance_needs_disclaimer_last() -> None:
    """재테크 글은 마지막 블록이 고지문이어야 하고, 다른 형식은 그 조건이 없다 (D06).

    Given: 고지문이 없는 같은 글
    When: finance · economy 로 검사하면
    Then: finance 만 실패
    """
    draft = _draft([_p(), _h(), _p()])

    assert any("고지문" in reason for reason in _check(draft, "finance"))
    assert _check(draft, "economy") == []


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
    """썸네일 문구는 정확히 두 줄, 줄마다 상한(공백 포함) 이하 — 경계는 상한과 같은 길이 (D127).

    Given: 10자 · 11자 · 공백 포함 11자 · 한 줄 · 세 줄 · 빈 줄인 썸네일 문구, 상한 10
    When: 글 모양을 검사하면
    Then: 10자는 통과, 나머지는 그 줄 · 줄 수를 알리는 사유
    """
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
    """경계: 에디터 표는 최대 3열 — 4열은 모바일에서 가로로 밀려 재작성 사유다 (D121).

    Given: 3열 · 4열 표가 든 글
    When: 글 모양을 검사하면
    Then: 3열은 통과, 4열은 그 블록 번호와 「4열」 사유
    """
    reasons = _check(_draft([_p(), _wide_table(columns), _p()]))

    if passes:
        assert reasons == []
    else:
        assert any(reason.startswith("블록 1(table): 표가 4열") for reason in reasons), reasons


def test_wide_table_edited_by_a_person_can_still_be_saved() -> None:
    """사람이 post.json 을 고쳐 4열로 둔 표는 저장 전 모양 검사에 걸리지 않는다 — 열 수는 작성 검사에서만 본다.

    Given: 4열 표가 든 블록 목록
    When: 저장 전 모양 검사(check_editor_shape)를 하면
    Then: 사유 없음
    """
    assert check_editor_shape([_p(), _wide_table(4), _p()]) == []


def test_illustrations_up_to_the_limit() -> None:
    """경계: 일러스트는 상한 개수까지만.

    Given: 일러스트 2개인 글
    When: 상한 2 · 1 로 검사하면
    Then: 2 는 통과, 1 은 실패
    """
    draft = _draft([_p(), _image(), _p(), _image(), _p()])

    assert _check(draft, illustration_max=2) == []
    assert any("일러스트가 2개" in reason for reason in _check(draft, illustration_max=1))


def test_chart_must_use_offered_series() -> None:
    """차트는 넘겨 준 차트 데이터의 series_id 로만 — 모델이 지어낸 데이터로 그리지 않게.

    Given: base_rate 차트와 usd_krw 차트, 넘겨 준 것은 base_rate 뿐
    When: 검사하면
    Then: usd_krw 블록만 실패
    """
    draft = _draft([_p(), _image("chart", "base_rate"), _p(), _image("chart", "usd_krw"), _p()])

    reasons = _check(draft)

    assert len(reasons) == 1
    assert "usd_krw" in reasons[0]


def test_sticker_needs_a_mapped_emotion() -> None:
    """스티커는 매핑된 감정만 — 매핑이 비면 스티커를 쓸 수 없다.

    Given: 스티커 「반가움」이 든 글
    When: 쓸 수 있는 감정이 없을 때 · 「반가움」이 있을 때 검사하면
    Then: 앞만 실패
    """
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
    """경계: 빈 문단 · 빈 목록 항목 · 칸 수가 머리행과 다른 표 · 행 없는 표는 실패다.

    Given: 그런 블록 하나 (앞뒤는 문단)
    When: 검사하면
    Then: 그 사유
    """
    reasons = _check(_draft([_p(), block, _p()]))

    assert any(word in reason for reason in reasons)


def test_body_length_excludes_tables_and_images() -> None:
    """본문 길이는 표 · 이미지 캡션을 빼고 공백을 포함해 센다 — 범위의 양 끝은 통과.

    Given: 문단 「가나 다」(4자) · 표 · 문단 「라」(1자) · 캡션 있는 이미지
    When: 길이를 재고 5 ~ 5 · 6 ~ 9 로 검사하면
    Then: 길이 5, 앞은 통과, 뒤는 실패
    """
    image = ImageBlock(type="image", kind="illustration", spec="그림", alt="a", caption="캡션은 세지 않음")
    draft = _draft([_p("가나 다"), _table(), _p("라"), image])

    assert body_length(draft) == 5
    assert _check(draft, length_min=5, length_max=5) == []
    assert any("본문이 5자" in reason for reason in _check(draft, length_min=6, length_max=9))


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
    """태그는 발행 창 태그 칸에 글자 + Enter 로 그대로 친다 — 공백 · # 이 있거나 빈 태그면 재작성 사유 (D137).

    Given: 공백이 든 태그 · # 로 시작하는 태그 · 빈 태그
    When: 글 모양을 검사하면
    Then: 사유 하나에 그 태그가 보인다
    """
    draft = _draft([ParagraphBlock(type="paragraph", text="문단", align="left", source_ids=[], emphasis=[])])

    reasons = _check(draft.model_copy(update={"tags": tags}))

    assert len(reasons) == 1
    assert word in reasons[0]


def test_plain_tags_pass() -> None:
    """경계: 공백 · # 없는 태그는 통과한다.

    Given: 「근로장려금」 · 「2026연말정산」
    When: 글 모양을 검사하면
    Then: 사유 없음
    """
    draft = _draft([ParagraphBlock(type="paragraph", text="문단", align="left", source_ids=[], emphasis=[])])

    assert _check(draft.model_copy(update={"tags": ["근로장려금", "2026연말정산"]})) == []
