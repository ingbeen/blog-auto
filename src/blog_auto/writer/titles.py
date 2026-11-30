import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

import httpx

from blog_auto.collector.apihub import ApiHubAuth
from blog_auto.collector.calllog import DbCallLog
from blog_auto.collector.command import call_limits
from blog_auto.collector.http import ApiCaller, CollectorError
from blog_auto.collector.naver_search import BlogItem, NaverSearchClient
from blog_auto.config import Settings
from blog_auto.runlog import RunLog

MISSING_KEYS = "NAVER API HUB 키가 없어 블로그 검색을 하지 못했습니다 — 제목은 최근 내 글과만 견줬습니다"


@dataclass(frozen=True)
class TopTitles:
    titles: tuple[str, ...]
    problem: str | None


TitleSearch = Callable[[str], TopTitles]


def blog_title_search(
    settings: Settings,
    client: httpx.Client,
    *,
    connection: sqlite3.Connection,
    run_id: int,
    run_log: RunLog,
    now: Callable[[], datetime],
) -> TitleSearch:
    client_id, client_secret = settings.naver_client_id, settings.naver_client_secret
    if client_id is None or client_secret is None:
        return lambda keyword: TopTitles((), MISSING_KEYS)
    caller = ApiCaller(
        client,
        DbCallLog(connection, run_id, run_log),
        call_limits(settings.collector.limits),
        now=now,
        known_secrets=settings.secret_values(),
    )
    search = NaverSearchClient(caller, ApiHubAuth(client_id, client_secret))

    def fetch(keyword: str) -> TopTitles:
        try:
            items = search.blog(keyword, settings.gates.title_compare_count)
        except CollectorError as exc:
            return TopTitles((), f"블로그 검색 실패({exc.kind}) — {exc} — 제목은 최근 내 글과만 견줬습니다")
        return TopTitles(tuple(item.title for item in items if not is_own_post(item, settings.blog.blog_id)), None)

    return fetch


def is_own_post(item: BlogItem, blog_id: str) -> bool:
    return bool(blog_id) and urlsplit(item.blogger_link).path.strip("/") == blog_id
