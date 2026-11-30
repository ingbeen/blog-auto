import random
import sqlite3
from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path

import matplotlib.image
import pytest
from matplotlib import font_manager

from blog_auto.config import REPO_ROOT, EcosCycle, ImagesConfig, Settings, TitleCardPalette, load_settings
from blog_auto.images.chart import (
    ECOS_NOTE,
    ChartData,
    chart_figure,
    ecos_chart_data,
    period_date,
    render_chart,
)
from blog_auto.images.render import RenderError, png_size, reserialize_svg, svg_canvas_size
from blog_auto.models import CardKind
from blog_auto.writer.assemble import ChromePainter, pick_title_card_palette

NAVY = TitleCardPalette(background="#1F3A5F", accent="#F2C14E")
BRICK = TitleCardPalette(background="#7A2E1F", accent="#FFD8A8")
GOOD_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><!-- 주석 -->'
    '<rect width="960" height="540" fill="#1F3A5F"/><text x="40" y="80" font-family="Arial">신청</text></svg>'
)


@pytest.fixture(scope="module")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    return load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", tmp_path_factory.mktemp("env") / ".env")


@pytest.fixture(scope="module")
def painter(settings: Settings) -> Iterator[ChromePainter]:
    opened = ChromePainter(settings, sqlite3.connect(":memory:"))
    yield opened
    opened.close()


@pytest.mark.parametrize(
    ("period", "cycle", "expected"),
    [
        ("2026", "A", date(2026, 1, 1)),
        ("2026Q3", "Q", date(2026, 7, 1)),
        ("202610", "M", date(2026, 10, 1)),
        ("20261118", "D", date(2026, 11, 18)),
    ],
)
def test_ecos_period_is_read_as_its_first_day_for_each_cycle(period: str, cycle: EcosCycle, expected: date) -> None:
    assert period_date(period, cycle) == expected


def test_unreadable_period_is_refused() -> None:
    with pytest.raises(ValueError, match="2026-10"):
        period_date("2026-10", "M")


def test_chart_needs_collected_points(settings: Settings) -> None:
    with pytest.raises(ValueError, match="blog collect"):
        ecos_chart_data(settings.collector.ecos_series[0], [])


def test_chart_is_drawn_with_bundled_font_and_source_note(settings: Settings, tmp_path: Path) -> None:
    data = ecos_chart_data(
        settings.collector.ecos_series[0], [("202608", 3.0, "연%"), ("202609", 3.0, "연%"), ("202610", 2.75, "연%")]
    )

    rendered = render_chart(settings.images, data, tmp_path / "chart.png")

    assert (rendered.width, rendered.height) == (settings.images.width, settings.images.height)
    chosen = font_manager.findfont(
        font_manager.FontProperties(family=settings.images.font_family), fallback_to_default=False
    )
    assert Path(chosen).parent == settings.images.font_dir
    assert data.note == ECOS_NOTE


def test_chart_refuses_mismatched_lengths(settings: Settings, tmp_path: Path) -> None:
    data = ChartData("t", None, (date(2026, 1, 1), date(2026, 2, 1)), (1.0,), "n", "line")

    with pytest.raises(ValueError, match="같은 수"):
        render_chart(settings.images, data, tmp_path / "chart.png")


def test_chart_style_follows_series_setting(settings: Settings) -> None:
    points = [("202608", 3.0, "연%"), ("202609", 3.0, "연%"), ("202610", 2.75, "연%")]
    by_id = {series.id: series for series in settings.collector.ecos_series}
    daily = [("20261116", 1340.0, "원"), ("20261117", 1338.5, "원"), ("20261118", 1339.2, "원")]

    base_rate = chart_figure(settings.images, ecos_chart_data(by_id["base_rate"], points))
    usd_krw = chart_figure(settings.images, ecos_chart_data(by_id["usd_krw"], daily))

    assert base_rate.axes[0].lines[0].get_drawstyle() == "steps-post"
    assert usd_krw.axes[0].lines[0].get_drawstyle() == "default"


def test_svg_canvas_follows_viewbox_ratio() -> None:
    assert svg_canvas_size('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"/>', 960, 540) == (960, 480)
    assert svg_canvas_size('<svg xmlns="http://www.w3.org/2000/svg"/>', 960, 540) == (960, 540)


def test_reserialized_svg_drops_comments() -> None:
    text = reserialize_svg(GOOD_SVG)

    assert "주석" not in text
    assert text.startswith("<svg ")


@pytest.mark.parametrize(
    "lines", [("기준금리 3.00%", "11월 26일 결정"), ("종합소득세 중간예납", "11월 30일까지")], ids=["digits", "korean"]
)
def test_title_card_is_square_with_bundled_font(painter: ChromePainter, tmp_path: Path, lines: tuple[str, str]) -> None:
    out = tmp_path / "card.png"

    painter.title_card(lines=lines, label="경제 지표", footnote="2026년 11월 기준", palette=NAVY, out=out)

    assert png_size(out.read_bytes()) == (1080, 1080)


