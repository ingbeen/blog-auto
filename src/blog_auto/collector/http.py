import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

import httpx

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import iso
from blog_auto.masking import mask_secrets

RESULT_OK = "OK"
ERROR_BODY_PREVIEW_CHARS = 300


class Api(StrEnum):
    SEARCH = "SEARCH"
    DATALAB = "DATALAB"
    SEARCHAD = "SEARCHAD"
    ECOS = "ECOS"
    DATA_GO_KR = "DATA_GO_KR"
    SCREEN = "SCREEN"


class CollectorError(Exception):
    def __init__(self, api: Api, kind: FailureKind, message: str) -> None:
        super().__init__(f"[{api}] {message}")
        self.api = api
        self.kind = kind


@dataclass(frozen=True)
class CallLimit:
    per_day: int
    per_month: int | None


class CallLog(Protocol):
    def count(self, api: Api, since: datetime) -> int: ...

    def record(
        self,
        api: Api,
        *,
        endpoint: str,
        called_at: datetime,
        elapsed_ms: int,
        http_status: int | None,
        result: str,
        raw: Mapping[str, Any],
    ) -> None: ...


@dataclass(frozen=True)
class ApiResponse:
    status: int | None
    text: str
    error: str | None
    failure: FailureKind | None


Classify = Callable[[ApiResponse], FailureKind | None]


class ApiCaller:
    def __init__(
        self,
        client: httpx.Client,
        call_log: CallLog,
        limits: Mapping[Api, CallLimit],
        *,
        now: Callable[[], datetime],
        known_secrets: tuple[str, ...],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._log = call_log
        self._limits = limits
        self._now = now
        self._secrets = known_secrets
        self._sleep = sleep

    def call(
        self,
        api: Api,
        method: str,
        url: str,
        *,
        endpoint: str,
        classify: Classify,
        params: Mapping[str, str] | None = None,
        json_body: Mapping[str, Any] | None = None,
        headers: Callable[[], Mapping[str, str]] | None = None,
        retry_waits: Mapping[FailureKind, float] | None = None,
    ) -> ApiResponse:
        response = self._send(api, method, url, endpoint, classify, params, json_body, headers)
        waits = retry_waits or {}
        if response.failure is not None and response.failure in waits:
            self._sleep(waits[response.failure])
            response = self._send(api, method, url, endpoint, classify, params, json_body, headers)
        if response.failure is not None:
            raise CollectorError(api, response.failure, self._describe(response))
        return response

    def ensure_available(self, api: Api) -> None:
        limit = self._limits.get(api)
        if limit is None:
            raise RuntimeError(f"내부 불변조건 위반: {api} 의 호출 상한이 없음")
        moment = self._now()
        day_start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
        used_today = self._log.count(api, day_start)
        if used_today >= limit.per_day:
            raise CollectorError(
                api,
                FailureKind.LIMIT,
                f"오늘 호출 상한에 닿았습니다 ({used_today}/{limit.per_day}회, [collector.limits])",
            )
        if limit.per_month is not None:
            used_month = self._log.count(api, day_start.replace(day=1))
            if used_month >= limit.per_month:
                raise CollectorError(
                    api,
                    FailureKind.LIMIT,
                    f"이번 달 호출 상한에 닿았습니다 ({used_month}/{limit.per_month}회, [collector.limits])",
                )

    def _send(
        self,
        api: Api,
        method: str,
        url: str,
        endpoint: str,
        classify: Classify,
        params: Mapping[str, str] | None,
        json_body: Mapping[str, Any] | None,
        headers: Callable[[], Mapping[str, str]] | None,
    ) -> ApiResponse:
        self.ensure_available(api)
        called_at = self._now()
        started = time.perf_counter()
        try:
            reply = self._client.request(
                method, url, params=params, json=json_body, headers=None if headers is None else dict(headers())
            )
            status, text, error = reply.status_code, reply.text, None
        except httpx.HTTPError as exc:
            status, text, error = None, "", mask_secrets(f"{type(exc).__name__}: {exc}", self._secrets)
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        unclassified = ApiResponse(status=status, text=text, error=error, failure=None)
        failure = classify(unclassified)
        result = RESULT_OK if failure is None else failure.value.upper()
        self._log.record(
            api,
            endpoint=endpoint,
            called_at=called_at,
            elapsed_ms=elapsed_ms,
            http_status=status,
            result=result,
            raw={
                "api": api.value,
                "endpoint": endpoint,
                "called_at": iso(called_at),
                "elapsed_ms": elapsed_ms,
                "request": {"method": method, "params": dict(params or {}), "json": json_body},
                "response": {"status": status, "error": error, "body": text},
            },
        )
        return ApiResponse(status=status, text=text, error=error, failure=failure)

    def _describe(self, response: ApiResponse) -> str:
        if response.status is None:
            return f"응답을 받지 못했습니다 — {response.error}"
        body = response.text[:ERROR_BODY_PREVIEW_CHARS]
        return mask_secrets(f"HTTP {response.status} — {body}", self._secrets)


def classify_by_status(response: ApiResponse) -> FailureKind | None:
    if response.status is None:
        return FailureKind.OTHER
    if response.status == 200:
        return None
    if response.status in (401, 403):
        return FailureKind.AUTH
    if response.status == 429:
        return FailureKind.LIMIT
    return FailureKind.OTHER
