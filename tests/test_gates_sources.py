from collections.abc import Callable
from datetime import date

import httpx
import pytest

from blog_auto.gates.numbers import allowed_values
from blog_auto.gates.sources import (
    UrlChecker,
    UrlStatus,
    check_block_sources,
    is_official,
    official_sources,
)
from blog_auto.models import HeadingBlock, ParagraphBlock, PostDraft, Source

DOMAINS = (".go.kr", "korea.kr", "bok.or.kr")
ALLOWED = allowed_values(date(2026, 11, 18), [])
URL = "https://www.nts.go.kr/notice/1"
SOURCE = {"title": "t", "publisher": "p", "published_at": None}


@pytest.mark.parametrize(
    ("host", "official"),
    [
        ("korea.kr", True),
        ("www.korea.kr", True),
        ("WWW.KOREA.KR.", True),
        ("www.nts.go.kr", True),
        ("gokorea.kr", False),
        ("korea.kr.example.com", False),
        ("example.com", False),
        (None, False),
    ],
)
def test_official_domain_is_compared_on_label_boundary(host: str | None, official: bool) -> None:
    assert is_official(host, DOMAINS) is official


def test_official_count_ignores_model_flag() -> None:
    sources = [
        Source.model_validate({**SOURCE, "id": "s1", "url": "https://www.gokorea.kr/a", "is_official": True}),
        Source.model_validate({**SOURCE, "id": "s2", "url": "https://www.korea.kr/b", "is_official": False}),
    ]

    assert [source.id for source in official_sources(sources, DOMAINS)] == ["s2"]


def _draft(*blocks: ParagraphBlock | HeadingBlock) -> PostDraft:
    return PostDraft(title="t", title_candidates=[], thumbnail_lines=[], tags=[], summary="s", blocks=list(blocks))


def _paragraph(text: str, *source_ids: str) -> ParagraphBlock:
    return ParagraphBlock(type="paragraph", text=text, align="left", source_ids=list(source_ids), emphasis=[])


def test_block_source_ids_must_point_to_research_sources() -> None:
    reasons = check_block_sources(_draft(_paragraph("신청은 홈택스에서 해요.", "s1", "s9")), {"s1"}, ALLOWED)

    assert len(reasons) == 1
    assert "s9" in reasons[0]


def test_factual_number_needs_a_source() -> None:
    draft = _draft(
        _paragraph("최대 300만 원을 받아요."),
        _paragraph("2026년 11월 기준으로 정리했어요."),
        _paragraph("대상인지 먼저 확인하세요."),
    )

    reasons = check_block_sources(draft, {"s1"}, ALLOWED)

    assert len(reasons) == 1
    assert reasons[0].startswith("블록 0(paragraph)")


def test_heading_has_no_source_ids_to_check() -> None:
    assert check_block_sources(_draft(HeadingBlock(type="heading", text="최대 300만 원")), {"s1"}, ALLOWED) == []


Handler = Callable[[httpx.Request], httpx.Response]


def _checker(handler: Handler, seen: list[str]) -> UrlChecker:
    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request.method)
        return handler(request)

    return UrlChecker(httpx.Client(transport=httpx.MockTransport(recording)))


def _by_method(head: int, get: int) -> Handler:
    return lambda request: httpx.Response(head if request.method == "HEAD" else get)


@pytest.mark.parametrize(
    ("head", "get", "status", "methods"),
    [
        (200, 500, UrlStatus.OK, ["HEAD"]),
        (405, 200, UrlStatus.OK, ["HEAD", "GET"]),
        (404, 404, UrlStatus.MISSING, ["HEAD", "GET"]),
        (410, 410, UrlStatus.MISSING, ["HEAD", "GET"]),
        (403, 403, UrlStatus.UNCERTAIN, ["HEAD", "GET"]),
        (503, 503, UrlStatus.UNCERTAIN, ["HEAD", "GET"]),
    ],
    ids=["head_ok", "head_refused_get_ok", "missing", "gone", "forbidden", "server_error"],
)
def test_head_first_then_get_only_on_failure(head: int, get: int, status: UrlStatus, methods: list[str]) -> None:
    seen: list[str] = []

    result = _checker(_by_method(head, get), seen).check(URL)

    assert result.status is status
    assert seen == methods


def test_unreachable_host_is_dead_without_get() -> None:
    seen: list[str] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("이름을 찾지 못함", request=request)

    result = _checker(refuse, seen).check(URL)

    assert result.status is UrlStatus.UNREACHABLE
    assert result.is_dead
    assert seen == ["HEAD"]


def test_head_timeout_falls_back_to_get() -> None:
    seen: list[str] = []

    def slow_head(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            raise httpx.ReadTimeout("늦음", request=request)
        return httpx.Response(200)

    assert _checker(slow_head, seen).check(URL).status is UrlStatus.OK


def test_same_url_is_checked_once() -> None:
    seen: list[str] = []
    checker = _checker(_by_method(200, 200), seen)

    checker.check(URL)
    checker.check(URL)

    assert seen == ["HEAD"]
