"""API 호출 공통 — 호출 전 상한 확인, 시도마다 기록, 정한 갈래만 1번 재시도, 비밀값 가림 (D76 · D78)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.collector.http import Api, ApiCaller, CallLimit, CollectorError, classify_by_status

NOW = datetime(2026, 11, 18, 10, 0, tzinfo=KST)
SECRET = "ecos-secret-key-0001"
URL = f"https://example.test/api/{SECRET}/data"
GENEROUS_LIMIT = CallLimit(per_day=10, per_month=100)


@dataclass
class MemoryCallLog:
    records: list[dict[str, Any]] = field(default_factory=list)
    earlier: list[tuple[Api, datetime]] = field(default_factory=list)

    def count(self, api: Api, since: datetime) -> int:
        times = [at for logged, at in self.earlier if logged is api]
        times += [record["called_at"] for record in self.records if record["api"] is api]
        return sum(1 for at in times if at >= since)

    def record(self, api: Api, **fields: Any) -> None:
        self.records.append({"api": api, **fields})


def _caller(
    responses: list[httpx.Response | Exception],
    log: MemoryCallLog,
    limit: CallLimit = GENEROUS_LIMIT,
    sleeps: list[float] | None = None,
) -> tuple[ApiCaller, list[httpx.Request]]:
    sent: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        reply = responses.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    caller = ApiCaller(
        httpx.Client(transport=httpx.MockTransport(handle)),
        log,
        {Api.ECOS: limit},
        now=lambda: NOW,
        known_secrets=(SECRET,),
        sleep=(sleeps if sleeps is not None else []).append,
    )
    return caller, sent


def _call(caller: ApiCaller, retry_waits: Mapping[FailureKind, float] | None = None) -> str:
    return caller.call(Api.ECOS, "GET", URL, endpoint="data", classify=classify_by_status, retry_waits=retry_waits).text


def test_day_limit_stops_before_sending() -> None:
    """오늘 상한만큼 이미 불렀으면 요청을 보내지 않고 limit 으로 멈춘다.

    Given: 일 상한 2, 오늘 이미 2회 호출
    When: 부르면
    Then: CollectorError(limit), 보낸 요청 0
    """
    log = MemoryCallLog(earlier=[(Api.ECOS, NOW - timedelta(hours=1))] * 2)
    caller, sent = _caller([httpx.Response(200, text="{}")], log, CallLimit(per_day=2, per_month=None))

    with pytest.raises(CollectorError) as excinfo:
        _call(caller)

    assert excinfo.value.kind is FailureKind.LIMIT
    assert sent == []


def test_yesterday_calls_do_not_count_for_today() -> None:
    """경계: 어제 호출은 오늘 상한에 들어가지 않는다 (KST 자정 기준).

    Given: 일 상한 1, 어제 23:59 에 1회
    When: 오늘 부르면
    Then: 보내고 성공
    """
    yesterday = NOW.replace(hour=0, minute=0) - timedelta(minutes=1)
    log = MemoryCallLog(earlier=[(Api.ECOS, yesterday)])
    caller, sent = _caller([httpx.Response(200, text="ok")], log, CallLimit(per_day=1, per_month=None))

    assert _call(caller) == "ok"
    assert len(sent) == 1


def test_month_limit_counts_from_first_day() -> None:
    """이번 달 상한은 1일 0시부터 센다.

    Given: 월 상한 2, 이번 달 3일에 2회 (오늘은 0회)
    When: 부르면
    Then: CollectorError(limit), 보낸 요청 0
    """
    log = MemoryCallLog(earlier=[(Api.ECOS, NOW.replace(day=3))] * 2)
    caller, sent = _caller([httpx.Response(200, text="{}")], log, CallLimit(per_day=10, per_month=2))

    with pytest.raises(CollectorError, match="이번 달") as excinfo:
        _call(caller)

    assert excinfo.value.kind is FailureKind.LIMIT
    assert sent == []


def test_each_attempt_is_recorded_and_retried_once() -> None:
    """정한 갈래(other)로 실패하면 쉰 뒤 1번만 다시 보내고, 두 시도 모두 기록한다.

    Given: 500 다음 200, other 재시도 대기 1.5초
    When: 부르면
    Then: 성공, 기록 2건(OTHER · OK), 1.5초 쉼
    """
    log = MemoryCallLog()
    sleeps: list[float] = []
    caller, _ = _caller([httpx.Response(500, text="err"), httpx.Response(200, text="ok")], log, sleeps=sleeps)

    text = _call(caller, retry_waits={FailureKind.OTHER: 1.5})

    assert text == "ok"
    assert [record["result"] for record in log.records] == ["OTHER", "OK"]
    assert sleeps == [1.5]


def test_auth_failure_is_not_retried() -> None:
    """재시도 갈래에 없는 실패(auth)는 다시 보내지 않고 바로 예외다.

    Given: 401, other 만 재시도
    When: 부르면
    Then: CollectorError(auth), 보낸 요청 1
    """
    log = MemoryCallLog()
    caller, sent = _caller([httpx.Response(401, text="no")], log)

    with pytest.raises(CollectorError) as excinfo:
        _call(caller, retry_waits={FailureKind.OTHER: 0})

    assert excinfo.value.kind is FailureKind.AUTH
    assert len(sent) == 1


def test_secret_in_url_is_masked_in_error_and_record() -> None:
    """URL 에 든 비밀값(ECOS 키)은 오류 문구 · 호출 기록 어디에도 남지 않는다.

    Given: URL 을 담은 네트워크 오류
    When: 부르면
    Then: 예외 문구와 기록의 오류에 비밀값이 없고 *** 가 있다
    """
    log = MemoryCallLog()
    caller, _ = _caller([httpx.ConnectError(f"connect failed: {URL}")], log)

    with pytest.raises(CollectorError) as excinfo:
        _call(caller)

    recorded_error = log.records[0]["raw"]["response"]["error"]
    assert SECRET not in str(excinfo.value)
    assert SECRET not in recorded_error
    assert "***" in recorded_error


def test_record_keeps_request_and_raw_body() -> None:
    """기록에는 요청 파라미터와 응답 본문 원문이 남고, 경로는 넘긴 endpoint 다 (D78).

    Given: 파라미터 q=연말정산, 본문 {"total": 3}
    When: 부르면
    Then: 기록 endpoint 는 data, params · body 원문 그대로, 상태 200
    """
    log = MemoryCallLog()
    caller, _ = _caller([httpx.Response(200, text='{"total": 3}')], log)

    caller.call(Api.ECOS, "GET", URL, endpoint="data", classify=classify_by_status, params={"q": "연말정산"})

    record = log.records[0]
    assert record["endpoint"] == "data"
    assert record["http_status"] == 200
    assert record["raw"]["request"]["params"] == {"q": "연말정산"}
    assert record["raw"]["response"]["body"] == '{"total": 3}'
