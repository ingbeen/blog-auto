import json
from collections.abc import Sequence
from datetime import date

from blog_auto.agent.failures import FailureKind
from blog_auto.collector.apihub import BASE_URL, ApiHubAuth
from blog_auto.collector.http import Api, ApiCaller, CollectorError, classify_by_status

TREND_PATH = "/search-trend/v1/search"
MAX_GROUPS_PER_REQUEST = 5
OTHER_RETRY_WAIT_SECONDS = 1.0


class DatalabClient:
    def __init__(self, caller: ApiCaller, auth: ApiHubAuth) -> None:
        self._caller = caller
        self._auth = auth

    def daily_ratios(self, keywords: Sequence[str], start: date, end: date) -> dict[str, dict[date, float]]:
        if not 1 <= len(keywords) <= MAX_GROUPS_PER_REQUEST:
            raise ValueError(f"키워드는 1 ~ {MAX_GROUPS_PER_REQUEST}개여야 합니다 (받은 {len(keywords)}개)")
        if len(set(keywords)) != len(keywords):
            raise ValueError(f"키워드가 겹칩니다: {list(keywords)}")
        if start > end:
            raise ValueError(f"시작일({start})이 종료일({end})보다 늦습니다")
        body = {
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "timeUnit": "date",
            "keywordGroups": [{"groupName": keyword, "keywords": [keyword]} for keyword in keywords],
        }
        response = self._caller.call(
            Api.DATALAB,
            "POST",
            BASE_URL + TREND_PATH,
            endpoint=TREND_PATH,
            classify=classify_by_status,
            json_body=body,
            headers=self._auth.headers,
            retry_waits={FailureKind.OTHER: OTHER_RETRY_WAIT_SECONDS},
        )
        return _parse_results(response.text, keywords)


def _parse_results(text: str, keywords: Sequence[str]) -> dict[str, dict[date, float]]:
    try:
        data = json.loads(text)
        results = data["results"]
        parsed = {
            str(result["title"]): {
                date.fromisoformat(point["period"]): float(point["ratio"]) for point in result.get("data", [])
            }
            for result in results
        }
    except (ValueError, KeyError, TypeError) as exc:
        raise CollectorError(Api.DATALAB, FailureKind.OTHER, f"응답 모양이 예상과 다릅니다 — {exc!r}") from exc
    unexpected = set(parsed) - set(keywords)
    if unexpected:
        raise CollectorError(Api.DATALAB, FailureKind.OTHER, f"요청하지 않은 그룹이 왔습니다: {sorted(unexpected)}")
    return parsed
