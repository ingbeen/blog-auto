"""API 클라이언트 4종 — 녹화한 실제 응답(2026-11-18)으로 요청 모양 · 해석 · 실패 갈래를 고정한다."""

import base64
import hashlib
import hmac
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.collector.apihub import ApiHubAuth
from blog_auto.collector.datalab import DatalabClient
from blog_auto.collector.ecos import EcosClient, period_range
from blog_auto.collector.http import Api, ApiCaller, CallLimit, CollectorError
from blog_auto.collector.naver_search import NaverSearchClient
from blog_auto.collector.searchad import SearchAdClient, parse_count, signature
from blog_auto.config import EcosCycle

FIXTURES = Path(__file__).parent / "fixtures" / "collector"
NOW = datetime(2026, 11, 18, 10, 0, tzinfo=KST)
ECOS_KEY = "ecos-key-abcdef123456"
HUB_ID = "hub-client-id-0001"
HUB_SECRET = "hub-client-secret-0001"
AD_SECRET = "ad-secret-key-0001"
Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class MemoryCallLog:
    records: list[dict[str, Any]] = field(default_factory=list)

    def count(self, api: Api, since: datetime) -> int:
        return 0

    def record(self, api: Api, **fields: Any) -> None:
        self.records.append({"api": api, **fields})


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _replies(*replies: httpx.Response) -> tuple[Handler, list[httpx.Request]]:
    queue = list(replies)
    sent: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return queue.pop(0)

    return handle, sent


def _caller(handler: Handler, sleeps: list[float] | None = None, log: MemoryCallLog | None = None) -> ApiCaller:
    limit = CallLimit(per_day=100, per_month=None)
    return ApiCaller(
        httpx.Client(transport=httpx.MockTransport(handler)),
        log or MemoryCallLog(),
        {api: limit for api in Api},
        now=lambda: NOW,
        known_secrets=(ECOS_KEY, HUB_ID, HUB_SECRET, AD_SECRET),
        sleep=(sleeps if sleeps is not None else []).append,
    )


def _searchad(handler: Handler, sleeps: list[float], monotonic: Callable[[], float] = lambda: 0.0) -> SearchAdClient:
    return SearchAdClient(
        _caller(handler, sleeps),
        customer_id=SecretStr("1234567"),
        api_key=SecretStr("ad-access-license-0001"),
        secret_key=SecretStr(AD_SECRET),
        interval_seconds=1.0,
        retry_wait_seconds=60.0,
        sleep=sleeps.append,
        monotonic=monotonic,
        clock_ms=lambda: 1457082455307,
    )


# ---------------------------------------------------------------- 검색광고


def test_signature_signs_timestamp_method_uri() -> None:
    """서명은 공식 가이드의 「타임스탬프.메서드.URI」를 비밀키로 HMAC-SHA256 한 Base64 다.

    Given: 가이드 예시 문자열 `1457082455307.GET./ncc/campaigns`
    When: 서명하면
    Then: 그 문자열의 HMAC-SHA256 Base64 와 같다
    """
    expected = base64.b64encode(
        hmac.new(b"secret", b"1457082455307.GET./ncc/campaigns", hashlib.sha256).digest()
    ).decode()

    assert signature("1457082455307", "GET", "/ncc/campaigns", "secret") == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(30300, 30300), ("1,250", 1250), ("< 10", None), ("<10", None), (None, None), (True, None)],
)
def test_parse_count_keeps_exact_numbers_only(value: object, expected: int | None) -> None:
    """월간 검색수는 정확한 숫자만 숫자로 — '< 10' 같은 값은 지어내지 않고 None (D77).

    Given: 정수 · 쉼표 숫자 · '< 10' · '<10' · None · bool
    When: 해석하면
    Then: 숫자만 int, 나머지 None
    """
    assert parse_count(value) == expected


def test_keyword_stats_sends_compact_hints_with_signed_headers() -> None:
    """힌트는 공백을 빼고 보낸다(공백이면 HTTP 400 실측). 헤더에 서명이 들어간다.

    Given: 힌트 「청년 지원」 · 「월세 지원」
    When: 조회하면
    Then: hintKeywords=청년지원,월세지원, X-Signature 는 타임스탬프 · GET · /keywordstool 서명
    """
    handler, sent = _replies(httpx.Response(200, text=_fixture("searchad-keywordstool.json")))

    _searchad(handler, []).keyword_stats(["청년 지원", "월세 지원"])

    request = sent[0]
    assert request.url.params["hintKeywords"] == "청년지원,월세지원"
    assert request.headers["X-Timestamp"] == "1457082455307"
    assert request.headers["X-Signature"] == signature("1457082455307", "GET", "/keywordstool", AD_SECRET)


