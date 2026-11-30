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


def test_signature_signs_timestamp_method_uri() -> None:
    expected = base64.b64encode(
        hmac.new(b"secret", b"1457082455307.GET./ncc/campaigns", hashlib.sha256).digest()
    ).decode()

    assert signature("1457082455307", "GET", "/ncc/campaigns", "secret") == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(30300, 30300), ("1,250", 1250), ("< 10", None), ("<10", None), (None, None), (True, None)],
)
def test_parse_count_keeps_exact_numbers_only(value: object, expected: int | None) -> None:
    assert parse_count(value) == expected


def test_keyword_stats_sends_compact_hints_with_signed_headers() -> None:
    handler, sent = _replies(httpx.Response(200, text=_fixture("searchad-keywordstool.json")))

    _searchad(handler, []).keyword_stats(["청년 지원", "월세 지원"])

    request = sent[0]
    assert request.url.params["hintKeywords"] == "청년지원,월세지원"
    assert request.headers["X-Timestamp"] == "1457082455307"
    assert request.headers["X-Signature"] == signature("1457082455307", "GET", "/keywordstool", AD_SECRET)


def test_keyword_stats_keep_competition_text_and_read_under_ten_as_none() -> None:
    handler, _ = _replies(httpx.Response(200, text=_fixture("searchad-keywordstool.json")))

    stats = {stat.keyword: stat for stat in _searchad(handler, []).keyword_stats(["연말정산"])}

    own = stats["연말정산"]
    under_ten = stats["연말정산양식"]
    assert len(stats) == 11
    assert (own.monthly_pc, own.monthly_mobile, own.comp_idx) == (30300, 21200, "높음")
    assert (under_ten.monthly_pc, under_ten.volume) == (None, 10)


@pytest.mark.parametrize("hints", [[], ["a", "b", "c", "d", "e", "f"], ["연말정산", "  "]])
def test_keyword_stats_rejects_bad_hint_lists(hints: list[str]) -> None:
    handler, sent = _replies()

    with pytest.raises(ValueError, match="힌트"):
        _searchad(handler, []).keyword_stats(hints)

    assert sent == []


def test_keyword_stats_waits_and_retries_once_on_429() -> None:
    handler, sent = _replies(httpx.Response(429), httpx.Response(200, text=_fixture("searchad-under-ten.json")))
    sleeps: list[float] = []

    stats = _searchad(handler, sleeps).keyword_stats(["기준금리"])

    assert [stat.monthly_pc for stat in stats] == [None]
    assert sleeps == [60.0]
    assert len(sent) == 2


@pytest.mark.parametrize(("statuses", "kind"), [((429, 429), FailureKind.LIMIT), ((403,), FailureKind.AUTH)])
def test_keyword_stats_429_twice_is_limit_and_403_is_auth(statuses: tuple[int, ...], kind: FailureKind) -> None:
    handler, _ = _replies(*(httpx.Response(status) for status in statuses))

    with pytest.raises(CollectorError) as excinfo:
        _searchad(handler, []).keyword_stats(["연말정산"])

    assert excinfo.value.kind is kind


def test_keyword_stats_keeps_interval_between_calls() -> None:
    ticks = iter([0.0, 0.2, 1.0])
    handler, _ = _replies(*(httpx.Response(200, text=_fixture("searchad-under-ten.json")) for _ in range(2)))
    sleeps: list[float] = []
    client = _searchad(handler, sleeps, monotonic=lambda: next(ticks))

    client.keyword_stats(["기준금리"])
    client.keyword_stats(["기준금리"])

    assert sleeps == [pytest.approx(0.8)]


def _hub_auth() -> ApiHubAuth:
    return ApiHubAuth(SecretStr(HUB_ID), SecretStr(HUB_SECRET))


def test_news_titles_are_cleaned_and_sorted_by_date() -> None:
    handler, sent = _replies(httpx.Response(200, text=_fixture("search-news.json")))

    items = NaverSearchClient(_caller(handler), _hub_auth()).news("한국은행 발표", 3)

    assert len(items) == 3
    assert sent[0].url.path == "/search/v1/news"
    assert sent[0].headers["X-NCP-APIGW-API-KEY-ID"] == HUB_ID
    assert sent[0].url.params["sort"] == "date"
    assert "&quot;" not in items[0].title
    assert '"성장 동력' in items[0].title
    assert all("<b>" not in item.title for item in items)


