"""네이버 검색광고 API 키워드 도구(`/keywordstool`) — 연관 키워드와 월간 검색수 (DESIGN §7.1).

응답 · 요청이 공식 문서와 다른 점(`[실측] 2026-11-18`):
- 힌트에 공백이 있으면 HTTP 400 (code 11001) → 공백을 뺀 형태로 보낸다
- 월간 검색수는 대부분 정수이고 10 미만만 문자열 `'< 10'` (문서는 모두 문자열 · `"<10"`)
- 경쟁 정도 `compIdx` 는 한글(높음 · 중간 · 낮음)이다 (문서는 low · mid · high)
"""

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import SecretStr

from blog_auto.agent.failures import FailureKind
from blog_auto.collector.http import Api, ApiCaller, CollectorError, classify_by_status

BASE_URL = "https://api.searchad.naver.com"
KEYWORDS_TOOL_URI = "/keywordstool"
# 공식 스펙 hintKeywords: 「up to 5 keywords could be listed」
MAX_HINTS_PER_REQUEST = 5


def signature(timestamp_ms: str, method: str, uri: str, secret_key: str) -> str:
    """공식 가이드: sha256-hmac(API_SECRET, 「밀리초 타임스탬프.HTTP 메서드.URI」) 의 Base64."""
    message = f"{timestamp_ms}.{method}.{uri}"
    digest = hmac.new(secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def hint_form(keyword: str) -> str:
    return "".join(keyword.split())


def parse_count(value: object) -> int | None:
    """정수(또는 숫자 문자열)는 그대로, `'< 10'` 처럼 정확한 수가 아닌 값은 None (D77)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        compact = value.replace(",", "").strip()
        if compact.isdigit():
            return int(compact)
    return None


@dataclass(frozen=True)
class KeywordStat:
    keyword: str
    monthly_pc: int | None
    monthly_mobile: int | None
    comp_idx: str | None
    raw: Mapping[str, Any]

    @property
    def volume(self) -> int:
        # 점수 · 순위에서만 '< 10' 을 0 으로 본다 (D77)
        return (self.monthly_pc or 0) + (self.monthly_mobile or 0)


class SearchAdClient:
    def __init__(
        self,
        caller: ApiCaller,
        *,
        customer_id: SecretStr,
        api_key: SecretStr,
        secret_key: SecretStr,
        interval_seconds: float,
        retry_wait_seconds: float,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        clock_ms: Callable[[], int] = lambda: round(time.time() * 1000),
    ) -> None:
        self._caller = caller
        self._customer_id = customer_id
        self._api_key = api_key
        self._secret_key = secret_key
        self._interval = interval_seconds
        self._retry_wait = retry_wait_seconds
        self._sleep = sleep
        self._monotonic = monotonic
        self._clock_ms = clock_ms
        self._last_call: float | None = None

    def keyword_stats(self, hints: Sequence[str]) -> list[KeywordStat]:
        """힌트(최대 5개)와 연관 키워드의 월간 검색수. 힌트 자신의 행도 들어 있다."""
        forms = [hint_form(hint) for hint in hints]
        if not 1 <= len(forms) <= MAX_HINTS_PER_REQUEST:
            raise ValueError(f"힌트는 1 ~ {MAX_HINTS_PER_REQUEST}개여야 합니다 (받은 {len(forms)}개)")
        if any(not form for form in forms):
            raise ValueError(f"빈 힌트가 있습니다: {list(hints)}")
        self._wait_interval()
        try:
            response = self._caller.call(
                Api.SEARCHAD,
                "GET",
                BASE_URL + KEYWORDS_TOOL_URI,
                endpoint=KEYWORDS_TOOL_URI,
                classify=classify_by_status,
                params={"hintKeywords": ",".join(forms), "showDetail": "1"},
                headers=self._headers,
                retry_waits={FailureKind.LIMIT: self._retry_wait},
            )
        finally:
            self._last_call = self._monotonic()
        return _parse_keyword_list(response.text)

    def _wait_interval(self) -> None:
        # 키워드 도구는 다른 기능보다 느리게 제한됨 (검색광고 API 공지 2020-12-18)
        if self._last_call is None:
            return
        remaining = self._interval - (self._monotonic() - self._last_call)
        if remaining > 0:
            self._sleep(remaining)

    def _headers(self) -> Mapping[str, str]:
        # 재시도마다 새 타임스탬프 · 서명
        timestamp = str(self._clock_ms())
        return {
            "X-Timestamp": timestamp,
            "X-API-KEY": self._api_key.get_secret_value(),
            "X-Customer": self._customer_id.get_secret_value(),
            "X-Signature": signature(timestamp, "GET", KEYWORDS_TOOL_URI, self._secret_key.get_secret_value()),
        }


def _parse_keyword_list(text: str) -> list[KeywordStat]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise CollectorError(Api.SEARCHAD, FailureKind.OTHER, f"응답이 JSON 이 아닙니다 — {exc}") from exc
    rows = data.get("keywordList") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise CollectorError(Api.SEARCHAD, FailureKind.OTHER, "응답에 keywordList 목록이 없습니다")
    stats: list[KeywordStat] = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("relKeyword"), str):
            continue
        comp_idx = row.get("compIdx")
        stats.append(
            KeywordStat(
                keyword=row["relKeyword"],
                monthly_pc=parse_count(row.get("monthlyPcQcCnt")),
                monthly_mobile=parse_count(row.get("monthlyMobileQcCnt")),
                comp_idx=comp_idx if isinstance(comp_idx, str) else None,
                raw=row,
            )
        )
    return stats
