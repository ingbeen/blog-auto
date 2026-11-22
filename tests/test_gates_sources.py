"""출처 검사 — 공식 도메인 경계 · 블록의 source_ids · URL 실재 (DESIGN §7.3, D30 · D31)."""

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
    """공식 도메인은 경계로 비교한다 — 언론사 gokorea.kr 이 korea.kr 에 걸리지 않게 ([실측] 2026-11-18 P11).

    Given: 공식 도메인 목록과 여러 호스트 (대소문자 · 끝의 점 · 앞뒤에 붙은 이름)
    When: 공식인지 보면
    Then: 정확히 같거나 .<도메인> 으로 끝날 때만 공식
    """
    assert is_official(host, DOMAINS) is official


def test_official_count_ignores_model_flag() -> None:
    """공식 출처 수는 모델이 적은 is_official 이 아니라 도메인으로 센다.

    Given: is_official=true 로 적힌 gokorea.kr 출처와 is_official=false 로 적힌 korea.kr 출처
    When: 공식 출처를 고르면
    Then: korea.kr 하나
    """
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
    """블록의 source_ids 는 리서치 출처 id 만 — 모르는 id 는 실패다.

    Given: 리서치 출처가 s1 뿐인데 s9 를 가리키는 문단
    When: 검사하면
    Then: 사유 하나에 s9
    """
    reasons = check_block_sources(_draft(_paragraph("신청은 홈택스에서 해요.", "s1", "s9")), {"s1"}, ALLOWED)

    assert len(reasons) == 1
    assert "s9" in reasons[0]


def test_factual_number_needs_a_source() -> None:
    """리서치로 확인해야 하는 숫자가 든 블록에는 source_ids 가 있어야 한다 — 오늘 날짜 같은 허용 값은 예외.

    Given: 출처 없는 문단 셋 — 금액, 「2026년 11월 기준」, 숫자 없음
    When: 검사하면
    Then: 금액 문단(블록 0)만 실패
    """
    draft = _draft(
        _paragraph("최대 300만 원을 받아요."),
        _paragraph("2026년 11월 기준으로 정리했어요."),
        _paragraph("대상인지 먼저 확인하세요."),
    )

    reasons = check_block_sources(draft, {"s1"}, ALLOWED)

    assert len(reasons) == 1
    assert reasons[0].startswith("블록 0(paragraph)")


def test_heading_has_no_source_ids_to_check() -> None:
    """경계: 소제목은 source_ids 칸이 없어 이 검사 대상이 아니다 — 소제목의 숫자는 숫자 대조가 본다.

    Given: 숫자가 든 소제목
    When: 검사하면
    Then: 사유 없음
    """
    assert check_block_sources(_draft(HeadingBlock(type="heading", text="최대 300만 원")), {"s1"}, ALLOWED) == []


# ---------------------------------------------------------------- URL 실재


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
    """HEAD 가 되면 끝, 실패한 것만 GET 으로 다시 본다. 404 · 410 은 없는 페이지, 403 · 5xx 는 판단 보류.

    Given: HEAD · GET 이 각각 정한 코드를 돌려주는 서버
    When: 확인하면
    Then: 정한 상태, 보낸 요청 순서
    """
    seen: list[str] = []

    result = _checker(_by_method(head, get), seen).check(URL)

    assert result.status is status
    assert seen == methods


def test_unreachable_host_is_dead_without_get() -> None:
    """접속 자체가 안 되면(없는 도메인 등) GET 을 보내지 않고 접속 불가 — 지어낸 출처의 신호다.

    Given: 연결 단계에서 ConnectError 가 나는 서버
    When: 확인하면
    Then: UNREACHABLE, is_dead, 요청은 HEAD 하나
    """
    seen: list[str] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("이름을 찾지 못함", request=request)

    result = _checker(refuse, seen).check(URL)

    assert result.status is UrlStatus.UNREACHABLE
    assert result.is_dead
    assert seen == ["HEAD"]


def test_head_timeout_falls_back_to_get() -> None:
    """HEAD 가 시간 초과면 GET 으로 다시 본다 — HEAD 를 늦게 받는 서버가 있다.

    Given: HEAD 는 시간 초과, GET 은 200 인 서버
    When: 확인하면
    Then: OK
    """
    seen: list[str] = []

    def slow_head(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            raise httpx.ReadTimeout("늦음", request=request)
        return httpx.Response(200)

    assert _checker(slow_head, seen).check(URL).status is UrlStatus.OK


def test_same_url_is_checked_once() -> None:
    """같은 URL 은 한 실행에서 한 번만 확인한다 — 리서치 · 재작성이 같은 출처를 다시 봐도.

    Given: HEAD 200 서버
    When: 같은 URL 을 두 번 확인하면
    Then: 요청은 하나
    """
    seen: list[str] = []
    checker = _checker(_by_method(200, 200), seen)

    checker.check(URL)
    checker.check(URL)

    assert seen == ["HEAD"]
