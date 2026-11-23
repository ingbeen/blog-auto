"""이미지 — ECOS 기간 읽기 · 차트(번들 폰트) · 크롬 렌더(제목 카드 · 표 · SVG) (DESIGN §7.4, D46 · D47).

크롬 렌더는 클릭 가드 테스트처럼 헤드리스 시스템 크롬 · 임시 프로필을 실제로 띄운다 — 폰트를 읽었는지 · 글자가
넘쳤는지는 크롬이 실제로 그려야 알 수 있다. 네트워크는 쓰지 않는다.
"""

import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import matplotlib.image
import pytest
from matplotlib import font_manager

from blog_auto.config import REPO_ROOT, EcosCycle, Settings, load_settings
from blog_auto.images.chart import (
    ECOS_NOTE,
    ChartData,
    chart_figure,
    ecos_chart_data,
    period_date,
    render_chart,
)
from blog_auto.images.render import RenderError, png_size, reserialize_svg, svg_canvas_size
from blog_auto.writer.assemble import ChromePainter

GOOD_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><!-- 주석 -->'
    '<rect width="960" height="540" fill="#1F3A5F"/><text x="40" y="80" font-family="Arial">신청</text></svg>'
)


@pytest.fixture(scope="module")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    # 테스트 설정 그대로 — 크롬 한 번으로 여러 테스트를 돌리려고 모듈 범위 (write_config 는 함수 범위)
    return load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", tmp_path_factory.mktemp("env") / ".env")


@pytest.fixture(scope="module")
def painter(settings: Settings) -> Iterator[ChromePainter]:
    # 운영과 같이 크롬은 한 번만 띄움 — Playwright 동기 API 는 한 스레드에 하나만 돈다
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
def test_ecos_period_is_read_by_cycle(period: str, cycle: EcosCycle, expected: date) -> None:
    """ECOS 의 TIME 은 주기마다 꼴이 다르다 — 연 · 분기 · 월 · 일.

    Given: 주기마다 ECOS 기간 글자
    When: 날짜로 읽으면
    Then: 그 기간의 첫날
    """
    assert period_date(period, cycle) == expected


