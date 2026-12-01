import json
from collections.abc import Mapping
from datetime import date
from typing import Any

from pydantic import SecretStr

from blog_auto.agent.failures import FailureKind
from blog_auto.collector.http import Api, ApiCaller, ApiResponse, CollectorError, classify_by_status
from blog_auto.season.events import SeasonSourceError

NORMAL_RESULT_CODES = frozenset({"00", "0000"})
LIMIT_RESULT_CODES = frozenset({"22"})
AUTH_RESULT_CODES = frozenset({"20", "29", "30", "31"})
SPECIAL_DAY_URL = "https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService"
SPECIAL_DAY_OPERATIONS = ("getRestDeInfo", "getHoliDeInfo", "getAnniversaryInfo", "get24DivisionsInfo")
FESTIVAL_URL = "https://apis.data.go.kr/B551011/KorService2/searchFestival2"
FESTIVAL_ENDPOINT = "KorService2/searchFestival2"
MOBILE_APP = "blog-auto"
ROWS_PER_PAGE = 100
PAGES_MAX = 20
OTHER_RETRY_WAIT_SECONDS = 1.0


def response_items(text: str) -> list[dict[str, Any]]:
    body = _normal_body(text)
    items = body.get("items")
    if items in ("", None):
        return []
    if not isinstance(items, dict):
        raise SeasonSourceError(f"공공데이터포털 응답 모양이 예상과 다릅니다 — items 가 {type(items).__name__}")
    item = items.get("item")
    if isinstance(item, dict):
        return [item]
    if isinstance(item, list):
        return [entry for entry in item if isinstance(entry, dict)]
    raise SeasonSourceError(f"공공데이터포털 응답 모양이 예상과 다릅니다 — items.item 이 {type(item).__name__}")


def total_count(text: str) -> int:
    value = _normal_body(text).get("totalCount")
    try:
        return int(str(value))
    except ValueError as exc:
        raise SeasonSourceError(f"공공데이터포털 응답 모양이 예상과 다릅니다 — totalCount 가 {value!r}") from exc


def classify_datago(response: ApiResponse) -> FailureKind | None:
    code = _result_code(response.text)
    if code in LIMIT_RESULT_CODES:
        return FailureKind.LIMIT
    if code in AUTH_RESULT_CODES:
        return FailureKind.AUTH
    if code is not None and code not in NORMAL_RESULT_CODES:
        return FailureKind.OTHER
    return classify_by_status(response)


class DataGoClient:
    def __init__(self, caller: ApiCaller, service_key: SecretStr) -> None:
        self._caller = caller
        self._key = service_key

    def special_days(self, operation: str, month: date) -> list[str]:
        if operation not in SPECIAL_DAY_OPERATIONS:
            raise ValueError(f"특일 정보의 모르는 기능: {operation}")
        params = {"solYear": str(month.year), "solMonth": f"{month.month:02d}", "_type": "json"}
        return self._pages(f"{SPECIAL_DAY_URL}/{operation}", f"SpcdeInfoService/{operation}", params)

    def festivals(self, start: date, end: date) -> list[str]:
        if end < start:
            raise ValueError(f"행사 조회의 끝({end})이 처음({start})보다 앞입니다")
        params = {
            "MobileOS": "ETC",
            "MobileApp": MOBILE_APP,
            "_type": "json",
            "eventStartDate": f"{start:%Y%m%d}",
            "eventEndDate": f"{end:%Y%m%d}",
            "arrange": "A",
        }
        return self._pages(FESTIVAL_URL, FESTIVAL_ENDPOINT, params)

    def _pages(self, url: str, endpoint: str, params: Mapping[str, str]) -> list[str]:
        texts: list[str] = []
        for page in range(1, PAGES_MAX + 1):
            response = self._caller.call(
                Api.DATA_GO_KR,
                "GET",
                url,
                endpoint=endpoint,
                classify=classify_datago,
                params={
                    "serviceKey": self._key.get_secret_value(),
                    **params,
                    "numOfRows": str(ROWS_PER_PAGE),
                    "pageNo": str(page),
                },
                retry_waits={FailureKind.OTHER: OTHER_RETRY_WAIT_SECONDS},
            )
            texts.append(response.text)
            if page * ROWS_PER_PAGE >= total_count(response.text):
                return texts
        raise CollectorError(
            Api.DATA_GO_KR,
            FailureKind.OTHER,
            f"{endpoint} 의 결과가 {PAGES_MAX}쪽({PAGES_MAX * ROWS_PER_PAGE}건)을 넘습니다 — 조회 기간을 확인하세요",
        )


def _normal_body(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise SeasonSourceError(f"공공데이터포털 응답 모양이 예상과 다릅니다 — JSON 이 아닙니다 ({exc})") from exc
    response = data.get("response") if isinstance(data, dict) else None
    header = response.get("header") if isinstance(response, dict) else None
    if not isinstance(response, dict) or not isinstance(header, dict):
        raise SeasonSourceError("공공데이터포털 응답 모양이 예상과 다릅니다 — response · header 가 객체가 아닙니다")
    code = str(header.get("resultCode", ""))
    if code not in NORMAL_RESULT_CODES:
        raise SeasonSourceError(f"공공데이터포털이 오류를 돌려줬습니다 — {code} {header.get('resultMsg', '')}")
    body = response.get("body")
    if not isinstance(body, dict):
        raise SeasonSourceError("공공데이터포털 응답 모양이 예상과 다릅니다 — body 가 객체가 아닙니다")
    return body


def _result_code(text: str) -> str | None:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    gateway = data.get("OpenAPI_ServiceResponse")
    if isinstance(gateway, dict):
        header = gateway.get("cmmMsgHeader")
        code = header.get("returnReasonCode") if isinstance(header, dict) else None
        return None if code is None else str(code)
    response = data.get("response")
    header = response.get("header") if isinstance(response, dict) else None
    code = header.get("resultCode") if isinstance(header, dict) else None
    return None if code is None else str(code)