def test_keyword_stats_parse_recorded_response() -> None:
    """녹화 응답: 정수 월간 검색수, '< 10' 은 None, 경쟁 정도는 한글 원문 그대로.

    Given: 「연말정산」 녹화 응답 (11행)
    When: 해석하면
    Then: 연말정산 30300 / 21200 / 높음, 연말정산양식 PC 는 None 이고 volume 은 모바일 10
    """
    handler, _ = _replies(httpx.Response(200, text=_fixture("searchad-keywordstool.json")))

    stats = {stat.keyword: stat for stat in _searchad(handler, []).keyword_stats(["연말정산"])}

    own = stats["연말정산"]
    under_ten = stats["연말정산양식"]
    assert len(stats) == 11
    assert (own.monthly_pc, own.monthly_mobile, own.comp_idx) == (30300, 21200, "높음")
    assert (under_ten.monthly_pc, under_ten.volume) == (None, 10)


@pytest.mark.parametrize("hints", [[], ["a", "b", "c", "d", "e", "f"], ["연말정산", "  "]])
def test_keyword_stats_rejects_bad_hint_lists(hints: list[str]) -> None:
    """힌트는 1 ~ 5개, 공백뿐인 힌트는 안 된다 (공식 스펙 「up to 5 keywords」).

    Given: 0개 · 6개 · 공백 힌트
    When: 조회하면
    Then: ValueError (요청 없음)
    """
    handler, sent = _replies()

    with pytest.raises(ValueError, match="힌트"):
        _searchad(handler, []).keyword_stats(hints)

    assert sent == []


def test_keyword_stats_waits_and_retries_once_on_429() -> None:
    """429 를 받으면 설정한 만큼 쉬고 1번만 다시 보낸다 (검색광고 API 공지 2020-12-18).

    Given: 429 다음 200, 재시도 대기 60초
    When: 조회하면
    Then: 성공, 60초 쉼, 요청 2번
    """
    handler, sent = _replies(httpx.Response(429), httpx.Response(200, text=_fixture("searchad-under-ten.json")))
    sleeps: list[float] = []

    stats = _searchad(handler, sleeps).keyword_stats(["기준금리"])

    assert [stat.monthly_pc for stat in stats] == [None]
    assert sleeps == [60.0]
    assert len(sent) == 2


@pytest.mark.parametrize(("statuses", "kind"), [((429, 429), FailureKind.LIMIT), ((403,), FailureKind.AUTH)])
def test_keyword_stats_failure_kinds(statuses: tuple[int, ...], kind: FailureKind) -> None:
    """429 가 두 번이면 limit, 403 이면 auth 로 멈춘다.

    Given: 429 · 429 또는 403
    When: 조회하면
    Then: 그 갈래의 CollectorError
    """
    handler, _ = _replies(*(httpx.Response(status) for status in statuses))

    with pytest.raises(CollectorError) as excinfo:
        _searchad(handler, []).keyword_stats(["연말정산"])

    assert excinfo.value.kind is kind


def test_keyword_stats_keeps_interval_between_calls() -> None:
    """연속 호출 사이에 설정 간격을 지킨다 — 0.2초 뒤 다시 부르면 0.8초 쉰다.

    Given: 간격 1초, 첫 호출 끝 0.0초 · 둘째 호출 시작 0.2초
    When: 두 번 조회하면
    Then: 0.8초 한 번 쉼
    """
    ticks = iter([0.0, 0.2, 1.0])
    handler, _ = _replies(*(httpx.Response(200, text=_fixture("searchad-under-ten.json")) for _ in range(2)))
    sleeps: list[float] = []
    client = _searchad(handler, sleeps, monotonic=lambda: next(ticks))

    client.keyword_stats(["기준금리"])
    client.keyword_stats(["기준금리"])

    assert sleeps == [pytest.approx(0.8)]


# ---------------------------------------------------------------- 네이버 검색 · 데이터랩 (API HUB)


def _hub_auth() -> ApiHubAuth:
    return ApiHubAuth(SecretStr(HUB_ID), SecretStr(HUB_SECRET))


def test_blog_total_reads_total_with_hub_headers() -> None:
    """블로그 문서 수는 응답의 total 이고, API HUB 인증 헤더로 1건만 요청한다.

    Given: 「기준금리」 녹화 응답 (total 5297811)
    When: 문서 수를 조회하면
    Then: 5297811, display=1, X-NCP-APIGW 헤더
    """
    handler, sent = _replies(httpx.Response(200, text=_fixture("search-blog.json")))

    total = NaverSearchClient(_caller(handler), _hub_auth()).blog_total("기준금리")

    request = sent[0]
    assert total == 5297811
    assert request.url.path == "/search/v1/blog"
    assert request.url.params["display"] == "1"
    assert request.headers["X-NCP-APIGW-API-KEY-ID"] == HUB_ID


