"""작성 · 재작성 — 스타일 팩 · 구성 변주 · 차트 데이터 목록 · 프롬프트 변수 (DESIGN §7.2, D34)."""

import json
import random
import re
import sqlite3
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

from blog_auto.config import REPO_ROOT, EcosSeriesConfig, Topic
from blog_auto.db.indicators import series_points
from blog_auto.models import PostDraft, Research

STEP_WRITE = "WRITE"
STEP_REWRITE = "REWRITE"
STEP_FINALIZE = "FINALIZE"
STYLE_PACKS_DIR = REPO_ROOT / "style_packs"


@dataclass(frozen=True)
class Style:
    tone: str
    tone_md: str
    format_pack: str
    sticker_emotions: tuple[str, ...]  # 매핑이 있는 감정만 — 없으면 스티커를 쓰지 않음 (sticker_missing = "skip")

    def format_md(self, fmt: Topic) -> str:
        return _read(STYLE_PACKS_DIR / self.format_pack / "formats" / f"{fmt}.md")

    @property
    def variations_file(self) -> Path:
        return STYLE_PACKS_DIR / self.format_pack / "formats" / "variations.toml"


def load_style(*, tone: str, format_pack: str) -> Style:
    usable = load_sticker_map(tone).usable_emotions()
    return Style(
        tone=tone, tone_md=_read(STYLE_PACKS_DIR / tone / "tone.md"), format_pack=format_pack, sticker_emotions=usable
    )


@dataclass(frozen=True)
class StickerChoice:
    pack: str  # 스티커 패널의 팩 탭 이름표 (예: cafe_001)
    item: str  # 스티커 이름표 <팩>-<순번> (예: cafe_001-1) — docs/POC.md P6


@dataclass(frozen=True)
class StickerMap:
    emotions: tuple[str, ...]
    choices: Mapping[str, tuple[StickerChoice, ...]]  # 감정 → 고를 스티커. 비면 그 감정은 쓰지 않음 (sticker_missing)

    def usable_emotions(self) -> tuple[str, ...]:
        return tuple(emotion for emotion in self.emotions if self.choices.get(emotion))


STICKER_ITEM = re.compile(r"^(?P<pack>[A-Za-z0-9_]+)-\d+$")


def load_sticker_map(tone: str) -> StickerMap:
    """`style_packs/<tone>/sticker_map.json` (형식은 `style_packs/_template/README.md`).

    작성(쓸 수 있는 감정)과 임시저장(실제 스티커)이 같이 읽는다.
    """
    sticker_file = STYLE_PACKS_DIR / tone / "sticker_map.json"
    try:
        raw = json.loads(_read(sticker_file))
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


def pick_variation(path: Path, rng: random.Random) -> dict[str, str]:
    """축마다 선택지 하나를 무작위로 (D34). 고른 값은 글 패키지에 남고 재작성도 같은 변주를 쓴다."""
    try:
        axes = tomllib.loads(_read(path)).get("axes")
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path} 를 TOML 로 읽지 못했습니다 — {exc}") from exc
    if not isinstance(axes, list) or not axes:
        raise ValueError(f"{path} 에 [[axes]] 가 없습니다")
    picked: dict[str, str] = {}
    for axis in axes:
        name, options = axis.get("name"), axis.get("options")
        if not isinstance(name, str) or not isinstance(options, list) or not options:
            raise ValueError(f"{path} 의 축에 name 이나 options 가 없습니다: {axis}")
        picked[name] = str(rng.choice(options))
    return picked


def variation_md(variation: dict[str, str]) -> str:
    return "\n".join(f"- {name}: {choice}" for name, choice in variation.items())


@dataclass(frozen=True)
class ChartSeriesInfo:
    """작성 단계에 보이는 차트 데이터 — 값은 넘기지 않는다 (차트 수치를 본문에 옮겨 쓰지 않게)."""

    series_id: str
    title: str
    unit: str | None
    first_period: str
    last_period: str
    points: int


def chart_series_info(connection: sqlite3.Connection, series: Sequence[EcosSeriesConfig]) -> list[ChartSeriesInfo]:
    infos = []
    for config in series:
        points = series_points(connection, config.id)
        if points:
            infos.append(
                ChartSeriesInfo(config.id, config.name, points[-1][2], points[0][0], points[-1][0], len(points))
            )
    return infos


def write_variables(
    *,
    today: date,
    keyword: str,
    fmt: Topic,
    search_intent: str,
    research: Research,
    style: Style,
    variation: dict[str, str],
    recent_patterns: str,
    charts: Sequence[ChartSeriesInfo],
    illustration_max: int,
    banned_md: str,
    length_min: int,
    length_max: int,
    line_chars_max: int,
    block_lines_max: int,
    thumbnail_line_chars_max: int,
    emphasis_bold_max: int,
    emphasis_accent_max: int,
    emphasis_accent_chars_max: int,
    table_columns_max: int,
    table_cell_chars_max: int,
    rewrite_feedback: Sequence[str] = (),
    previous: PostDraft | None = None,
    finalize: bool = False,
) -> dict[str, Any]:
    return {
        "today": today.isoformat(),
        "keyword": keyword,
        "format": fmt,
        "search_intent": search_intent,
        "research_json": research.model_dump_json(indent=2),
        "tone_md": style.tone_md,
        "format_md": style.format_md(fmt),
        "variation": variation_md(variation),
        "recent_patterns": recent_patterns,
        "sticker_emotions": json.dumps(list(style.sticker_emotions), ensure_ascii=False),
        "chart_data_json": json.dumps([asdict(chart) for chart in charts], ensure_ascii=False, indent=1),
        "illustration_max": illustration_max,
        "banned_md": banned_md,
        "length_min": length_min,
        "length_max": length_max,
        "line_chars_max": line_chars_max,
        "block_lines_max": block_lines_max,
        "thumbnail_line_chars_max": thumbnail_line_chars_max,
        "emphasis_bold_max": emphasis_bold_max,
        "emphasis_accent_max": emphasis_accent_max,
        "emphasis_accent_chars_max": emphasis_accent_chars_max,
        "table_columns_max": table_columns_max,
        "table_cell_chars_max": table_cell_chars_max,
        "rewrite_feedback": "\n".join(f"- {reason}" for reason in rewrite_feedback),
        "previous_draft_json": "" if previous is None else previous.model_dump_json(indent=2),
        "finalize": finalize,
    }


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"스타일 팩 파일을 읽지 못했습니다: {path} — {exc}") from exc
