import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import SecretStr

from blog_auto.agent.failures import FailureKind
from blog_auto.collector.http import Api, ApiCaller, CollectorError, classify_by_status
from blog_auto.text import compact

SERVICE_LIST_URL = "https://api.odcloud.kr/api/gov24/v3/serviceList"
SERVICE_LIST_ENDPOINT = "gov24/v3/serviceList"
VIEWS_CONDITION = "cond[조회수::GTE]"
ROWS_PER_PAGE = 1000
PAGES_MAX = 5
NAME_CHARS_MIN = 3
OTHER_RETRY_WAIT_SECONDS = 1.0
_ALIAS = re.compile(r"[(（]([^()（）]*)[)）]")


@dataclass(frozen=True)
class Gov24Service:
    service_id: str
    name: str
    views: int


def normalized_names(service_name: str) -> list[str]:
    names: list[str] = []
    for part in (_ALIAS.sub(" ", service_name), *_ALIAS.findall(service_name)):
        name = compact(part)
        if len(name) >= NAME_CHARS_MIN and name not in names:
            names.append(name)
    return names


def parse_service_page(text: str) -> tuple[list[Gov24Service], int]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise _shape_error(f"JSON 이 아닙니다 ({exc})") from exc
    rows = data.get("data") if isinstance(data, dict) else None
    matched = data.get("matchCount") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not isinstance(matched, int) or isinstance(matched, bool):
        raise _shape_error("data 목록이나 matchCount 가 없습니다")
    return [_service(row) for row in rows], matched


class Gov24Client:
    def __init__(self, caller: ApiCaller, service_key: SecretStr) -> None:
        self._caller = caller
        self._key = service_key

    def popular_services(self, views_min: int) -> list[Gov24Service]:
        if views_min < 1:
            raise ValueError(f"조회수 하한은 1 이상이어야 합니다 (받은 {views_min})")
        services: list[Gov24Service] = []
        for page in range(1, PAGES_MAX + 1):
            response = self._caller.call(
                Api.DATA_GO_KR,
                "GET",
                SERVICE_LIST_URL,
                endpoint=SERVICE_LIST_ENDPOINT,
                classify=classify_by_status,
                params={
                    "serviceKey": self._key.get_secret_value(),
                    "page": str(page),
                    "perPage": str(ROWS_PER_PAGE),
                    "returnType": "JSON",
                    VIEWS_CONDITION: str(views_min),
                },
                retry_waits={FailureKind.OTHER: OTHER_RETRY_WAIT_SECONDS},
            )
            rows, matched = parse_service_page(response.text)
            below = [row for row in rows if row.views < views_min]
            if below:
                raise CollectorError(
                    Api.DATA_GO_KR,
                    FailureKind.OTHER,
                    f"정부24 가 조회수 조건을 지키지 않았습니다 — 하한 {views_min:,} 아래 {len(below)}건"
                    f"(예: {below[0].name} {below[0].views:,}). 조건 변수가 바뀌었을 수 있어 이번 수집에서 정부24"
                    " 서비스를 쓰지 않습니다 → .claude/rules/gov24.md 의 요청 모양을 다시 확인하세요",
                )
            if matched > PAGES_MAX * ROWS_PER_PAGE:
                raise CollectorError(
                    Api.DATA_GO_KR,
                    FailureKind.OTHER,
                    f"정부24 서비스가 {matched:,}건으로 {PAGES_MAX}쪽({PAGES_MAX * ROWS_PER_PAGE:,}건)을 넘습니다"
                    " → [collector] gov24_views_min 을 올리세요",
                )
            services.extend(rows)
            if page * ROWS_PER_PAGE >= matched:
                if len(services) != matched:
                    raise CollectorError(
                        Api.DATA_GO_KR,
                        FailureKind.OTHER,
                        f"정부24 가 {matched:,}건이라면서 {len(services):,}건만 줬습니다 — 쪽 크기(perPage"
                        f" {ROWS_PER_PAGE})가 바뀌었을 수 있어 이번 수집에서 정부24 서비스를 쓰지 않습니다"
                        " → .claude/rules/gov24.md 의 응답 사실을 다시 확인하세요",
                    )
                return services
        raise RuntimeError(f"내부 불변조건 위반: 정부24 쪽이 {PAGES_MAX}쪽 안에서 끝나지 않음 (받은 {len(services)}건)")


def _service(row: Any) -> Gov24Service:
    service_id = row.get("서비스ID") if isinstance(row, dict) else None
    name = row.get("서비스명") if isinstance(row, dict) else None
    views = row.get("조회수") if isinstance(row, dict) else None
    if not isinstance(service_id, str) or not isinstance(name, str):
        raise _shape_error(f"서비스 행에 서비스ID · 서비스명이 없습니다 ({service_id!r})")
    if not isinstance(views, int) or isinstance(views, bool):
        raise _shape_error(f"서비스 행의 조회수가 정수가 아닙니다 ({service_id} {views!r})")
    return Gov24Service(service_id=service_id, name=name, views=views)


def _shape_error(detail: str) -> CollectorError:
    return CollectorError(Api.DATA_GO_KR, FailureKind.OTHER, f"정부24 응답 모양이 예상과 다릅니다 — {detail}")
