import json
from typing import Any

from blog_auto.season.events import SeasonSourceError

NORMAL_RESULT_CODES = frozenset({"00", "0000"})


def response_items(text: str) -> list[dict[str, Any]]:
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
