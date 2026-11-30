import html
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from blog_auto.agent.failures import FailureKind
from blog_auto.collector.apihub import BASE_URL, ApiHubAuth
from blog_auto.collector.http import Api, ApiCaller, CollectorError, classify_by_status

NEWS_PATH = "/search/v1/news"
BLOG_PATH = "/search/v1/blog"
OTHER_RETRY_WAIT_SECONDS = 1.0

_TAG = re.compile(r"<[^>]+>")


def clean_title(text: str) -> str:
    return html.unescape(_TAG.sub("", text)).strip()


@dataclass(frozen=True)
class NewsItem:
    title: str
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class BlogItem:
    title: str
    blogger_link: str


class NaverSearchClient:
    def __init__(self, caller: ApiCaller, auth: ApiHubAuth) -> None:
        self._caller = caller
        self._auth = auth

    def news(self, query: str, display: int) -> list[NewsItem]:
        data = self._get(NEWS_PATH, {"query": query, "display": str(display), "sort": "date", "format": "json"})
        items = data.get("items")
        if not isinstance(items, list):
            raise CollectorError(Api.SEARCH, FailureKind.OTHER, f"뉴스 검색 응답에 items 목록이 없습니다 ({query})")
        return [
            NewsItem(title=clean_title(item["title"]), raw=item)
            for item in items
            if isinstance(item, dict) and isinstance(item.get("title"), str)
        ]

    def blog(self, query: str, display: int) -> list[BlogItem]:
        data = self._get(BLOG_PATH, {"query": query, "display": str(display), "sort": "sim", "format": "json"})
        items = data.get("items")
        if not isinstance(items, list):
            raise CollectorError(Api.SEARCH, FailureKind.OTHER, f"블로그 검색 응답에 items 목록이 없습니다 ({query})")
        return [
            BlogItem(title=clean_title(item["title"]), blogger_link=str(item.get("bloggerlink") or ""))
            for item in items
            if isinstance(item, dict) and isinstance(item.get("title"), str)
        ]

    def _get(self, path: str, params: Mapping[str, str]) -> dict[str, Any]:
        response = self._caller.call(
            Api.SEARCH,
            "GET",
            BASE_URL + path,
            endpoint=path,
            classify=classify_by_status,
            params=params,
            headers=self._auth.headers,
            retry_waits={FailureKind.OTHER: OTHER_RETRY_WAIT_SECONDS},
        )
        try:
            data = json.loads(response.text)
        except ValueError as exc:
            raise CollectorError(Api.SEARCH, FailureKind.OTHER, f"응답이 JSON 이 아닙니다 — {exc}") from exc
        if not isinstance(data, dict):
            raise CollectorError(Api.SEARCH, FailureKind.OTHER, "응답이 JSON 객체가 아닙니다")
        return data