def test_news_titles_are_cleaned_and_sorted_by_date() -> None:
    """뉴스는 최신순으로 받고, 제목의 <b> 태그 · &quot; 엔티티를 푼다.

    Given: 「한국은행 발표」 녹화 응답 (3건, 첫 제목에 &quot;)
    When: 뉴스를 받으면
    Then: 3건, sort=date, 첫 제목에 태그 · 엔티티 없음
    """
    handler, sent = _replies(httpx.Response(200, text=_fixture("search-news.json")))

    items = NaverSearchClient(_caller(handler), _hub_auth()).news("한국은행 발표", 3)

    assert len(items) == 3
    assert sent[0].url.params["sort"] == "date"
    assert "&quot;" not in items[0].title
    assert '"성장 동력' in items[0].title
    assert all("<b>" not in item.title for item in items)


def test_hub_401_is_auth_failure() -> None:
    """API HUB 인증 실패(401, 녹화 응답)는 auth 로 멈춘다.

    Given: 잘못된 키로 받은 401 응답
    When: 문서 수를 조회하면
    Then: CollectorError(auth)
    """
    handler, _ = _replies(httpx.Response(401, text=_fixture("apihub-401.json")))

    with pytest.raises(CollectorError) as excinfo:
        NaverSearchClient(_caller(handler), _hub_auth()).blog_total("기준금리")

    assert excinfo.value.kind is FailureKind.AUTH


def test_datalab_sends_one_keyword_per_group_and_parses_daily() -> None:
    """데이터랩은 그룹마다 키워드 하나 · 일간으로 요청하고, 키워드마다 {날짜: 비율} 을 돌려준다.

    Given: 기준금리 · 환율 28일 녹화 응답
    When: 일간 비율을 받으면
    Then: 요청 그룹 2개(각 키워드 1개, timeUnit=date), 각 28일, 기준금리 10-21 은 0.45171
    """
    handler, sent = _replies(httpx.Response(200, text=_fixture("datalab-search.json")))

    ratios = DatalabClient(_caller(handler), _hub_auth()).daily_ratios(
        ["기준금리", "환율"], date(2026, 10, 21), date(2026, 11, 17)
    )

    body = json.loads(sent[0].content)
    assert body["timeUnit"] == "date"
    assert body["keywordGroups"] == [
        {"groupName": "기준금리", "keywords": ["기준금리"]},
        {"groupName": "환율", "keywords": ["환율"]},
    ]
    assert {keyword: len(series) for keyword, series in ratios.items()} == {"기준금리": 28, "환율": 28}
    assert ratios["기준금리"][date(2026, 10, 21)] == pytest.approx(0.45171)


def test_datalab_rejects_more_than_five_groups() -> None:
    """한 요청은 5개 그룹까지다 (공식 문서 「최대 5개의 쌍」).

    Given: 키워드 6개
    When: 요청하면
    Then: ValueError (요청 없음)
    """
    handler, sent = _replies()

    with pytest.raises(ValueError, match="1 ~ 5"):
        DatalabClient(_caller(handler), _hub_auth()).daily_ratios(
            ["a", "b", "c", "d", "e", "f"], date(2026, 11, 1), date(2026, 11, 2)
        )

    assert sent == []


# ---------------------------------------------------------------- ECOS


def _series(client: EcosClient) -> list[tuple[str, float, str | None]]:
    return client.series(stat_code="722Y001", item_code="0101000", cycle="M", start="202511", end="202610", max_rows=12)


def test_ecos_key_goes_to_url_but_not_to_record() -> None:
    """ECOS 키는 URL 경로에만 들어가고 호출 기록의 경로에는 없다.

    Given: 기준금리 월별 녹화 응답
    When: 시계열을 받으면
    Then: 요청 URL 에 키, 기록 endpoint 에는 키 없음, 12개 점 (첫 점 202511 · 2.5 · 연%)
    """
    handler, sent = _replies(httpx.Response(200, text=_fixture("ecos-statisticsearch.json")))
    log = MemoryCallLog()

    points = _series(EcosClient(_caller(handler, log=log), SecretStr(ECOS_KEY)))

    assert ECOS_KEY in str(sent[0].url)
    assert log.records[0]["endpoint"] == "StatisticSearch/json/kr/1/12/722Y001/M/202511/202610/0101000"
    assert len(points) == 12
    assert points[0] == ("202511", pytest.approx(2.5), "연%")


