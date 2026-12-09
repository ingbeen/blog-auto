import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

from blog_auto.agent.failures import FailureKind
from blog_auto.collector.http import Api, ApiCaller, ApiResponse, CollectorError
from blog_auto.config import ROBOTS_ABSENT, ScrapeScreenConfig

ROBOTS_PATH = "/robots.txt"
SKIPPED_TAGS = frozenset({"script", "style"})
SHAPE_PREVIEW_CHARS = 12


@dataclass(frozen=True)
class ScreenResult:
    id: str
    url: str
    lines: tuple[str, ...]
    skipped: str | None


def classify_robots(response: ApiResponse) -> FailureKind | None:
    if response.status in (200, 404):
        return None
    if response.status == 429:
        return FailureKind.LIMIT
    return FailureKind.OTHER


def classify_page(response: ApiResponse) -> FailureKind | None:
    if response.status == 200:
        return None
    if response.status == 429:
        return FailureKind.LIMIT
    return FailureKind.OTHER


def robots_shape(response: ApiResponse) -> str:
    if response.status == 404:
        return ROBOTS_ABSENT
    if response.status == 200:
        return hashlib.sha256(response.text.encode("utf-8")).hexdigest()
    raise RuntimeError(
        f"내부 불변조건 위반: 분류를 지난 robots.txt 응답이 200 · 404 가 아님 (status={response.status})"
    )


def headline_lines(html: str, min_chars: int) -> list[str]:
    if min_chars < 1:
        raise ValueError(f"min_chars 는 1 이상이어야 합니다 (받은 {min_chars})")
    parser = _AnchorText()
    parser.feed(html)
    parser.close()
    seen: set[str] = set()
    lines: list[str] = []
    for text in parser.texts:
        if len(text) >= min_chars and text not in seen:
            seen.add(text)
            lines.append(text)
    return lines


def fetch_screens(
    caller: ApiCaller, screens: Sequence[ScrapeScreenConfig], *, line_chars_min: int
) -> list[ScreenResult]:
    robots: dict[str, str | None] = {}
    results: list[ScreenResult] = []
    for screen in screens:
        if screen.host not in robots:
            robots[screen.host] = _robots_refusal(caller, screen)
        refusal = robots[screen.host]
        if refusal is not None:
            results.append(ScreenResult(screen.id, screen.url, (), refusal))
            continue
        try:
            response = caller.call(Api.SCREEN, "GET", screen.url, endpoint=screen.url, classify=classify_page)
        except CollectorError as exc:
            results.append(ScreenResult(screen.id, screen.url, (), f"화면을 받지 못했습니다 — {exc}"))
            continue
        results.append(ScreenResult(screen.id, screen.url, tuple(headline_lines(response.text, line_chars_min)), None))
    return results


def _robots_refusal(caller: ApiCaller, screen: ScrapeScreenConfig) -> str | None:
    parts = urlsplit(screen.url)
    url = urlunsplit((parts.scheme, parts.netloc, ROBOTS_PATH, "", ""))
    try:
        response = caller.call(Api.SCREEN, "GET", url, endpoint=url, classify=classify_robots)
    except CollectorError as exc:
        return f"robots.txt 를 받지 못해 {screen.host} 의 화면을 받지 않았습니다 — {exc}"
    found = robots_shape(response)
    if found == screen.robots:
        return None
    return (
        f"robots.txt 가 확인해 둔 모양과 달라 {screen.host} 의 화면을 받지 않았습니다"
        f" (지금 {found[:SHAPE_PREVIEW_CHARS]} · 설정 {screen.robots[:SHAPE_PREVIEW_CHARS]})"
        " → 사람이 robots.txt 를 다시 읽고 허용이면 config.toml 의 [[scrape.screens]] robots 를 고치세요"
    )


class _AnchorText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.texts: list[str] = []
        self._anchor_depth = 0
        self._skipped_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIPPED_TAGS:
            self._skipped_depth += 1
        elif tag == "a":
            if self._anchor_depth == 0:
                self._parts = []
            self._anchor_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIPPED_TAGS:
            self._skipped_depth = max(self._skipped_depth - 1, 0)
        elif tag == "a" and self._anchor_depth:
            self._anchor_depth -= 1
            if self._anchor_depth == 0:
                text = " ".join("".join(self._parts).split())
                if text:
                    self.texts.append(text)

    def handle_data(self, data: str) -> None:
        if self._anchor_depth and not self._skipped_depth:
            self._parts.append(data)
