"""출처 검사 — 블록의 source_ids · 공식 출처 도메인 · URL 실재 (DESIGN §7.3, D30 · D31)."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

import httpx

from blog_auto.gates.numbers import unsupported
from blog_auto.models import ListBlock, ParagraphBlock, PostDraft, QuoteBlock, Source, TableBlock


def is_official(host: str | None, domains: Iterable[str]) -> bool:
    """도메인 경계로 비교 — 정확히 같거나 `.<도메인>` 으로 끝날 때만. 끝부분 글자 일치로 세면 언론사
    `gokorea.kr` 이 `korea.kr` 에 걸린다 ([실측] 2026-11-18, docs/POC.md P11)."""
    if not host:
        return False
    host = host.lower().rstrip(".")
    for domain in domains:
        bare = domain.lower().strip(".")
        if host == bare or host.endswith(f".{bare}"):
            return True
    return False


def official_sources(sources: Iterable[Source], domains: Collection[str]) -> list[Source]:
    # 모델이 적은 is_official 이 아니라 도메인으로 센다
    return [source for source in sources if is_official(source.url.host, domains)]


def check_block_sources(draft: PostDraft, research_ids: Collection[str], allowed: frozenset[Decimal]) -> list[str]:
    """source_ids 는 리서치 출처 id 만 가리키고, 리서치로 확인해야 하는 숫자가 든 블록에는 반드시 있다."""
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


# ---------------------------------------------------------------- URL 실재


class UrlStatus(StrEnum):
    OK = "ok"
    MISSING = "missing"  # 404 · 410 — 없는 페이지
    UNREACHABLE = "unreachable"  # 접속 자체가 안 됨 (없는 도메인 등)
    UNCERTAIN = "uncertain"  # 401 · 403 · 429 · 5xx · 시간 초과 — 봇을 막는 공공 누리집이 있어 있는 페이지로 본다


@dataclass(frozen=True)
class UrlCheck:
    status: UrlStatus
    detail: str

    @property
    def is_dead(self) -> bool:
        return self.status in (UrlStatus.MISSING, UrlStatus.UNREACHABLE)


class UrlChecker:
    """HEAD 로 보고, 실패한 것만 GET 으로 다시 본다 (HEAD 를 받지 않는 서버가 있음). 같은 URL 은 한 번만 확인한다."""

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
            pass  # 시간 초과 등 — GET 으로 다시 본다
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
