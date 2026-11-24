"""스타일 팩 — `style_packs/<팩>/` 의 파일 읽기와 스티커 매핑(`sticker_map.json`).

작성(쓸 수 있는 감정)과 임시저장(실제 스티커) · 스티커 패널 확인이 같은 매핑을 읽는다.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from blog_auto.config import REPO_ROOT

STYLE_PACKS_DIR = REPO_ROOT / "style_packs"
STICKER_ITEM = re.compile(r"^(?P<pack>[A-Za-z0-9_]+)-\d+$")


@dataclass(frozen=True)
class StickerChoice:
    pack: str  # 스티커 패널의 팩 탭 이름표 (예: cafe_001)
    item: str  # 스티커 이름표 <팩>-<순번> (예: cafe_001-1) — docs/POC.md P6


@dataclass(frozen=True)
class StickerMap:
    emotions: tuple[str, ...]
    choices: Mapping[str, tuple[StickerChoice, ...]]  # 감정 → 고를 스티커. 비면 그 감정은 쓰지 않음

    def usable_emotions(self) -> tuple[str, ...]:
        return tuple(emotion for emotion in self.emotions if self.choices.get(emotion))


def read_pack_file(path: Path) -> str:
    """읽지 못하면 ValueError."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"스타일 팩 파일을 읽지 못했습니다: {path} — {exc}") from exc


def load_sticker_map(tone: str) -> StickerMap:
    """`style_packs/<tone>/sticker_map.json` (형식은 `style_packs/_template/README.md`). 형식이 틀리면 ValueError."""
    sticker_file = STYLE_PACKS_DIR / tone / "sticker_map.json"
    try:
        raw = json.loads(read_pack_file(sticker_file))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{sticker_file} 를 JSON 으로 읽지 못했습니다 — {exc}") from exc
    emotions, mapping = (raw.get("emotions"), raw.get("map")) if isinstance(raw, dict) else (None, None)
    if not isinstance(emotions, list) or not isinstance(mapping, dict):
        raise ValueError(f"{sticker_file} 에 emotions(목록) · map(표)이 있어야 합니다")
    choices: dict[str, tuple[StickerChoice, ...]] = {}
    for emotion, entries in mapping.items():
        if emotion not in emotions:
            raise ValueError(f"{sticker_file}: map 의 감정 「{emotion}」이 emotions 에 없습니다 → emotions 에 더하세요")
        if not isinstance(entries, list):
            raise ValueError(f"{sticker_file}: map 의 「{emotion}」 값은 목록이어야 합니다")
        choices[emotion] = tuple(_sticker_choice(entry, sticker_file, emotion) for entry in entries)
    return StickerMap(emotions=tuple(str(emotion) for emotion in emotions), choices=choices)


def _sticker_choice(entry: Any, sticker_file: Path, emotion: str) -> StickerChoice:
    if isinstance(entry, dict):
        pack, item = entry.get("pack"), entry.get("item")
        if isinstance(pack, str) and isinstance(item, str):
            match = STICKER_ITEM.match(item)
            if match is not None and match.group("pack") == pack:
                return StickerChoice(pack=pack, item=item)
    raise ValueError(
        f"{sticker_file}: 「{emotion}」의 스티커 {entry!r} 가 형식에 맞지 않습니다"
        ' → {"pack": "<팩 탭 이름표>", "item": "<팩>-<순번>"} 꼴로 (예: {"pack": "cafe_001", "item": "cafe_001-1"})'
    )
