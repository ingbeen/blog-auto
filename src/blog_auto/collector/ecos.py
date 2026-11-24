"""한국은행 ECOS `StatisticSearch` — 차트용 지표 시계열 (DESIGN §7.4, D04).

인증키가 URL 경로에 들어간다 → 기록에는 키를 뺀 경로만 남기고 오류 문구는 가린다.
오류도 HTTP 200 에 `{"RESULT": {"CODE": "INFO-100", ...}}` 꼴로 온다 (`[실측] 2026-11-18`).
"""

import json
from datetime import date

from pydantic import SecretStr

from blog_auto.agent.failures import FailureKind
from blog_auto.collector.http import Api, ApiCaller, ApiResponse, CollectorError, classify_by_status
from blog_auto.config import EcosCycle

BASE_URL = "https://ecos.bok.or.kr/api"
SERVICE = "StatisticSearch"
OTHER_RETRY_WAIT_SECONDS = 1.0
# 개발 명세서의 메시지 코드
CODE_INVALID_KEY = "INFO-100"
CODE_NO_DATA = "INFO-200"
CODE_TOO_MANY_CALLS = "ERROR-602"


def period_range(cycle: EcosCycle, lookback: int, today: date) -> tuple[str, str]:
    """오늘이 든 기간까지 `lookback` 개 기간의 (시작, 끝) — ECOS 주기 표기 (2026 · 2026Q4 · 202611 · 20261118)."""
    if lookback < 1:
        raise ValueError(f"lookback 은 1 이상이어야 합니다 (받은 {lookback})")
    if cycle == "D":
        start = date.fromordinal(today.toordinal() - (lookback - 1))
        return f"{start:%Y%m%d}", f"{today:%Y%m%d}"
    if cycle == "M":
        index = today.year * 12 + (today.month - 1) - (lookback - 1)
        return f"{index // 12:04d}{index % 12 + 1:02d}", f"{today:%Y%m}"
    if cycle == "Q":
        quarter = (today.month - 1) // 3
        index = today.year * 4 + quarter - (lookback - 1)
        return f"{index // 4:04d}Q{index % 4 + 1}", f"{today.year:04d}Q{quarter + 1}"
    return f"{today.year - (lookback - 1):04d}", f"{today.year:04d}"


def classify_ecos(response: ApiResponse) -> FailureKind | None:
    by_status = classify_by_status(response)
    if by_status is not None:
        return by_status
    code = _result_code(response.text)
    if code is None or code == CODE_NO_DATA:
        return None
    if code == CODE_INVALID_KEY:
        return FailureKind.AUTH
    if code == CODE_TOO_MANY_CALLS:
        return FailureKind.LIMIT
    return FailureKind.OTHER


class EcosClient:
    def __init__(self, caller: ApiCaller, api_key: SecretStr) -> None:
        self._caller = caller
        self._api_key = api_key

    def series(
        self, *, stat_code: str, item_code: str, cycle: EcosCycle, start: str, end: str, max_rows: int
    ) -> list[tuple[str, float, str | None]]:
        """(기간, 값, 단위) 목록. 해당 데이터가 없으면 빈 목록. 값이 숫자가 아닌 행은 건너뛰고, 기간이 없는 행이
        하나라도 있으면 CollectorError."""
        tail = f"json/kr/1/{max_rows}/{stat_code}/{cycle}/{start}/{end}/{item_code}"
        response = self._caller.call(
            Api.ECOS,
            "GET",
            f"{BASE_URL}/{SERVICE}/{self._api_key.get_secret_value()}/{tail}",
            endpoint=f"{SERVICE}/{tail}",
            classify=classify_ecos,
            retry_waits={FailureKind.OTHER: OTHER_RETRY_WAIT_SECONDS},
        )
        if _result_code(response.text) == CODE_NO_DATA:
            return []
        data = _load(response.text)
        service = data.get(SERVICE) if isinstance(data, dict) else None
        rows = service.get("row") if isinstance(service, dict) else None
        if not isinstance(rows, list):
            raise CollectorError(Api.ECOS, FailureKind.OTHER, f"응답에 {SERVICE}.row 목록이 없습니다")
        points: list[tuple[str, float, str | None]] = []
        for row in rows:
            period = row.get("TIME") if isinstance(row, dict) else None
            if not isinstance(period, str):
                raise CollectorError(Api.ECOS, FailureKind.OTHER, f"{SERVICE}.row 에 기간(TIME)이 없는 행이 있습니다")
            try:
                value = float(row["DATA_VALUE"])
            except (KeyError, TypeError, ValueError):
                # 값이 비거나 '-' 인 행 — 지어내지 않고 뺌
                continue
            unit = row.get("UNIT_NAME")
            points.append((period, value, unit if isinstance(unit, str) else None))
        return points


def _load(text: str) -> object:
    try:
        return json.loads(text)
    except ValueError as exc:
        raise CollectorError(Api.ECOS, FailureKind.OTHER, f"응답이 JSON 이 아닙니다 — {exc}") from exc


def _result_code(text: str) -> str | None:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    result = data.get("RESULT") if isinstance(data, dict) else None
    code = result.get("CODE") if isinstance(result, dict) else None
    return code if isinstance(code, str) else None
