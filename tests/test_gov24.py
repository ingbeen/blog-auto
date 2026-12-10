import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.collector.gov24 import PAGES_MAX, ROWS_PER_PAGE, VIEWS_CONDITION, Gov24Client, normalized_names
from blog_auto.collector.http import Api, ApiCaller, CallLimit, CollectorError

FIXTURES = Path(__file__).parent / "fixtures" / "collector"
NOW = datetime(2026, 12, 10, 15, 0, tzinfo=KST)
SERVICE_KEY = "data-go-kr-key-0001"
Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class MemoryCallLog:
    records: list[dict[str, Any]] = field(default_factory=list)

    def count(self, api: Api, since: datetime) -> int:
        return 0

    def record(self, api: Api, **fields: Any) -> None:
        self.records.append({"api": api, **fields})


def _page(rows: int | None = None, **header: int) -> str:
    recorded = json.loads((FIXTURES / "gov24-servicelist.json").read_text(encoding="utf-8"))
    if rows is not None:
        sample = recorded["data"][0]
        recorded["data"] = [{**sample, "서비스ID": f"{index:012d}"} for index in range(rows)]
    return json.dumps({**recorded, **header}, ensure_ascii=False)


def _client(*replies: httpx.Response) -> tuple[Gov24Client, list[httpx.Request]]:
    queue = list(replies)
    sent: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    caller = ApiCaller(
        httpx.Client(transport=httpx.MockTransport(handle)),
        MemoryCallLog(),
        {api: CallLimit(per_day=100, per_month=None) for api in Api},
        now=lambda: NOW,
        known_secrets=(SERVICE_KEY,),
        sleep=lambda _: None,
    )
    return Gov24Client(caller, SecretStr(SERVICE_KEY)), sent


@pytest.mark.parametrize(
    ("service_name", "expected"),
    [
        ("국민내일배움카드", ["국민내일배움카드"]),
        ("자산형성지원사업(청년내일저축계좌)", ["자산형성지원사업", "청년내일저축계좌"]),
        ("무료 법률상담 서비스(국민)", ["무료법률상담서비스"]),
        ("생활안정자금(융자)", ["생활안정자금"]),
        ("K-패스", ["K패스"]),
        ("의료급여 (의료급여)", ["의료급여"]),
        ("출산전후(유산ㆍ사산)휴가 급여", ["출산전후휴가급여", "유산사산"]),
        ("국가장학금 Ⅰ유형 (학생직접지원형)", ["국가장학금유형", "학생직접지원형"]),
        ("지역화폐（강남사랑상품권）", ["지역화폐", "강남사랑상품권"]),
    ],
    ids=[
        "plain",
        "alias_in_parentheses",
        "two_char_alias_dropped",
        "two_char_alias_dropped_second",
        "punctuation_removed_three_chars_kept",
        "same_alias_once",
        "alias_in_the_middle",
        "roman_numeral_removed",
        "full_width_parentheses",
    ],
)
def test_normalized_names_split_the_alias_and_keep_names_of_three_chars_or_more(
    service_name: str, expected: list[str]
) -> None:
    assert normalized_names(service_name) == expected


def test_service_list_request_carries_the_views_condition_and_the_key() -> None:
    client, sent = _client(httpx.Response(200, text=_page()))

    services = client.popular_services(30000)

    params = sent[0].url.params
    assert (params[VIEWS_CONDITION], params["perPage"], params["page"], params["serviceKey"]) == (
        "30000",
        str(ROWS_PER_PAGE),
        "1",
        SERVICE_KEY,
    )
    assert [service.name for service in services] == [
        "국민내일배움카드",
        "자산형성지원사업(청년내일저축계좌)",
        "무료 법률상담 서비스(국민)",
    ]


@pytest.mark.parametrize(
    ("match_count", "page_rows"), [(ROWS_PER_PAGE, [ROWS_PER_PAGE]), (ROWS_PER_PAGE + 1, [ROWS_PER_PAGE, 1])]
)
def test_pages_follow_the_match_count_not_the_total_count(match_count: int, page_rows: list[int]) -> None:
    pages = [httpx.Response(200, text=_page(rows, matchCount=match_count, totalCount=10874)) for rows in page_rows]
    client, sent = _client(*pages)

    services = client.popular_services(30000)

    assert (len(sent), len(services)) == (len(page_rows), match_count)


def test_fewer_rows_than_the_match_count_is_a_failure_not_a_short_list() -> None:
    client, _ = _client(httpx.Response(200, text=_page(100, matchCount=194)))

    with pytest.raises(CollectorError, match="194건이라면서 100건만") as excinfo:
        client.popular_services(30000)

    assert excinfo.value.kind is FailureKind.OTHER


def test_a_row_under_the_views_minimum_stops_on_the_first_page() -> None:
    client, sent = _client(httpx.Response(200, text=_page(matchCount=10874)))

    with pytest.raises(CollectorError, match="조회수 조건을 지키지 않았습니다") as excinfo:
        client.popular_services(100000)

    assert (excinfo.value.kind, len(sent)) == (FailureKind.OTHER, 1)


def test_more_matches_than_the_page_cap_fails_on_the_first_page() -> None:
    client, sent = _client(httpx.Response(200, text=_page(matchCount=PAGES_MAX * ROWS_PER_PAGE + 1)))

    with pytest.raises(CollectorError, match="gov24_views_min") as excinfo:
        client.popular_services(30000)

    assert (excinfo.value.kind, len(sent)) == (FailureKind.OTHER, 1)


def test_reply_without_a_key_is_an_auth_failure() -> None:
    client, _ = _client(httpx.Response(401, text=(FIXTURES / "gov24-401.json").read_text(encoding="utf-8")))

    with pytest.raises(CollectorError) as excinfo:
        client.popular_services(30000)

    assert excinfo.value.kind is FailureKind.AUTH


@pytest.mark.parametrize(
    "body",
    [
        "<html>",
        json.dumps({"data": "목록 아님", "matchCount": 1}),
        json.dumps({"data": [], "matchCount": "1"}),
        json.dumps({"data": [{"서비스ID": "1", "서비스명": "가나다", "조회수": "1000"}], "matchCount": 1}),
        json.dumps({"data": [{"서비스명": "가나다", "조회수": 1000}], "matchCount": 1}),
    ],
    ids=["not_json", "data_not_a_list", "match_count_not_a_number", "views_not_a_number", "missing_service_id"],
)
def test_unexpected_reply_shape_is_a_failure_not_an_empty_list(body: str) -> None:
    client, _ = _client(httpx.Response(200, text=body))

    with pytest.raises(CollectorError, match="정부24 응답 모양") as excinfo:
        client.popular_services(1)

    assert excinfo.value.kind is FailureKind.OTHER


def test_views_minimum_under_one_is_rejected() -> None:
    client, sent = _client(httpx.Response(200, text=_page()))

    with pytest.raises(ValueError, match="조회수 하한"):
        client.popular_services(0)

    assert sent == []