def test_unreadable_period_is_refused() -> None:
    """경계: 주기와 꼴이 맞지 않으면 ValueError — 엉뚱한 날짜로 그리지 않게.

    Given: 월 주기인데 「2026-10」
    When: 읽으면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="2026-10"):
        period_date("2026-10", "M")


def test_chart_needs_collected_points(settings: Settings) -> None:
    """경계: 쌓인 지표가 없으면 차트를 만들지 않고 수집하라고 알린다.

    Given: 값이 없는 기준금리 시리즈
    When: 차트 데이터를 만들면
    Then: ValueError 에 「blog collect」
    """
    with pytest.raises(ValueError, match="blog collect"):
        ecos_chart_data(settings.collector.ecos_series[0], [])


def test_chart_is_drawn_with_bundled_font_and_source_note(settings: Settings, tmp_path: Path) -> None:
    """차트는 번들 폰트로 설정 크기의 PNG — 출처 표기(ECOS 약관 제7조②)는 데이터에 붙어 있다.

    Given: 기준금리 3개월 값
    When: 그리면
    Then: 설정 너비 · 높이의 PNG, matplotlib 가 고른 글꼴 파일이 assets/fonts 의 번들 폰트, 메모가 ECOS 출처
    """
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
    """경계: 날짜와 값의 개수가 다르면 그리지 않는다.

    Given: 날짜 2개 · 값 1개
    When: 그리면
    Then: ValueError
    """
    data = ChartData("t", None, (date(2026, 1, 1), date(2026, 2, 1)), (1.0,), "n", "line")

    with pytest.raises(ValueError, match="같은 수"):
        render_chart(settings.images, data, tmp_path / "chart.png")


def test_chart_style_follows_series_setting(settings: Settings) -> None:
    """기준금리처럼 정해진 날에만 바뀌는 값은 계단, 환율처럼 매일 움직이는 값은 선 — 설정의 chart_style 대로.

    Given: 예시 설정의 기준금리(step) · 원/달러(line) 시리즈와 같은 값 3개
    When: 차트를 만들면
    Then: 기준금리 선은 steps-post, 원/달러는 default
    """
    points = [("202608", 3.0, "연%"), ("202609", 3.0, "연%"), ("202610", 2.75, "연%")]
    by_id = {series.id: series for series in settings.collector.ecos_series}
    daily = [("20261116", 1340.0, "원"), ("20261117", 1338.5, "원"), ("20261118", 1339.2, "원")]

    base_rate = chart_figure(settings.images, ecos_chart_data(by_id["base_rate"], points))
    usd_krw = chart_figure(settings.images, ecos_chart_data(by_id["usd_krw"], daily))

    assert base_rate.axes[0].lines[0].get_drawstyle() == "steps-post"
    assert usd_krw.axes[0].lines[0].get_drawstyle() == "default"


def test_svg_canvas_follows_viewbox_ratio() -> None:
    """SVG 캔버스는 설정 너비에 viewBox 비율 — viewBox 가 없거나 깨지면 설정 크기.

    Given: 2:1 viewBox, viewBox 없음
    When: 크기를 정하면
    Then: (960, 480), (960, 540)
    """
    assert svg_canvas_size('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"/>', 960, 540) == (960, 480)
    assert svg_canvas_size('<svg xmlns="http://www.w3.org/2000/svg"/>', 960, 540) == (960, 540)


def test_reserialized_svg_drops_comments() -> None:
    """렌더는 검사한 트리를 다시 직렬화한 것 — 주석이 빠지고 svg 네임스페이스에 접두사가 붙지 않는다.

    Given: 주석이 든 SVG
    When: 다시 직렬화하면
    Then: 주석 없음, 「<svg 」로 시작 (ns0: 없음)
    """
    text = reserialize_svg(GOOD_SVG)

    assert "주석" not in text
    assert text.startswith("<svg ")


@pytest.mark.parametrize(
    "lines", [("기준금리 3.00%", "11월 26일 결정"), ("종합소득세 중간예납", "11월 30일까지")], ids=["digits", "korean"]
)
def test_title_card_is_square_with_bundled_font(painter: ChromePainter, tmp_path: Path, lines: tuple[str, str]) -> None:
    """제목 카드는 1080 정사각형 — 상한(10자) 안의 썸네일 문구는 줄여서라도 가운데 띠 안에 그린다 (D47 · D127).

    Given: 숫자가 섞인 두 줄, 한글로 꽉 찬 10자 줄
    When: 그리면
    Then: 1080 × 1080 PNG (번들 폰트를 못 읽거나 끝내 넘치면 RenderError 로 멈추므로, 그려졌으면 들어간 것)
    """
    out = tmp_path / "card.png"

    painter.title_card(lines=lines, label="경제 지표", footnote="2026년 11월 기준", out=out)

    assert png_size(out.read_bytes()) == (1080, 1080)


def test_title_card_text_stays_in_the_middle_16_9_band(painter: ChromePainter, tmp_path: Path) -> None:
    """글자는 가운데 16:9 띠 안 — 짧은 문구라 처음 크기(카드 폭의 16%)에서 띠보다 높아도 줄여서 넣는다 (D47).

    Given: 짧은 두 줄 (처음 크기로 그리면 꼬리표가 띠 위로 나간다)
    When: 그리면
    Then: 띠 위쪽의 왼쪽 절반은 모두 바탕색 (장식 원은 오른쪽 아래)
    """
    out = tmp_path / "card.png"

    painter.title_card(lines=("적금", "이자"), label="재테크", footnote="2026년 11월 기준", out=out)

    pixels = matplotlib.image.imread(out)
    band_top = round((1080 - 1080 * 9 / 16) / 2)
    assert (pixels[:band_top, :540] == pixels[0, 0]).all()


def test_overlong_line_is_refused_after_shrinking(painter: ChromePainter, tmp_path: Path) -> None:
    """한 줄이 끝내 넘치면 잘린 대표 이미지로 저장하지 않고 멈춘다 — 넘침은 줄의 글자 폭으로 잰다.

    Given: 40자 한 줄 (줄바꿈하지 않으므로 오른쪽으로 넘친다)
    When: 제목 카드를 그리면
    Then: RenderError
    """
    with pytest.raises(RenderError, match="넘칩니다"):
        painter.title_card(
            lines=("가" * 40, "나"), label="경제 지표", footnote="2026년 11월 기준", out=tmp_path / "c.png"
        )


def test_svg_is_rendered_only_after_check(painter: ChromePainter, tmp_path: Path) -> None:
    """SVG 는 검사를 통과해야 렌더한다 — 통과하면 설정 너비의 PNG, 위험하면 RenderError 이고 파일이 생기지 않는다.

    Given: 정상 SVG(16:9)와 스크립트가 든 SVG
    When: 그리면
    Then: 960 × 540, 위험한 쪽은 RenderError
    """
    bad = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

    painter.illustration(GOOD_SVG, tmp_path / "ok.png")
    with pytest.raises(RenderError):
        painter.illustration(bad, tmp_path / "bad.png")

    assert png_size((tmp_path / "ok.png").read_bytes()) == (960, 540)
    assert not (tmp_path / "bad.png").exists()
