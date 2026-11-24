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
MAX_HINTS_PER_REQUEST = 5


def signature(timestamp_ms: str, method: str, uri: str, secret_key: str) -> str:
    message = f"{timestamp_ms}.{method}.{uri}"
    digest = hmac.new(secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def hint_form(keyword: str) -> str:
    return "".join(keyword.split())


def parse_count(value: object) -> int | None:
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
        if self._last_call is None:
            return
        remaining = self._interval - (self._monotonic() - self._last_call)
        if remaining > 0:
            self._sleep(remaining)

    def _headers(self) -> Mapping[str, str]:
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