def test_title_card_text_stays_in_the_middle_16_9_band(painter: ChromePainter, tmp_path: Path) -> None:
    out = tmp_path / "card.png"

    painter.title_card(lines=("적금", "이자"), label="재테크", footnote="2026년 11월 기준", palette=NAVY, out=out)

    pixels = matplotlib.image.imread(out)
    band_top = round((1080 - 1080 * 9 / 16) / 2)
    assert (pixels[:band_top, :540] == pixels[0, 0]).all()


def _rgb(color: str) -> list[float]:
    return [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]


@pytest.mark.parametrize("palette", [NAVY, BRICK], ids=["navy", "brick"])
def test_title_card_is_painted_in_the_given_palette(
    painter: ChromePainter, tmp_path: Path, palette: TitleCardPalette
) -> None:
    out = tmp_path / "card.png"

    painter.title_card(lines=("적금", "이자"), label="재테크", footnote="2026년 11월 기준", palette=palette, out=out)

    pixels = matplotlib.image.imread(out)[..., :3]
    assert list(pixels[0, 0]) == pytest.approx(_rgb(palette.background), abs=1 / 255)
    assert (abs(pixels - _rgb(palette.accent)) <= 1 / 255).all(axis=-1).any()


def test_overlong_line_is_refused_after_shrinking(painter: ChromePainter, tmp_path: Path) -> None:
    with pytest.raises(RenderError, match="넘칩니다"):
        painter.title_card(
            lines=("가" * 40, "나"),
            label="경제 지표",
            footnote="2026년 11월 기준",
            palette=NAVY,
            out=tmp_path / "c.png",
        )


def _images(settings: Settings, count: int, avoid: int) -> ImagesConfig:
    palettes = settings.images.title_card_palettes[:count]
    return settings.images.model_copy(update={"title_card_palettes": palettes, "title_card_avoid_recent_count": avoid})


def _picked(images: ImagesConfig, recent: Sequence[str]) -> set[str]:
    return {pick_title_card_palette(images, recent, random.Random(seed)).background for seed in range(100)}


def test_only_the_latest_posts_backgrounds_are_avoided(settings: Settings) -> None:
    images = _images(settings, count=5, avoid=3)
    backgrounds = [palette.background for palette in images.title_card_palettes]

    picked = _picked(images, backgrounds[:4])

    assert picked == {backgrounds[3], backgrounds[4]}


def test_a_background_repeated_in_the_latest_posts_is_avoided_once_ignoring_case(settings: Settings) -> None:
    images = _images(settings, count=4, avoid=3)
    first, *others = images.title_card_palettes
    lowered_first = first.model_copy(update={"background": first.background.lower()})
    lowered = images.model_copy(update={"title_card_palettes": (lowered_first, *others)})

    older = others[0].background
    picked_for_lower_recent = _picked(images, [first.background.lower()] * 3 + [older])
    picked_for_lower_setting = _picked(lowered, [first.background] * 3 + [older])

    assert picked_for_lower_recent == picked_for_lower_setting == {palette.background for palette in others}


def test_no_background_is_avoided_when_the_count_is_zero(settings: Settings) -> None:
    images = _images(settings, count=3, avoid=0)
    backgrounds = [palette.background for palette in images.title_card_palettes]

    picked = _picked(images, backgrounds)

    assert picked == set(backgrounds)


def test_svg_is_rendered_only_after_check(painter: ChromePainter, tmp_path: Path) -> None:
    bad = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

    painter.illustration(GOOD_SVG, tmp_path / "ok.png")
    with pytest.raises(RenderError):
        painter.illustration(bad, tmp_path / "bad.png")

    assert png_size((tmp_path / "ok.png").read_bytes()) == (960, 540)
    assert not (tmp_path / "bad.png").exists()


@pytest.mark.parametrize(
    ("kind", "lines"),
    [
        ("summary", ("한눈에 정리", "신청은 정부24 에서", "최대 330만 원")),
        ("schedule", ("어벤져스 개봉 정보", "개봉 · 12월 16일(수)", "관람 · 전국 극장")),
    ],
    ids=["summary", "schedule"],
)
def test_card_is_4_3_in_the_post_palette(
    painter: ChromePainter, tmp_path: Path, kind: CardKind, lines: tuple[str, ...]
) -> None:
    out = tmp_path / "card.png"

    painter.card(kind=kind, lines=lines, palette=NAVY, out=out)

    pixels = matplotlib.image.imread(out)[..., :3]
    assert png_size(out.read_bytes()) == (1080, 810)
    assert list(pixels[0, 0]) == pytest.approx(_rgb(NAVY.background), abs=1 / 255)


def test_overlong_card_line_is_refused_after_shrinking(painter: ChromePainter, tmp_path: Path) -> None:
    with pytest.raises(RenderError, match="넘칩니다"):
        painter.card(kind="summary", lines=("한눈에 정리", "가" * 60, "나"), palette=NAVY, out=tmp_path / "c.png")


def test_card_without_lines_is_an_internal_invariant_violation(painter: ChromePainter, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="내부 불변조건 위반"):
        painter.card(kind="summary", lines=(), palette=NAVY, out=tmp_path / "c.png")
