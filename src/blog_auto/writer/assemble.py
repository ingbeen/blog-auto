import random
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from blog_auto.config import ImagesConfig, Settings, TitleCardPalette, Topic
from blog_auto.db.indicators import series_points
from blog_auto.fileio import write_bytes_atomic, write_text_atomic
from blog_auto.gates.structure import schedule_row
from blog_auto.images.chart import ecos_chart_data, render_chart
from blog_auto.images.render import (
    Renderer,
    RenderError,
    chrome_renderer,
)
from blog_auto.models import (
    TITLE_CARD_KEY,
    Block,
    CardKind,
    ImageBlock,
    ListBlock,
    ParagraphBlock,
    PostDraft,
    PostPackage,
    QuoteBlock,
    Research,
    Source,
    TableBlock,
    is_card_kind,
)

STEP_ILLUSTRATION = "ILLUSTRATION"
TITLE_CARD_SIZE = 1080
TITLE_LINE_START_RATIO = 0.16
TITLE_SHRINK_RATIO = 0.94
TITLE_SHRINK_TRIES = 10
TITLE_FIT_SELECTOR = "#band"
CARD_WIDTH = 1080
CARD_HEIGHT = 810
CARD_FIT_SELECTOR = "#box"


class Painter(Protocol):
    def title_card(
        self, *, lines: Sequence[str], label: str, footnote: str, palette: TitleCardPalette, out: Path
    ) -> None: ...

    def card(self, *, kind: CardKind, lines: Sequence[str], palette: TitleCardPalette, out: Path) -> None: ...

    def chart(self, series_id: str, out: Path) -> None: ...

    def illustration(self, svg: str, out: Path) -> None: ...

    def close(self) -> None: ...


class ChromePainter:
    def __init__(self, settings: Settings, connection: sqlite3.Connection) -> None:
        self._settings = settings
        self._connection = connection
        self._stack = ExitStack()
        self._renderer: Renderer | None = None

    def title_card(
        self, *, lines: Sequence[str], label: str, footnote: str, palette: TitleCardPalette, out: Path
    ) -> None:
        colors = self._colors(palette)
        size = round(TITLE_CARD_SIZE * TITLE_LINE_START_RATIO)
        for _ in range(TITLE_SHRINK_TRIES):
            rendered = self._chrome().render_template(
                "title_card.html",
                out,
                width=TITLE_CARD_SIZE,
                height=TITLE_CARD_SIZE,
                fit_selector=TITLE_FIT_SELECTOR,
                lines=list(lines),
                line_size=size,
                label=label,
                footnote=footnote,
                brand=self._settings.blog.name,
                colors=colors,
            )
            if not rendered.overflow:
                return
            size = round(size * TITLE_SHRINK_RATIO)
        raise RenderError(
            f"썸네일 문구가 대표 이미지의 가운데 띠 밖으로 넘칩니다(글자 {size}px 까지 줄임) — 문구를 줄이세요: "
            + " / ".join(lines)
        )

    def card(self, *, kind: CardKind, lines: Sequence[str], palette: TitleCardPalette, out: Path) -> None:
        if not lines:
            raise RuntimeError(f"내부 불변조건 위반: 검사를 지난 {kind} 카드의 줄이 비었음")
        heading, *items = lines
        rows = [_card_row(kind, item) for item in items]
        scale = 1.0
        for _ in range(TITLE_SHRINK_TRIES):
            rendered = self._chrome().render_template(
                "card.html",
                out,
                width=CARD_WIDTH,
                height=CARD_HEIGHT,
                fit_selector=CARD_FIT_SELECTOR,
                kind=kind,
                heading=heading,
                rows=rows,
                scale=scale,
                colors=self._colors(palette),
            )
            if not rendered.overflow:
                return
            scale *= TITLE_SHRINK_RATIO
        raise RenderError(
            f"카드 글자가 카드 밖으로 넘칩니다(배율 {scale:.2f} 까지 줄임) — 줄을 줄이세요: " + " / ".join(lines)
        )

    def chart(self, series_id: str, out: Path) -> None:
        series = next((item for item in self._settings.collector.ecos_series if item.id == series_id), None)
        if series is None:
            raise RenderError(f"설정에 없는 차트 데이터입니다: {series_id}")
        render_chart(self._settings.images, ecos_chart_data(series, series_points(self._connection, series_id)), out)

    def illustration(self, svg: str, out: Path) -> None:
        self._chrome().render_svg(svg, out)

    def close(self) -> None:
        self._stack.close()

    def _colors(self, palette: TitleCardPalette) -> dict[str, str]:
        return {
            "background": palette.background,
            "accent": palette.accent,
            "text": self._settings.images.title_card_text_color,
        }

    def _chrome(self) -> Renderer:
        if self._renderer is None:
            self._renderer = self._stack.enter_context(
                chrome_renderer(self._settings.browser.chrome_path, self._settings.images)
            )
        return self._renderer


