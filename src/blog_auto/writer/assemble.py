"""조립 — 일러스트 · 이미지 → 글 패키지(`post.json`) + 미리보기(`preview.html`) (DESIGN §7.4 · §7.5).

`post.json` 은 임시저장 단계의 유일한 입력이다. 그리지 못한 일러스트 블록은 빼고 조립한다 — 이미지 블록은 왼쪽 정렬
문단 바로 뒤에만 오므로 빼도 블록 순서 규칙이 깨지지 않는다.
"""

import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from blog_auto.config import Settings, Topic
from blog_auto.db.indicators import series_points
from blog_auto.fileio import write_text_atomic
from blog_auto.images.chart import ecos_chart_data, render_chart
from blog_auto.images.render import (
    TEMPLATES_DIR,
    Renderer,
    RenderError,
    chrome_renderer,
    palette_roles,
    title_font_size,
)
from blog_auto.models import (
    Block,
    ImageBlock,
    ListBlock,
    ParagraphBlock,
    PostDraft,
    PostPackage,
    QuoteBlock,
    Research,
    Source,
    TableBlock,
)

STEP_ILLUSTRATION = "ILLUSTRATION"
TITLE_CARD_KEY = "title_card"
TITLE_CARD_SIZE = 1080  # 정사각형, 글자는 가운데 16:9 띠 안 (D47)
TITLE_SHRINK_TRIES = 5
TITLE_SHRINK_RATIO = 0.9
FORMAT_LABELS: Mapping[Topic, str] = {"policy": "정책 정보", "economy": "경제 정보", "finance": "재테크 정보"}


class Painter(Protocol):
    """이미지를 그리는 쪽 — 실제는 크롬 · matplotlib, 테스트는 가짜."""

    def title_card(self, *, title: str, label: str, footnote: str, out: Path) -> None: ...

    def table(self, block: TableBlock, out: Path) -> None: ...

    def chart(self, series_id: str, out: Path) -> None: ...

    def illustration(self, svg: str, out: Path) -> None: ...

    def close(self) -> None: ...


class ChromePainter:
    """헤드리스 시스템 크롬은 처음 그릴 때만 띄우고 실행이 끝나면 닫는다 — 이미지가 없는 실행은 크롬을 띄우지 않는다."""

    def __init__(self, settings: Settings, connection: sqlite3.Connection) -> None:
        self._settings = settings
        self._connection = connection
        self._stack = ExitStack()
        self._renderer: Renderer | None = None

    def title_card(self, *, title: str, label: str, footnote: str, out: Path) -> None:
        size = title_font_size(title, TITLE_CARD_SIZE)
        # 제목이 길어 넘치면 글자를 줄여 다시 그림 — 끝내 넘치면 멈춤 (잘린 대표 이미지로 저장하지 않게)
        for _ in range(TITLE_SHRINK_TRIES):
            rendered = self._chrome().render_template(
                "title_card.html",
                out,
                width=TITLE_CARD_SIZE,
                height=TITLE_CARD_SIZE,
                title=title,
                title_size=size,
                label=label,
                footnote=footnote,
                colors=palette_roles(self._settings.images.palette),
            )
            if not rendered.overflow:
                return
            size = round(size * TITLE_SHRINK_RATIO)
        raise RenderError(f"제목이 제목 카드 밖으로 넘칩니다(글자 {size}px 까지 줄임) — 제목을 줄이세요: {title}")

    def table(self, block: TableBlock, out: Path) -> None:
        images = self._settings.images
        self._chrome().render_template(
            "table.html",
            out,
            width=images.width,
            height=images.height,
            headers=block.headers,
            rows=block.rows,
            caption=block.caption or "",
            colors=palette_roles(images.palette),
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

    def _chrome(self) -> Renderer:
        if self._renderer is None:
            self._renderer = self._stack.enter_context(
                chrome_renderer(self._settings.browser.chrome_path, self._settings.images)
            )
        return self._renderer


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
    omitted: tuple[str, ...]  # 빼고 조립한 블록과 사유


def assemble(
    draft: PostDraft,
    *,
    research: Research,
    keyword: str,
    fmt: Topic,
    search_intent: str,
    tone: str,
    variation: dict[str, str],
    svgs: Mapping[int, str],
    omitted: Mapping[int, str],
    painter: Painter,
    post_dir: Path,
    today: date,
    created_at: str,
) -> Assembled:
    """svgs: 그릴 일러스트(블록 번호 → 검사한 SVG). omitted: 빼고 조립할 블록(번호 → 사유)."""
    blocks = [block for index, block in enumerate(draft.blocks) if index not in omitted]
    images_dir = post_dir / "images"
    painter.title_card(
        title=draft.title,
        label=FORMAT_LABELS[fmt],
        footnote=f"{today.year}년 {today.month}월 기준",
        out=images_dir / "title-card.png",
    )
    images = {TITLE_CARD_KEY: "images/title-card.png"}
    kept = [index for index in range(len(draft.blocks)) if index not in omitted]
    for new_index, (old_index, block) in enumerate(zip(kept, blocks, strict=True)):
        out: Path | None = None
        if isinstance(block, TableBlock) and block.render == "image":
            out = images_dir / f"block-{new_index}-table.png"
            painter.table(block, out)
        elif isinstance(block, ImageBlock) and block.kind == "chart":
            out = images_dir / f"block-{new_index}-chart.png"
            painter.chart(block.spec, out)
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
        tags=draft.tags,
        summary=draft.summary,
        blocks=blocks,
        sources=_cited_sources(blocks, research.sources),
        keyword=keyword,
        format=fmt,
        search_intent=search_intent,
        tone=tone,
        variation=variation,
        images=images,
        created_at=created_at,
    )
    reasons = tuple(f"블록 {index}({draft.blocks[index].type}) 뺌 — {reason}" for index, reason in omitted.items())
    return Assembled(package, reasons)


def write_package(
    assembled: Assembled,
    post_dir: Path,
    *,
    category: str,
    should_fix: Sequence[str],
    dismissed_numbers: Sequence[str],
    notes: Sequence[str],
    rewrites: int,
) -> None:
    package = assembled.package
    write_text_atomic(post_dir / "post.json", package.model_dump_json(indent=2) + "\n")
    environment = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR), autoescape=select_autoescape(["html"]), undefined=StrictUndefined
    )
    page = environment.get_template("preview.html").render(
        post=package.model_dump(mode="json"),
        format_label=FORMAT_LABELS[package.format],
        category=category,
        should_fix=list(should_fix),
        dismissed_numbers=list(dismissed_numbers),
        notes=[*notes, *assembled.omitted],
        rewrites=rewrites,
    )
    write_text_atomic(post_dir / "preview.html", page)


def _cited_sources(blocks: Sequence[Block], sources: Sequence[Source]) -> list[Source]:
    # 블록이 가리킨 리서치 출처만, 리서치 순서대로 — 검사 · 사람 검토용 (본문에는 보이지 않음, D35)
    cited = {
        source_id
        for block in blocks
        if isinstance(block, ParagraphBlock | ListBlock | QuoteBlock | TableBlock)
        for source_id in block.source_ids
    }
    return [source for source in sources if source.id in cited]
