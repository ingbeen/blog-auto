from collections.abc import Collection, Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

import httpx

from blog_auto.gates.numbers import unsupported
from blog_auto.models import ListBlock, ParagraphBlock, PostDraft, QuoteBlock, Source, TableBlock

LINK_CHECK_AGENT = "blog-auto-linkcheck/0.1"


def is_official(host: str | None, domains: Iterable[str]) -> bool:
    if not host:
        return False
    host = host.lower().rstrip(".")
    for domain in domains:
        bare = domain.lower().strip(".")
        if host == bare or host.endswith(f".{bare}"):
            return True
    return False


def official_sources(sources: Iterable[Source], domains: Collection[str]) -> list[Source]:
    return [source for source in sources if is_official(source.url.host, domains)]


def check_block_sources(draft: PostDraft, research_ids: Collection[str], allowed: frozenset[Decimal]) -> list[str]:
    reasons = []
    for index, block in enumerate(draft.blocks):
        if not isinstance(block, ParagraphBlock | ListBlock | QuoteBlock | TableBlock):
            continue
        unknown = [source_id for source_id in block.source_ids if source_id not in research_ids]
        if unknown:
            reasons.append(f"블록 {index}({block.type}): 리서치에 없는 source_ids {unknown} → 리서치 출처 id 만 쓰세요")
        if not block.source_ids and any(unsupported(line, allowed) for line in block.text_lines()):
            reasons.append(
                f"블록 {index}({block.type}): 숫자 · 날짜가 있는데 source_ids 가 비었습니다 → 근거 출처 id 를 다세요"
            )
    return reasons


class UrlStatus(StrEnum):
    OK = "ok"
    MISSING = "missing"
    UNREACHABLE = "unreachable"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class UrlCheck:
    status: UrlStatus
    detail: str

    @property
    def is_dead(self) -> bool:
        return self.status in (UrlStatus.MISSING, UrlStatus.UNREACHABLE)


class UrlChecker:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client
        self._cache: dict[str, UrlCheck] = {}

    def check(self, url: str) -> UrlCheck:
        if url not in self._cache:
            self._cache[url] = self._check(url)
        return self._cache[url]

    def _check(self, url: str) -> UrlCheck:
        try:
            head = self._client.head(url)
            if head.status_code < 400:
                return UrlCheck(UrlStatus.OK, f"HEAD {head.status_code}")
        except httpx.ConnectError as exc:
            return UrlCheck(UrlStatus.UNREACHABLE, f"접속 실패: {exc}")
        except httpx.HTTPError:
            pass
        try:
            with self._client.stream("GET", url) as response:
                code = response.status_code
        except httpx.ConnectError as exc:
            return UrlCheck(UrlStatus.UNREACHABLE, f"접속 실패: {exc}")
        except httpx.HTTPError as exc:
            return UrlCheck(UrlStatus.UNCERTAIN, f"{type(exc).__name__}: {exc}")
        if code < 400:
            return UrlCheck(UrlStatus.OK, f"GET {code}")
        if code in (404, 410):
            return UrlCheck(UrlStatus.MISSING, f"GET {code}")
        return UrlCheck(UrlStatus.UNCERTAIN, f"GET {code}")