def test_ecos_no_data_is_empty_not_error() -> None:
    """경계: 해당 데이터가 없으면(INFO-200, 녹화 응답) 오류가 아니라 빈 목록이다.

    Given: 2099년 기간의 녹화 응답
    When: 시계열을 받으면
    Then: []
    """
    handler, _ = _replies(httpx.Response(200, text=_fixture("ecos-info-200.json")))

    assert _series(EcosClient(_caller(handler), SecretStr(ECOS_KEY))) == []


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        (_fixture("ecos-info-100.json"), FailureKind.AUTH),
        # 개발 명세서 「에러-602 : 과도한 OpenAPI호출로 이용이 제한」 — 코드 꼴은 녹화한 INFO-200 과 같다고 봄
        (
            '{"RESULT": {"CODE": "ERROR-602", "MESSAGE": "과도한 OpenAPI호출로 이용이 제한되었습니다."}}',
            FailureKind.LIMIT,
        ),
    ],
)
def test_ecos_result_codes_in_http_200(body: str, kind: FailureKind) -> None:
    """ECOS 는 오류도 HTTP 200 본문의 RESULT.CODE 로 준다 — 잘못된 키는 auth, 602 는 limit.

    Given: INFO-100(녹화) · ERROR-602 본문
    When: 시계열을 받으면
    Then: 그 갈래의 CollectorError
    """
    handler, _ = _replies(httpx.Response(200, text=body))

    with pytest.raises(CollectorError) as excinfo:
        _series(EcosClient(_caller(handler), SecretStr(ECOS_KEY)))

    assert excinfo.value.kind is kind


@pytest.mark.parametrize(
    "row",
    [
        {"DATA_VALUE": "2.5", "UNIT_NAME": "연%"},
        {"TIME": None, "DATA_VALUE": "2.5", "UNIT_NAME": "연%"},
        ["202610", "2.5", "연%"],
    ],
)
def test_ecos_row_without_period_is_other_failure(row: object) -> None:
    """기간(TIME)을 읽을 수 없는 행이 하나라도 있으면 그 시리즈는 other 실패다 — 수집이 경고로 넘기는 오류로 끝난다.

    Given: 정상 행 하나 뒤에 TIME 이 없는 행 · TIME 이 null 인 행 · dict 가 아닌 행
    When: 시계열을 받으면
    Then: CollectorError(other)
    """
    good = {"TIME": "202609", "DATA_VALUE": "2.5", "UNIT_NAME": "연%"}
    body = json.dumps({"StatisticSearch": {"list_total_count": 2, "row": [good, row]}})
    handler, _ = _replies(httpx.Response(200, text=body))

    with pytest.raises(CollectorError) as excinfo:
        _series(EcosClient(_caller(handler), SecretStr(ECOS_KEY)))

    assert excinfo.value.kind is FailureKind.OTHER


def test_ecos_row_without_number_is_skipped() -> None:
    """경계: 기간은 있고 값이 숫자가 아닌 행('-' · 빈 값)은 오류가 아니라 그 점만 뺀다 — 값을 지어내지 않는다.

    Given: 정상 행, 값이 '-' 인 행, 값이 빈 행
    When: 시계열을 받으면
    Then: 정상 행 하나
    """
    rows = [
        {"TIME": "202609", "DATA_VALUE": "2.5", "UNIT_NAME": "연%"},
        {"TIME": "202610", "DATA_VALUE": "-", "UNIT_NAME": "연%"},
        {"TIME": "202611", "DATA_VALUE": None, "UNIT_NAME": "연%"},
    ]
    body = json.dumps({"StatisticSearch": {"list_total_count": 3, "row": rows}})
    handler, _ = _replies(httpx.Response(200, text=body))

    points = _series(EcosClient(_caller(handler), SecretStr(ECOS_KEY)))

    assert points == [("202609", pytest.approx(2.5), "연%")]


@pytest.mark.parametrize(
    ("cycle", "lookback", "today", "expected"),
    [
        ("M", 36, date(2026, 11, 18), ("202312", "202611")),
        ("M", 2, date(2026, 1, 15), ("202512", "202601")),
        ("D", 365, date(2026, 11, 18), ("20251119", "20261118")),
        ("D", 1, date(2026, 11, 18), ("20261118", "20261118")),
        ("Q", 4, date(2026, 11, 18), ("2026Q1", "2026Q4")),
        ("A", 3, date(2026, 11, 18), ("2024", "2026")),
    ],
)
def test_period_range_counts_back_lookback_periods(
    cycle: EcosCycle, lookback: int, today: date, expected: tuple[str, str]
) -> None:
    """기간은 오늘이 든 기간까지 lookback 개를 거슬러 센다 — 해 · 달 경계도 넘는다.

    Given: 주기 · lookback · 오늘
    When: 기간을 계산하면
    Then: ECOS 표기의 (시작, 끝)
    """
    assert period_range(cycle, lookback, today) == expected
