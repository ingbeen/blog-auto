"""PoC 공용 (05 단계 P10 · E2E) — 번들 폰트 · 헤드리스 크롬 렌더 · matplotlib 차트 · SVG 검사.

운영 코드가 아니다 — 07 단계에서 `src/blog_auto/images/` 로 다시 쓴다.
"""

import base64
import io
import os
import re
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import matplotlib
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from matplotlib import font_manager
from matplotlib.figure import Figure
from playwright.sync_api import Browser, sync_playwright

from blog_auto.config import REPO_ROOT, Settings

TEMPLATES_DIR = REPO_ROOT / "templates"
# 굵기 → 파일 (assets/fonts/README.md)
FONT_FILES = {400: "Pretendard-Regular.otf", 700: "Pretendard-Bold.otf"}

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
# 다시 직렬화할 때 ns0: 접두사가 붙으면 HTML 안의 svg 로 그려지지 않음
ElementTree.register_namespace("", SVG_NS)
ElementTree.register_namespace("xlink", XLINK_NS)
SVG_MAX_BYTES = 200_000
# 정지 이미지에 필요 없고 스크립트 실행 · 외부 불러오기 · 속성 바꿔치기(애니메이션)의 길이 되는 요소
FORBIDDEN_SVG_ELEMENTS = frozenset(
    {
        "script",
        "foreignObject",
        "image",
        "feImage",
        "iframe",
        "object",
        "embed",
        "a",
        "animate",
        "animateMotion",
        "animateTransform",
        "set",
        "audio",
        "video",
    }
)
URL_REFERENCE = re.compile(r"url\(\s*['\"]?\s*([^)'\"\s]*)", re.IGNORECASE)
DOCTYPE_OR_ENTITY = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)

# 크롬이 번들 폰트를 실제로 읽었는지 — 선언만 하고 못 읽으면 조용히 기본 글꼴로 그려짐
FONT_STATUS_JS = """async (family) => {
  await Promise.all(['400', '700'].map(weight => document.fonts.load(`${weight} 16px "${family}"`)));
  return [...document.fonts]
    .filter(face => face.family.replace(/"/g, '') === family)
    .map(face => ({weight: face.weight, status: face.status}));
}"""
# 글자 요소(data-fit)만 본다 — 장식은 일부러 상자 밖으로 걸쳐 있어 scrollHeight 로 재면 늘 넘침
OVERFLOW_JS = """(selector) => {
  const box = document.querySelector(selector).getBoundingClientRect();
  return [...document.querySelectorAll('[data-fit]')].some(el => {
    const r = el.getBoundingClientRect();
    return r.top < box.top - 0.5 || r.left < box.left - 0.5 || r.bottom > box.bottom + 0.5 || r.right > box.right + 0.5;
  });
}"""

