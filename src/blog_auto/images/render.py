import base64
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from playwright.sync_api import Browser, sync_playwright

from blog_auto.config import PALETTE_COLORS_MIN, REPO_ROOT, ImagesConfig
from blog_auto.fileio import write_bytes_atomic
from blog_auto.gates.svg import SVG_NS, check_svg

TEMPLATES_DIR = REPO_ROOT / "templates"
FONT_FILES = {400: "Pretendard-Regular.otf", 700: "Pretendard-Bold.otf"}
XLINK_NS = "http://www.w3.org/1999/xlink"
ElementTree.register_namespace("", SVG_NS)
ElementTree.register_namespace("xlink", XLINK_NS)

FONT_STATUS_JS = """async (family) => {
  await Promise.all(['400', '700'].map(weight => document.fonts.load(`${weight} 16px "${family}"`)));
  return [...document.fonts]
    .filter(face => face.family.replace(/"/g, '') === family)
    .map(face => ({weight: face.weight, status: face.status}));
}"""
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
#canvas svg * { font-family: "{{ font_family }}" !important; }
</style></head>
<body><div id="canvas">{{ svg | safe }}</div></body></html>
"""


class RenderError(Exception):
    pass


@dataclass(frozen=True)
class Rendered:
    path: Path
    width: int
    height: int
    overflow: bool = False


def png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise RenderError("PNG 가 아닙니다")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def font_paths(images: ImagesConfig) -> dict[int, Path]:
    return {weight: images.font_dir / name for weight, name in FONT_FILES.items()}


def font_face_css(images: ImagesConfig) -> str:
    rules = []
    for weight, path in font_paths(images).items():
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        rules.append(
            f'@font-face {{ font-family: "{images.font_family}"; font-weight: {weight}; '
            f'src: url(data:font/otf;base64,{encoded}) format("opentype"); }}'
        )
    return "\n".join(rules)


def palette_roles(palette: tuple[str, ...]) -> dict[str, str]:
    if len(palette) < PALETTE_COLORS_MIN:
        raise RuntimeError(f"내부 불변조건 위반: 설정 검사를 지난 palette 가 {len(palette)}색")
    return {
        "background": palette[0],
        "decoration": palette[1],
        "accent": palette[2],
        "stripe": palette[3],
        "text": palette[4],
    }


def reserialize_svg(svg: str) -> str:
    return ElementTree.tostring(ElementTree.fromstring(svg), encoding="unicode")


def svg_canvas_size(svg: str, width: int, height: int) -> tuple[int, int]:
    view_box = ElementTree.fromstring(svg).get("viewBox")
    parts = [] if view_box is None else view_box.replace(",", " ").split()
    try:
        box_width, box_height = (float(parts[2]), float(parts[3])) if len(parts) == 4 else (0.0, 0.0)
    except ValueError:
        return width, height
    if box_width <= 0 or box_height <= 0:
        return width, height
    return width, round(width * box_height / box_width)


class Renderer:
    def __init__(self, browser: Browser, images: ImagesConfig) -> None:
        self._browser = browser
        self._images = images
        self._font_face_css = font_face_css(images)
        self._env = Environment(
            loader=FileSystemLoader(TEMPLATES_DIR), autoescape=select_autoescape(["html"]), undefined=StrictUndefined
        )

    def render_html(
        self,
        html: str,
        out: Path,
        *,
        width: int,
        height: int,
        selector: str = "#canvas",
        fit_selector: str | None = None,
    ) -> Rendered:
        page = self._browser.new_page(viewport={"width": width, "height": height})
        try:
            page.route("**/*", lambda route: route.abort())
            page.set_content(html, wait_until="load")
            faces: list[dict[str, str]] = page.evaluate(FONT_STATUS_JS, self._images.font_family)
            if not faces or any(face["status"] != "loaded" for face in faces):
                raise RenderError(f"번들 폰트를 읽지 못했습니다 — {faces} → assets/fonts/ 파일을 확인하세요")
            overflow: bool = page.evaluate(OVERFLOW_JS, fit_selector or selector)
            data = page.locator(selector).screenshot()
        finally:
            page.close()
        write_bytes_atomic(out, data)
        png_width, png_height = png_size(data)
        return Rendered(out, png_width, png_height, overflow)

    def render_template(
        self, name: str, out: Path, *, width: int, height: int, fit_selector: str | None = None, **variables: Any
    ) -> Rendered:
        html = self._env.get_template(name).render(
            font_face_css=self._font_face_css,
            font_family=self._images.font_family,
            width=width,
            height=height,
            **variables,
        )
        return self.render_html(html, out, width=width, height=height, fit_selector=fit_selector)

    def render_svg(self, svg: str, out: Path) -> Rendered:
        reasons = check_svg(svg)
        if reasons:
            raise RenderError(f"검사를 통과하지 못한 SVG 는 렌더하지 않습니다 — {reasons}")
        width, height = svg_canvas_size(svg, self._images.width, self._images.height)
        html = self._env.from_string(SVG_PAGE).render(
            font_face_css=self._font_face_css,
            font_family=self._images.font_family,
            width=width,
            height=height,
            svg=reserialize_svg(svg),
        )
        return self.render_html(html, out, width=width, height=height)


@contextmanager
def chrome_renderer(chrome_path: Path, images: ImagesConfig) -> Iterator[Renderer]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome_path, headless=True)
        try:
            yield Renderer(browser, images)
        finally:
            browser.close()
