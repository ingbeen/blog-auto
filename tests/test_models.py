"""글 작성 모델 — CLI 가 받는 스키마 · 블록 유니온 · 독자가 읽는 글자 (DESIGN §8)."""

from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from blog_auto.models import (
    DisclaimerBlock,
    DividerBlock,
    FactCheck,
    HeadingBlock,
    Illustration,
    ImageBlock,
    ListBlock,
    ParagraphBlock,
    PostDraft,
    PostPackage,
    QuoteBlock,
    Research,
    SelectResult,
    StickerBlock,
    TableBlock,
)

# --json-schema 로 넘기는 응답 모델 (단계마다 하나)
RESPONSE_MODELS: tuple[type[BaseModel], ...] = (SelectResult, Research, PostDraft, FactCheck, Illustration)


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _keys(item)}
    return set()


def test_response_schemas_have_no_discriminator_keyword() -> None:
    """응답 스키마 어디에도 discriminator 키워드가 없다 — CLI 가 strict mode 로 거부한다 ([실측] 2026-11-18 P11).

    Given: 단계마다 --json-schema 로 넘기는 모델
    When: JSON 스키마를 만들면
    Then: 어느 깊이에도 "discriminator" 키가 없다
    """
    offenders = [model.__name__ for model in RESPONSE_MODELS if "discriminator" in _keys(model.model_json_schema())]

    assert offenders == []


def test_blocks_validate_into_their_own_type() -> None:
    """블록은 type 값으로 한 갈래에만 맞는다 — 9종 모두.

    Given: 9종 블록이 든 작성 응답 JSON
    When: PostDraft 로 검증하면
    Then: 블록마다 type 에 맞는 클래스
    """
    blocks: list[dict[str, Any]] = [
        {"type": "paragraph", "text": "문단", "align": "left", "source_ids": [], "emphasis": []},
        {"type": "heading", "text": "소제목"},
        {"type": "list", "items": ["하나"], "ordered": False, "source_ids": []},
        {"type": "quote", "text": "인용", "source_ids": ["s1"], "style": "default"},
        {"type": "divider"},
        {"type": "table", "headers": ["a"], "rows": [["1"]], "caption": None, "source_ids": []},
        {"type": "image", "kind": "chart", "spec": "base_rate", "alt": "차트", "caption": None},
        {"type": "sticker", "emotion": "반가움"},
        {"type": "disclaimer", "text": "고지"},
    ]
    payload = {"title": "t", "title_candidates": [], "thumbnail_lines": ["a", "b"], "tags": [], "summary": "s"}
    payload["blocks"] = blocks

    draft = PostDraft.model_validate(payload)

    assert [type(block) for block in draft.blocks] == [
        ParagraphBlock,
        HeadingBlock,
        ListBlock,
        QuoteBlock,
        DividerBlock,
        TableBlock,
        ImageBlock,
        StickerBlock,
        DisclaimerBlock,
    ]


PACKAGE: dict[str, Any] = {
    "title": "t",
    "title_candidates": [],
    "thumbnail_lines": ["a", "b"],
    "tags": [],
    "summary": "s",
    "blocks": [],
    "sources": [],
    "keyword": "k",
    "format": "policy",
    "search_intent": "의도",
    "tone": "default",
    "variation": {},
    "images": {"title_card": "images/title-card.png"},
    "created_at": "2026-11-19T13:27:00+09:00",
}


@pytest.mark.parametrize(
    ("model", "value", "missing"),
    [
        (
            ParagraphBlock,
            {"type": "paragraph", "text": "문단", "align": "left", "source_ids": [], "emphasis": []},
            "emphasis",
        ),
        (QuoteBlock, {"type": "quote", "text": "핵심", "source_ids": [], "style": "bubble"}, "style"),
        (PostPackage, PACKAGE, "thumbnail_lines"),
    ],
    ids=["paragraph_emphasis", "quote_style", "package_thumbnail"],
)
def test_newer_fields_are_required_and_old_shapes_are_refused(
    model: type[BaseModel], value: dict[str, Any], missing: str
) -> None:
    """문단의 강조 · 인용구의 모양 · 패키지의 썸네일 문구는 스키마에서 필수이고, 그 칸이 없는 옛 모양은 읽지 않는다.

    Given: 칸을 모두 갖춘 값(경계 — 읽힘)과 그 칸 하나를 뺀 값
    When: 스키마의 필수 칸을 보고 각각 읽으면
    Then: 필수 칸에 있고, 갖춘 값은 읽히고, 뺀 값은 ValidationError
    """
    without = {key: item for key, item in value.items() if key != missing}

    assert missing in model.model_json_schema()["required"]
    model.model_validate(value)
    with pytest.raises(ValidationError, match=missing):
        model.model_validate(without)


def test_draft_has_no_sources_but_package_does() -> None:
    """작성 응답은 출처 목록을 옮겨 적지 않는다 — 블록은 리서치 출처 id 를 가리키고, 목록은 패키지에서 코드가 채운다.

    Given: 작성 응답 모델 · 글 패키지 모델
    When: 스키마의 속성을 보면
    Then: PostDraft 에는 sources 가 없고 PostPackage 에는 있다
    """
    assert "sources" not in PostDraft.model_json_schema()["properties"]
    assert "sources" in PostPackage.model_json_schema()["properties"]


def test_old_package_table_with_render_still_loads() -> None:
    """경계: 이미지 표를 지우기 전(D128)의 글 패키지 표에는 render 칸이 있다 — 그래도 읽혀 다시 저장할 수 있다.

    Given: render = "native" 가 든 표 블록
    When: 블록을 읽으면
    Then: 표 블록이 되고 글자는 그대로
    """
    table = TableBlock.model_validate(
        {"type": "table", "headers": ["a"], "rows": [["1"]], "caption": None, "render": "native", "source_ids": []}
    )

    assert table.text_lines() == ["a", "1"]


def test_text_lines_are_what_a_reader_sees() -> None:
    """독자가 읽는 글자 — 줄마다 공백을 하나로, 빈 줄은 버림, 표는 머리행 · 칸 · 캡션, 이미지는 캡션만, 구분선은 없음.

    Given: 빈 줄과 겹친 공백이 든 문단, 캡션 있는 표 · 이미지, 구분선
    When: text_lines 를 보면
    Then: 정리된 줄들
    """
    paragraph = ParagraphBlock(type="paragraph", text="첫 줄\n\n  둘째   줄 ", align="left", source_ids=[], emphasis=[])
    table = TableBlock(type="table", headers=["항목", "값"], rows=[["금리", "3%"]], caption="기준", source_ids=[])
    image = ImageBlock(type="image", kind="illustration", spec="그릴 내용", alt="대체", caption=None)

    assert paragraph.text_lines() == ["첫 줄", "둘째 줄"]
    assert table.text_lines() == ["항목", "값", "금리", "3%", "기준"]
    assert image.text_lines() == []
    assert DividerBlock(type="divider").text_lines() == []