SVG_PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><style>
{{ font_face_css | safe }}
html, body { margin: 0; padding: 0; background: #FFFFFF; }
#canvas { width: {{ width }}px; height: {{ height }}px; }
#canvas > svg { display: block; width: 100%; height: 100%; }
/* 일러스트가 다른 글꼴 이름을 적어도 번들 폰트로 — 시스템 글꼴에 기대지 않게 */
#canvas svg * { font-family: "{{ font_family }}" !important; }
</style></head>
<body><div id="canvas">{{ svg | safe }}</div></body></html>
"""


class RenderError(Exception):
    """이미지를 만들지 못함 — 메시지를 그대로 보여 준다."""


@dataclass(frozen=True)
class Rendered:
    path: Path
    width: int
    height: int
    # 크롬 렌더만 — 굵기별 FontFace 상태, 상자를 넘친 글자가 있는지
    font_faces: tuple[dict[str, str], ...] = ()
    overflow: bool = False


def write_bytes_atomic(path: Path, data: bytes) -> None:
    # 임시 파일 → rename — 반쯤 쓴 파일이 완성본 자리에 남지 않게
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        temp_path.replace(path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def png_size(data: bytes) -> tuple[int, int]:
    # PNG 서명 8바이트 → IHDR 청크(길이 4 · 이름 4) 뒤 너비 · 높이
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise RenderError("PNG 가 아닙니다")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def font_paths(settings: Settings) -> dict[int, Path]:
    return {weight: settings.images.font_dir / name for weight, name in FONT_FILES.items()}


def font_face_css(settings: Settings) -> str:
    # data URL — set_content 페이지(about:blank)는 file:// 글꼴을 못 읽고, 네트워크는 막아 둠
    rules = []
    for weight, path in font_paths(settings).items():
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        rules.append(
            f'@font-face {{ font-family: "{settings.images.font_family}"; font-weight: {weight}; '
            f'src: url(data:font/otf;base64,{encoded}) format("opentype"); }}'
        )
    return "\n".join(rules)


def template_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=select_autoescape(["html"]),
        undefined=StrictUndefined,
    )


class Renderer:
    """헤드리스 시스템 크롬 · 임시 프로필 — 로그인한 전용 프로필과 떨어져 렌더한다.

    페이지의 네트워크 요청은 모두 막는다.
    """

    def __init__(self, browser: Browser, settings: Settings) -> None:
        self._browser = browser
        self._settings = settings
        self._font_face_css = font_face_css(settings)
        self._env = template_env()

    @property
    def font_face_css(self) -> str:
        return self._font_face_css

    def render_html(self, html: str, out: Path, *, width: int, height: int, selector: str = "#canvas") -> Rendered:
        page = self._browser.new_page(viewport={"width": width, "height": height})
        try:
            page.route("**/*", lambda route: route.abort())
            page.set_content(html, wait_until="load")
            faces: list[dict[str, str]] = page.evaluate(FONT_STATUS_JS, self._settings.images.font_family)
            if not faces or any(face["status"] != "loaded" for face in faces):
                raise RenderError(f"번들 폰트를 읽지 못했습니다 — {faces} → assets/fonts/ 파일을 확인하세요")
            overflow: bool = page.evaluate(OVERFLOW_JS, selector)
            data = page.locator(selector).screenshot()
        finally:
            page.close()
        write_bytes_atomic(out, data)
        png_width, png_height = png_size(data)
        return Rendered(out, png_width, png_height, tuple(faces), overflow)

    def render_template(self, name: str, out: Path, *, width: int, height: int, **variables: Any) -> Rendered:
        html = self._env.get_template(name).render(
            font_face_css=self._font_face_css,
            font_family=self._settings.images.font_family,
            width=width,
            height=height,
            **variables,
        )
        return self.render_html(html, out, width=width, height=height)

    def render_svg(self, svg: str, out: Path) -> Rendered:
        reasons = check_svg(svg)
        if reasons:
            raise RenderError(f"검사를 통과하지 못한 SVG 는 렌더하지 않습니다 — {reasons}")
        width, height = svg_canvas_size(svg, self._settings)
        html = self._env.from_string(SVG_PAGE).render(
            font_face_css=self._font_face_css,
            font_family=self._settings.images.font_family,
            width=width,
            height=height,
            svg=reserialize_svg(svg),
        )
        return self.render_html(html, out, width=width, height=height)


@contextmanager
def renderer(settings: Settings) -> Iterator[Renderer]:
    with sync_playwright() as playwright:
        # 시스템 크롬 · Playwright 가 만드는 임시 프로필 (playwright install 없이)
        browser = playwright.chromium.launch(executable_path=settings.browser.chrome_path, headless=True)
        try:
            yield Renderer(browser, settings)
        finally:
            browser.close()


def palette_roles(settings: Settings) -> dict[str, str]:
    # 설정 palette 는 순서만 있는 목록 — 쓰임은 여기 한 곳에서 정함
    palette = settings.images.palette
    if len(palette) < 5:
        raise ValueError(f"[images] palette 에 색이 5개 이상 있어야 합니다 (지금 {len(palette)}개)")
    return {
        "background": palette[0],
        "decoration": palette[1],
        "accent": palette[2],
        "stripe": palette[3],
        "text": palette[4],
    }


def title_font_size(title: str, width: int) -> int:
    # 한글 글자 폭 ≈ 글자 크기 — 길수록 작게 해 3 ~ 4줄 안에 들게
    length = len(title)
    base = 84 if length <= 14 else 72 if length <= 24 else 60 if length <= 36 else 50
    return round(base * width / 960)


# ---------------------------------------------------------------- 차트 (matplotlib)


@dataclass(frozen=True)
class ChartSeries:
    title: str
    unit: str
    labels: Sequence[str]
    values: Sequence[float]
    note: str


_registered_fonts: set[Path] = set()


def _register_fonts(settings: Settings) -> None:
    for path in font_paths(settings).values():
        if path not in _registered_fonts:
            font_manager.fontManager.addfont(str(path))
            _registered_fonts.add(path)


def chart_font_file(settings: Settings) -> Path:
    # matplotlib 가 이 이름으로 실제 고르는 파일 — 번들 폰트가 아니면 대체 글꼴로 그려진 것
    _register_fonts(settings)
    found = font_manager.findfont(
        font_manager.FontProperties(family=settings.images.font_family), fallback_to_default=False
    )
    return Path(found)


def render_chart(settings: Settings, series: ChartSeries, out: Path) -> Rendered:
    if len(series.labels) != len(series.values) or not series.values:
        raise ValueError(f"차트 라벨 {len(series.labels)}개 · 값 {len(series.values)}개 — 같은 수(1개 이상)여야 합니다")
    _register_fonts(settings)
    colors = palette_roles(settings)
    dpi = 100
    width, height = settings.images.width, settings.images.height
    # 한글 글꼴에 유니코드 빼기 기호가 없어 음수 눈금이 깨짐 → 하이픈으로
    with matplotlib.rc_context({"font.family": settings.images.font_family, "axes.unicode_minus": False}):
        figure = Figure(figsize=(width / dpi, height / dpi), dpi=dpi)
        axes = figure.add_subplot()
        axes.plot(list(series.labels), list(series.values), marker="o", linewidth=2.5, color=colors["decoration"])
        axes.set_title(series.title, fontsize=20, fontweight="bold", color=colors["text"], loc="left", pad=16)
        axes.set_ylabel(series.unit, fontsize=13, color=colors["text"])
        axes.tick_params(labelsize=12, colors=colors["text"])
        axes.grid(axis="y", color=colors["stripe"], linewidth=1)
        for side in ("top", "right"):
            axes.spines[side].set_visible(False)
        figure.text(0.99, 0.01, series.note, ha="right", va="bottom", fontsize=11, color="#777777")
        figure.tight_layout(rect=(0, 0.03, 1, 1))
        buffer = io.BytesIO()
        figure.savefig(buffer, format="png")
    data = buffer.getvalue()
    write_bytes_atomic(out, data)
    png_width, png_height = png_size(data)
    return Rendered(out, png_width, png_height)


# ---------------------------------------------------------------- SVG 검사


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _url_reasons(text: str, where: str) -> list[str]:
    return [
        f"{where} 이 외부를 가리킵니다: url({target})"
        for target in URL_REFERENCE.findall(text)
        if not target.startswith("#")
    ]


def check_svg(svg: str) -> list[str]:
    """에이전트가 낸 SVG 를 렌더해도 되는지 — 빈 목록이면 통과, 아니면 사유. 예외를 올리지 않는다."""
    size = len(svg.encode("utf-8"))
    if size > SVG_MAX_BYTES:
        return [f"크기 {size}바이트가 상한 {SVG_MAX_BYTES} 를 넘습니다"]
    # 엔티티 확장(billion laughs) · 외부 엔티티의 길 — 파싱 전에 거부
    if DOCTYPE_OR_ENTITY.search(svg):
        return ["DOCTYPE · ENTITY 선언이 있습니다"]
    if "javascript:" in svg.lower():
        return ["javascript: 가 있습니다"]
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as exc:
        return [f"XML 로 파싱하지 못했습니다 — {exc}"]
    reasons: list[str] = []
    if root.tag != f"{{{SVG_NS}}}svg":
        reasons.append(f"최상위 요소가 SVG 네임스페이스의 svg 가 아닙니다: {root.tag}")
    for element in root.iter():
        if not element.tag.startswith(f"{{{SVG_NS}}}"):
            reasons.append(f"SVG 가 아닌 요소: {element.tag}")
            continue
        name = _local_name(element.tag)
        if name in FORBIDDEN_SVG_ELEMENTS:
            reasons.append(f"쓰면 안 되는 요소: <{name}>")
        for attribute, value in element.attrib.items():
            attribute_name = _local_name(attribute)
            if attribute_name.lower().startswith("on"):
                reasons.append(f"이벤트 속성: <{name} {attribute_name}>")
            if attribute_name == "href" and not value.startswith("#"):
                reasons.append(f"<{name}> 의 href 가 문서 밖을 가리킵니다: {value}")
            reasons += _url_reasons(value, f"<{name} {attribute_name}>")
        if name == "style" and element.text:
            if "@import" in element.text.lower():
                reasons.append("<style> 에 @import 가 있습니다")
            reasons += _url_reasons(element.text, "<style>")
    return reasons


def reserialize_svg(svg: str) -> str:
    # 검사한 트리를 다시 직렬화해 렌더 — 주석 · 처리 지시가 빠지고, 렌더하는 것이 검사한 것과 같아짐
    return ElementTree.tostring(ElementTree.fromstring(svg), encoding="unicode")


def svg_canvas_size(svg: str, settings: Settings) -> tuple[int, int]:
    # viewBox 비율을 따르되 너비는 설정값 — 일러스트 프롬프트가 같은 크기를 요구함
    view_box = ElementTree.fromstring(svg).get("viewBox")
    width = settings.images.width
    if view_box is None:
        return width, settings.images.height
    parts = view_box.replace(",", " ").split()
    if len(parts) != 4:
        return width, settings.images.height
    try:
        box_width, box_height = float(parts[2]), float(parts[3])
    except ValueError:
        return width, settings.images.height
    if box_width <= 0 or box_height <= 0:
        return width, settings.images.height
    return width, round(width * box_height / box_width)