def pick_title_card_palette(
    images: ImagesConfig, recent_backgrounds: Sequence[str], rng: random.Random
) -> TitleCardPalette:
    avoided = {background.upper() for background in recent_backgrounds[: images.title_card_avoid_recent_count]}
    choices = [palette for palette in images.title_card_palettes if palette.background.upper() not in avoided]
    if not choices:
        raise RuntimeError(f"내부 불변조건 위반: 최근 배경 {sorted(avoided)} 를 빼니 고를 대표 이미지 색이 없음")
    return rng.choice(choices)


def illustration_variables(description: str, settings: Settings) -> dict[str, Any]:
    images = settings.images
    return {
        "description": description,
        "width": images.width,
        "height": images.height,
        "palette": ", ".join(images.palette),
        "font_family": images.font_family,
    }


@dataclass(frozen=True)
class Assembled:
    package: PostPackage
    omitted: tuple[str, ...]


def assemble(
    draft: PostDraft,
    *,
    research: Research,
    keyword: str,
    fmt: Topic,
    search_intent: str,
    theme: str | None,
    category: str,
    tone: str,
    variation: dict[str, str],
    title_card_palette: TitleCardPalette,
    svgs: Mapping[int, str],
    photos: Mapping[int, Path],
    omitted: Mapping[int, str],
    painter: Painter,
    post_dir: Path,
    today: date,
    created_at: str,
) -> Assembled:
    blocks = [block for index, block in enumerate(draft.blocks) if index not in omitted]
    images_dir = post_dir / "images"
    painter.title_card(
        lines=draft.thumbnail_lines,
        label=category,
        footnote=f"{today.year}년 {today.month}월 기준",
        palette=title_card_palette,
        out=images_dir / "title-card.png",
    )
    images = {TITLE_CARD_KEY: "images/title-card.png"}
    kept = [index for index in range(len(draft.blocks)) if index not in omitted]
    for new_index, (old_index, block) in enumerate(zip(kept, blocks, strict=True)):
        out: Path | None = None
        if isinstance(block, ImageBlock) and block.kind == "chart":
            out = images_dir / f"block-{new_index}-chart.png"
            painter.chart(block.spec, out)
        elif isinstance(block, ImageBlock) and is_card_kind(block.kind):
            out = images_dir / f"block-{new_index}-{block.kind}.png"
            painter.card(kind=block.kind, lines=block.card_lines(), palette=title_card_palette, out=out)
        elif isinstance(block, ImageBlock) and block.kind == "photo":
            source = photos.get(old_index)
            if source is None:
                raise RuntimeError(f"내부 불변조건 위반: 만든 사진도, 뺄 사유도 없는 사진 블록 {old_index}")
            out = images_dir / f"block-{new_index}-photo{source.suffix}"
            write_bytes_atomic(out, source.read_bytes())
        elif isinstance(block, ImageBlock):
            svg = svgs.get(old_index)
            if svg is None:
                raise RuntimeError(f"내부 불변조건 위반: 그릴 SVG 도, 뺄 사유도 없는 일러스트 블록 {old_index}")
            out = images_dir / f"block-{new_index}-illustration.png"
            painter.illustration(svg, out)
        if out is not None:
            images[str(new_index)] = out.relative_to(post_dir).as_posix()
    package = PostPackage(
        title=draft.title,
        title_candidates=draft.title_candidates,
        thumbnail_lines=draft.thumbnail_lines,
        tags=draft.tags,
        summary=draft.summary,
        blocks=blocks,
        sources=_cited_sources(blocks, research.sources),
        keyword=keyword,
        format=fmt,
        search_intent=search_intent,
        theme=theme,
        tone=tone,
        variation=variation,
        images=images,
        title_card_palette=title_card_palette,
        created_at=created_at,
    )
    reasons = tuple(f"블록 {index}({draft.blocks[index].type}) 뺌 — {reason}" for index, reason in omitted.items())
    return Assembled(package, reasons)


def _card_row(kind: CardKind, item: str) -> dict[str, str]:
    row = schedule_row(item) if kind == "schedule" else None
    label, value = row if row is not None else ("", item)
    return {"label": label, "value": value}


def write_package(assembled: Assembled, post_dir: Path) -> None:
    write_text_atomic(post_dir / "post.json", assembled.package.model_dump_json(indent=2) + "\n")


def _cited_sources(blocks: Sequence[Block], sources: Sequence[Source]) -> list[Source]:
    cited = {
        source_id
        for block in blocks
        if isinstance(block, ParagraphBlock | ListBlock | QuoteBlock | TableBlock)
        for source_id in block.source_ids
    }
    return [source for source in sources if source.id in cited]