BLOG_REPLY = {
    "total": 2,
    "start": 1,
    "display": 2,
    "items": [
        {
            "title": "<b>연말정산</b> 미리보기 &amp; 공제",
            "link": "https://blog.naver.com/aaa/1",
            "bloggerlink": "https://blog.naver.com/aaa",
        },
        {"title": "<b>연말정산</b> 일정", "link": "https://blog.naver.com/bbb/2", "bloggerlink": None},
    ],
}


def test_blog_search_asks_by_relevance_and_cleans_titles() -> None:
    handler, sent = _replies(httpx.Response(200, json=BLOG_REPLY))

    items = NaverSearchClient(_caller(handler), _hub_auth()).blog("연말정산", 30)

    assert sent[0].url.path == "/search/v1/blog"
    assert (sent[0].url.params["sort"], sent[0].url.params["display"]) == ("sim", "30")
    assert [(item.title, item.blogger_link) for item in items] == [
        ("연말정산 미리보기 & 공제", "https://blog.naver.com/aaa"),
        ("연말정산 일정", ""),
    ]


def test_hub_401_is_auth_failure() -> None:
    handler, _ = _replies(httpx.Response(401, text=_fixture("apihub-401.json")))

    with pytest.raises(CollectorError) as excinfo:
        NaverSearchClient(_caller(handler), _hub_auth()).news("기준금리", 1)

    assert excinfo.value.kind is FailureKind.AUTH


def test_datalab_sends_one_keyword_per_group_and_parses_daily() -> None:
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
    handler, sent = _replies()

    with pytest.raises(ValueError, match="1 ~ 5"):
        DatalabClient(_caller(handler), _hub_auth()).daily_ratios(
            ["a", "b", "c", "d", "e", "f"], date(2026, 11, 1), date(2026, 11, 2)
        )

    assert sent == []


def _series(client: EcosClient) -> list[tuple[str, float, str | None]]:
    return client.series(stat_code="722Y001", item_code="0101000", cycle="M", start="202511", end="202610", max_rows=12)


def test_ecos_key_goes_to_url_but_not_to_record() -> None:
    handler, sent = _replies(httpx.Response(200, text=_fixture("ecos-statisticsearch.json")))
    log = MemoryCallLog()

    points = _series(EcosClient(_caller(handler, log=log), SecretStr(ECOS_KEY)))

    assert ECOS_KEY in str(sent[0].url)
    assert log.records[0]["endpoint"] == "StatisticSearch/json/kr/1/12/722Y001/M/202511/202610/0101000"
    assert len(points) == 12
    assert points[0] == ("202511", pytest.approx(2.5), "연%")


def test_ecos_no_data_is_empty_not_error() -> None:
    handler, _ = _replies(httpx.Response(200, text=_fixture("ecos-info-200.json")))

    assert _series(EcosClient(_caller(handler), SecretStr(ECOS_KEY))) == []


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        (_fixture("ecos-info-100.json"), FailureKind.AUTH),
        (
            '{"RESULT": {"CODE": "ERROR-602", "MESSAGE": "과도한 OpenAPI호출로 이용이 제한되었습니다."}}',
            FailureKind.LIMIT,
        ),
    ],
)
def test_ecos_error_code_in_a_200_body_is_auth_or_limit(body: str, kind: FailureKind) -> None:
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
    good = {"TIME": "202609", "DATA_VALUE": "2.5", "UNIT_NAME": "연%"}
    body = json.dumps({"StatisticSearch": {"list_total_count": 2, "row": [good, row]}})
    handler, _ = _replies(httpx.Response(200, text=body))

    with pytest.raises(CollectorError) as excinfo:
        _series(EcosClient(_caller(handler), SecretStr(ECOS_KEY)))

    assert excinfo.value.kind is FailureKind.OTHER


def test_ecos_row_without_number_is_skipped() -> None:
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
    assert period_range(cycle, lookback, today) == expected
