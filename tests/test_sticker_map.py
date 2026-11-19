"""스티커 매핑 — 감정 → 팩 탭 이름표 · 스티커 이름표 (style_packs/_template/README.md, docs/POC.md P6 · P12).

작성 단계는 쓸 수 있는 감정만, 임시저장은 실제 스티커를 같은 파일에서 읽는다.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from blog_auto.writer import drafting
from blog_auto.writer.drafting import StickerChoice, load_sticker_map


def _write_pack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: Any) -> None:
    pack = tmp_path / "packs" / "tone-a"
    pack.mkdir(parents=True)
    (pack / "sticker_map.json").write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(drafting, "STYLE_PACKS_DIR", tmp_path / "packs")


def test_mapped_emotions_are_usable_and_carry_their_stickers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """매핑이 있는 감정만 쓸 수 있고, 감정마다 고를 스티커 목록을 순서대로 준다 — 빈 목록은 쓰지 않음.

    Given: 감정 셋 — 스티커 둘인 「반가움」, 빈 목록인 「웃김」, 매핑 없는 「마무리」
    When: 읽으면
    Then: 쓸 수 있는 감정은 「반가움」뿐, 그 스티커 둘
    """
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
    """경계: 매핑이 비면(09 전) 쓸 수 있는 감정이 없다 — 07 검사가 스티커 블록을 막는다.

    Given: emotions 만 있고 map 은 빈 표
    When: 읽으면
    Then: 쓸 수 있는 감정 없음
    """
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
    """형식이 틀린 매핑은 읽을 때 거부한다 — 임시저장 도중에 엉뚱한 이름표를 찾지 않게.

    Given: 스티커 이름표가 팩과 안 맞거나 순번이 없거나, 값이 목록이 아니거나, 모르는 감정 · 잘못된 뼈대
    When: 읽으면
    Then: ValueError — 무엇을 고칠지 알리는 말
    """
    _write_pack(tmp_path, monkeypatch, content)

    with pytest.raises(ValueError, match=re.escape(word)):
        load_sticker_map("tone-a")
