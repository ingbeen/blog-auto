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

RESPONSE_MODELS: tuple[type[BaseModel], ...] = (SelectResult, Research, PostDraft, FactCheck, Illustration)


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _keys(item)}
    return set()


def test_response_schemas_have_no_discriminator_keyword() -> None:
    offenders = [model.__name__ for model in RESPONSE_MODELS if "discriminator" in _keys(model.model_json_schema())]

    assert offenders == []


def test_blocks_validate_into_their_own_type() -> None:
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
    "title_card_palette": {"background": "#1F3A5F", "accent": "#F2C14E"},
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
        (PostPackage, PACKAGE, "title_card_palette"),
    ],
    ids=["paragraph_emphasis", "quote_style", "package_thumbnail", "package_title_card_palette"],
)
def test_newer_fields_are_required_and_old_shapes_are_refused(
    model: type[BaseModel], value: dict[str, Any], missing: str
) -> None:
    without = {key: item for key, item in value.items() if key != missing}

    assert missing in model.model_json_schema()["required"]
    model.model_validate(value)
    with pytest.raises(ValidationError, match=missing):
        model.model_validate(without)


def test_draft_has_no_sources_but_package_does() -> None:
    assert "sources" not in PostDraft.model_json_schema()["properties"]
    assert "sources" in PostPackage.model_json_schema()["properties"]


def test_old_package_table_with_render_still_loads() -> None:
    table = TableBlock.model_validate(
        {"type": "table", "headers": ["a"], "rows": [["1"]], "caption": None, "render": "native", "source_ids": []}
    )

    assert table.text_lines() == ["a", "1"]


def test_text_lines_are_what_a_reader_sees() -> None:
    paragraph = ParagraphBlock(type="paragraph", text="첫 줄\n\n  둘째   줄 ", align="left", source_ids=[], emphasis=[])
    table = TableBlock(type="table", headers=["항목", "값"], rows=[["금리", "3%"]], caption="기준", source_ids=[])
    image = ImageBlock(type="image", kind="illustration", spec="그릴 내용", alt="대체", caption=None)

    assert paragraph.text_lines() == ["첫 줄", "둘째 줄"]
    assert table.text_lines() == ["항목", "값", "금리", "3%", "기준"]
    assert image.text_lines() == []
    assert DividerBlock(type="divider").text_lines() == []
