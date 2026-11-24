import json
import re
from pathlib import Path
from typing import Any

import pytest

from blog_auto import style_packs
from blog_auto.style_packs import StickerChoice, load_sticker_map


def _write_pack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: Any) -> None:
    pack = tmp_path / "packs" / "tone-a"
    pack.mkdir(parents=True)
    (pack / "sticker_map.json").write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(style_packs, "STYLE_PACKS_DIR", tmp_path / "packs")


def test_mapped_emotions_are_usable_and_carry_their_stickers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_pack(
        tmp_path,
        monkeypatch,
        {
            "emotions": ["반가움", "웃김", "마무리"],
            "map": {
                "반가움": [
                    {"pack": "cafe_001", "item": "cafe_001-1"},
                    {"pack": "motion2d_01", "item": "motion2d_01-12"},
                ],
                "웃김": [],
            },
        },
    )

    stickers = load_sticker_map("tone-a")

    assert stickers.usable_emotions() == ("반가움",)
    assert stickers.choices["반가움"] == (
        StickerChoice(pack="cafe_001", item="cafe_001-1"),
        StickerChoice(pack="motion2d_01", item="motion2d_01-12"),
    )


def test_empty_map_has_no_usable_emotion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_pack(tmp_path, monkeypatch, {"emotions": ["반가움"], "map": {}})

    assert load_sticker_map("tone-a").usable_emotions() == ()


@pytest.mark.parametrize(
    ("content", "word"),
    [
        ({"emotions": ["반가움"], "map": {"반가움": [{"pack": "cafe_001", "item": "cafe_002-1"}]}}, "형식"),
        ({"emotions": ["반가움"], "map": {"반가움": [{"pack": "cafe_001", "item": "cafe_001"}]}}, "형식"),
        ({"emotions": ["반가움"], "map": {"반가움": ["cafe_001-1"]}}, "형식"),
        ({"emotions": ["반가움"], "map": {"반가움": {"pack": "cafe_001", "item": "cafe_001-1"}}}, "목록"),
        ({"emotions": ["반가움"], "map": {"놀람": []}}, "emotions 에 없습니다"),
        ({"emotions": "반가움", "map": {}}, "emotions(목록)"),
        (["반가움"], "emotions(목록)"),
    ],
    ids=[
        "item_of_other_pack",
        "item_without_number",
        "bare_string",
        "not_a_list",
        "unknown_emotion",
        "emotions_not_list",
        "not_an_object",
    ],
)
def test_malformed_map_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: Any, word: str) -> None:
    _write_pack(tmp_path, monkeypatch, content)

    with pytest.raises(ValueError, match=re.escape(word)):
        load_sticker_map("tone-a")
