import json
import random
import sqlite3
import tomllib
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

from blog_auto.config import EcosSeriesConfig, Topic, WriterConfig
from blog_auto.db.indicators import series_points
from blog_auto.models import PostDraft, Research
from blog_auto.style_packs import STYLE_PACKS_DIR, load_sticker_map, read_pack_file

STEP_WRITE = "WRITE"
STEP_REWRITE = "REWRITE"
STEP_FINALIZE = "FINALIZE"


@dataclass(frozen=True)
class Style:
    tone: str
    tone_md: str
    format_pack: str
    sticker_emotions: tuple[str, ...]

    def format_md(self, fmt: Topic) -> str:
        return read_pack_file(STYLE_PACKS_DIR / self.format_pack / "formats" / f"{fmt}.md")

    @property
    def variations_file(self) -> Path:
        return STYLE_PACKS_DIR / self.format_pack / "formats" / "variations.toml"


def load_style(*, tone: str, format_pack: str) -> Style:
    usable = load_sticker_map(tone).usable_emotions()
    return Style(
        tone=tone,
        tone_md=read_pack_file(STYLE_PACKS_DIR / tone / "tone.md"),
        format_pack=format_pack,
        sticker_emotions=usable,
    )


def pick_variation(path: Path, rng: random.Random) -> dict[str, str]:
    try:
        axes = tomllib.loads(read_pack_file(path)).get("axes")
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
    banned_md: str,
    writer: WriterConfig,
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
        "illustration_max": writer.illustration_max,
        "photo_min": writer.photo_min,
        "photo_max": writer.photo_max,
        "banned_md": banned_md,
        "length_min": writer.length_min,
        "length_max": writer.length_max,
        "keyword_count_min": writer.keyword_count_min,
        "keyword_count_max": writer.keyword_count_max,
        "line_chars_max": writer.line_chars_max,
        "block_lines_max": writer.block_lines_max,
        "thumbnail_line_chars_max": writer.thumbnail_line_chars_max,
        "card_lines_min": writer.card_lines_min,
        "card_lines_max": writer.card_lines_max,
        "card_line_chars_max": writer.card_line_chars_max,
        "emphasis_bold_max": writer.emphasis_bold_max,
        "emphasis_accent_max": writer.emphasis_accent_max,
        "emphasis_accent_chars_max": writer.emphasis_accent_chars_max,
        "table_columns_max": writer.table_columns_max,
        "table_cell_chars_max": writer.table_cell_chars_max,
        "rewrite_feedback": "\n".join(f"- {reason}" for reason in rewrite_feedback),
        "previous_draft_json": "" if previous is None else previous.model_dump_json(indent=2),
        "finalize": finalize,
    }
