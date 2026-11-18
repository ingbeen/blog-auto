"""차트 — matplotlib + 번들 폰트 → PNG (DESIGN §7.4). 데이터는 수집한 ECOS 지표만 쓰고 출처를 밝힌다 (약관 제7조②)."""

import io
from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import matplotlib
from matplotlib import dates as mdates
from matplotlib import font_manager
from matplotlib.figure import Figure

from blog_auto.config import EcosCycle, EcosSeriesConfig, ImagesConfig
from blog_auto.fileio import write_bytes_atomic
from blog_auto.images.render import Rendered, font_paths, palette_roles, png_size

ECOS_NOTE = "출처: 한국은행 경제통계시스템(ECOS)"
DPI = 100
MARKER_MAX_POINTS = 40  # 점이 많으면 표시 없이 선만


@dataclass(frozen=True)
class ChartData:
    title: str
    unit: str | None
    dates: tuple[date, ...]
    values: tuple[float, ...]
    note: str
    style: Literal["line", "step"]  # step — 정해진 날에만 바뀌는 값(기준금리)


def period_date(period: str, cycle: EcosCycle) -> date:
    """ECOS TIME → 날짜. 연 2026 · 분기 2026Q3 · 월 202610 · 일 20261118."""
    try:
        if cycle == "A":
            return date(int(period), 1, 1)
        if cycle == "Q":
            year, quarter = period.upper().split("Q")
            return date(int(year), (int(quarter) - 1) * 3 + 1, 1)
        if cycle == "M":
            return datetime.strptime(period, "%Y%m").date()
        return datetime.strptime(period, "%Y%m%d").date()
    except ValueError as exc:
        raise ValueError(f"ECOS 기간 {period!r} 를 주기 {cycle} 로 읽지 못했습니다") from exc


def ecos_chart_data(series: EcosSeriesConfig, points: Sequence[tuple[str, float, str | None]]) -> ChartData:
    if not points:
        raise ValueError(f"지표 {series.id} 에 쌓인 값이 없습니다 → blog collect 로 먼저 수집하세요")
    return ChartData(
        title=series.name,
        unit=points[-1][2],
        dates=tuple(period_date(period, series.cycle) for period, _, _ in points),
        values=tuple(value for _, value, _ in points),
        note=ECOS_NOTE,
        style=series.chart_style,
    )


_registered: set[Path] = set()


def chart_font_file(images: ImagesConfig) -> Path:
    """matplotlib 가 이 이름으로 실제 고르는 파일 — 번들 폰트가 아니면 대체 글꼴로 그려진 것."""
    _register_fonts(images)
    found = font_manager.findfont(font_manager.FontProperties(family=images.font_family), fallback_to_default=False)
    return Path(found)


def render_chart(images: ImagesConfig, data: ChartData, out: Path) -> Rendered:
    figure = chart_figure(images, data)
    buffer = io.BytesIO()
    # 눈금 글자는 저장할 때 그려져 저장도 같은 설정 안에서
    with _chart_rc(images):
        figure.savefig(buffer, format="png")
    payload = buffer.getvalue()
    write_bytes_atomic(out, payload)
    png_width, png_height = png_size(payload)
    return Rendered(out, png_width, png_height)


def chart_figure(images: ImagesConfig, data: ChartData) -> Figure:
    if len(data.dates) != len(data.values) or not data.values:
        raise ValueError(f"차트 날짜 {len(data.dates)}개 · 값 {len(data.values)}개 — 같은 수(1개 이상)여야 합니다")
    colors = palette_roles(images.palette)
    with _chart_rc(images):
        figure = Figure(figsize=(images.width / DPI, images.height / DPI), dpi=DPI)
        axes = figure.add_subplot()
        marker = "o" if len(data.values) <= MARKER_MAX_POINTS else None
        # 계단은 값이 바뀐 날부터 다음 변경 전까지 그대로 — 사선이면 사이에도 값이 움직인 것처럼 보임
        drawstyle = "steps-post" if data.style == "step" else "default"
        axes.plot(
            mdates.date2num(list(data.dates)),
            list(data.values),
            marker=marker,
            linewidth=2.5,
            color=colors["decoration"],
            drawstyle=drawstyle,
        )
        axes.xaxis_date()
        axes.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=8))
        axes.xaxis.set_major_formatter(mdates.DateFormatter("%Y.%m"))
        axes.set_title(data.title, fontsize=20, fontweight="bold", color=colors["text"], loc="left", pad=16)
        if data.unit:
            axes.set_ylabel(data.unit, fontsize=13, color=colors["text"])
        axes.tick_params(labelsize=12, colors=colors["text"])
        axes.grid(axis="y", color=colors["stripe"], linewidth=1)
        for side in ("top", "right"):
            axes.spines[side].set_visible(False)
        span = f"{data.dates[0]:%Y.%m} ~ {data.dates[-1]:%Y.%m}"
        figure.text(0.99, 0.01, f"{data.note} · {span}", ha="right", va="bottom", fontsize=11, color="#777777")
        figure.tight_layout(rect=(0, 0.03, 1, 1))
    return figure


def _chart_rc(images: ImagesConfig) -> AbstractContextManager[None]:
    _register_fonts(images)
    # 한글 글꼴에 유니코드 빼기 기호가 없어 음수 눈금이 깨짐 → 하이픈으로
    return matplotlib.rc_context({"font.family": images.font_family, "axes.unicode_minus": False})


def _register_fonts(images: ImagesConfig) -> None:
    for path in font_paths(images).values():
        if path not in _registered:
            font_manager.fontManager.addfont(str(path))
            _registered.add(path)
