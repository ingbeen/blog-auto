import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.collector.ai import KeywordReview, NewsKeyword, NewsKeywordPick, RejectedKeyword, ReviewItem
from blog_auto.collector.command import call_limits
from blog_auto.collector.http import Api, ApiCaller, CallLimit
from blog_auto.config import ROBOTS_ABSENT, ScrapeConfig, ScrapeScreenConfig, Settings, Topic, load_settings
from blog_auto.db.connection import connect, transaction
from blog_auto.db.reviews import KeywordReviewRecord, record_reviews
from blog_auto.scrape.command import SCRAPE_FILE_NAME, run_scrape
from blog_auto.scrape.screens import fetch_screens, headline_lines

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 12, 9, 22, 30, tzinfo=KST)
TODAY = NOW.date()
ROBOTS_TEXT = "User-agent: *\nDisallow: /\nAllow: /topics/\n"
ROBOTS_SHA = hashlib.sha256(ROBOTS_TEXT.encode("utf-8")).hexdigest()
CRITERIA = "criteria-test"
ENV = {
    "NAVER_CLIENT_ID": "hub-client-id-0001",
    "NAVER_CLIENT_SECRET": "hub-client-secret-0001",
    "NAVER_AD_CUSTOMER_ID": "customer-0001",
    "NAVER_AD_API_KEY": "ad-access-license-0001",
    "NAVER_AD_SECRET_KEY": "ad-secret-key-0001",
}
HOME_HTML = """<html><head><script>var a = "<a>스크립트 안 글자는 제목이 아니다</a>";</script>
<style>a { content: "스타일 안의 글자도 제목이 아니다"; }</style></head><body>
<a href="/1">근로장려금 지급일 오늘부터 입금</a>
<a href="/2">  에너지바우처   신청 마감 앞두고  </a>
<a href="/3">짧은 글</a>
<a href="/4">근로장려금 지급일 오늘부터 입금</a>
<p>링크 밖의 글자 — 고르지 않는다</p>
</body></html>"""
TOPIC_HTML = '<a href="/t">청년도약계좌 가입 조건 바뀐다</a><a href="/u">에너지바우처 잔액 확인 방법 안내</a>'
VOLUMES = {"근로장려금지급일": 30000, "에너지바우처": 50000, "청년도약계좌": 20000}


class FakeScrapeAgent:
    def __init__(
        self,
        picks: Sequence[tuple[Topic, str]],
        rejected: Iterable[str] = (),
        pick_error: AgentStepError | None = None,
    ) -> None:
        self._picks = picks
        self._rejected = set(rejected)
        self._pick_error = pick_error
        self.picked_lines: list[str] | None = None
        self.asked: list[str] = []

    def pick_scrape_keywords(
        self, lines: Sequence[str], frequent_phrases: Sequence[str], *, per_topic: int, today: date
    ) -> NewsKeywordPick:
        if self._pick_error is not None:
            raise self._pick_error
        self.picked_lines = list(lines)
        return NewsKeywordPick(keywords=[NewsKeyword(topic=topic, keyword=keyword) for topic, keyword in self._picks])

    def review_keywords(self, items: Sequence[ReviewItem], *, today: date) -> tuple[KeywordReview, str]:
        self.asked += [item.keyword for item in items]
        keep = [item.id for item in items if item.keyword not in self._rejected]
        reject = [
            RejectedKeyword(id=item.id, reason="off_topic", note="주제 밖")
            for item in items
            if item.keyword in self._rejected
        ]
        return KeywordReview(keep=keep, reject=reject, topic_changes=[]), "session-test"

    def review_criteria_hash(self) -> str:
        return CRITERIA


class NoPhrases:
    def top_phrases(self, titles: Iterable[str], queries: Sequence[str], top_n: int) -> list[str]:
        return []


class FakeWeb:
    def __init__(
        self,
        robots: dict[str, httpx.Response] | None = None,
        pages: dict[str, httpx.Response] | None = None,
        searchad_status: int = 200,
    ) -> None:
        self.searchad_status = searchad_status
        self.robots = robots or {
            "news.daum.test": httpx.Response(404, text="<html>없음</html>"),
            "news.google.test": httpx.Response(200, text=ROBOTS_TEXT),
        }
        self.pages = pages or {
            "https://news.daum.test/": httpx.Response(200, text=HOME_HTML),
            "https://news.google.test/topics/top": httpx.Response(200, text=TOPIC_HTML),
        }
        self.requested: list[str] = []
        self.datalab_batches: list[list[str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requested.append(url)
        if request.url.path == "/robots.txt" and request.url.host in self.robots:
            return self.robots[request.url.host]
        if url in self.pages:
            return self.pages[url]
        if request.url.host == "api.searchad.naver.com":
            if self.searchad_status != 200:
                return httpx.Response(self.searchad_status, text="unauthorized")
            hints = request.url.params["hintKeywords"].split(",")
            rows = [
                {"relKeyword": hint, "monthlyPcQcCnt": 0, "monthlyMobileQcCnt": VOLUMES[hint], "compIdx": "중간"}
                for hint in hints
                if hint in VOLUMES
            ]
            rows.append({"relKeyword": "연관만있는키워드", "monthlyPcQcCnt": 9, "monthlyMobileQcCnt": 99999})
            return httpx.Response(200, json={"keywordList": rows})
        if request.url.path == "/search-trend/v1/search":
            body = json.loads(request.content)
            names = [group["groupName"] for group in body["keywordGroups"]]
            self.datalab_batches.append(names)
            start, end = date.fromisoformat(body["startDate"]), date.fromisoformat(body["endDate"])
            days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
            results = [
                {
                    "title": name,
                    "keywords": [name],
                    "data": [
                        {
                            "period": day.isoformat(),
                            "ratio": 30.0 if name == "근로장려금지급일" and day > end - timedelta(days=7) else 10.0,
                        }
                        for day in days
                    ],
                }
                for name in names
            ]
            return httpx.Response(200, json={"results": results})
        raise AssertionError(f"예상하지 못한 요청: {url}")


def _screens(daum_robots: str = ROBOTS_ABSENT, google_robots: str = ROBOTS_SHA) -> tuple[ScrapeScreenConfig, ...]:
    return (
        ScrapeScreenConfig(id="daum_home", url="https://news.daum.test/", robots=daum_robots),
        ScrapeScreenConfig(id="google_top", url="https://news.google.test/topics/top", robots=google_robots),
    )


def _settings(write_config: WriteConfig, tmp_path: Path, screens: tuple[ScrapeScreenConfig, ...] = ()) -> Settings:
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
        }
    )
    env_file = tmp_path / ".env"
    env_file.write_text("".join(f"{key}={value}\n" for key, value in ENV.items()), encoding="utf-8")
    loaded = load_settings(config_file, env_file)
    scrape = ScrapeConfig(
        schedule_time=loaded.scrape.schedule_time,
        last_day=loaded.scrape.last_day,
        collect=loaded.scrape.collect,
        line_chars_min=loaded.scrape.line_chars_min,
        screens=screens or _screens(),
    )
    return loaded.model_copy(update={"scrape": scrape})


def _run(settings: Settings, web: FakeWeb, agent: FakeScrapeAgent) -> tuple[dict[str, Any], Path]:
    outcome = run_scrape(
        settings,
        trigger_type="SCHEDULE",
        transport=httpx.MockTransport(web),
        now=lambda: NOW,
        sleep=lambda _: None,
        phrase_source=NoPhrases,
        agent_factory=lambda *_: agent,
    )
    return json.loads((outcome.run_dir / SCRAPE_FILE_NAME).read_text(encoding="utf-8")), outcome.run_dir


def _keywords(scraped: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(row["keyword"]): row for row in scraped["keywords"]}


def _count(connection: sqlite3.Connection, table: str) -> int:
    return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


class NoCallLog:
    def count(self, api: Api, since: datetime) -> int:
        return 0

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
    ) -> None:
        return None


def _caller(web: FakeWeb) -> tuple[ApiCaller, httpx.Client]:
    client = httpx.Client(transport=httpx.MockTransport(web))
    limits = {api: CallLimit(per_day=100, per_month=None) for api in Api}
    return ApiCaller(client, NoCallLog(), limits, now=lambda: NOW, known_secrets=()), client


def test_headlines_are_link_texts_outside_scripts_with_spaces_collapsed_and_repeats_once() -> None:
    lines = headline_lines(HOME_HTML, 12)

    assert lines == ["근로장려금 지급일 오늘부터 입금", "에너지바우처 신청 마감 앞두고"]


def test_a_link_exactly_at_the_minimum_length_is_a_headline() -> None:
    assert headline_lines('<a href="/">가나다라마</a><a href="/">가나다라</a>', 5) == ["가나다라마"]


def test_headline_minimum_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="min_chars"):
        headline_lines("<a>가</a>", 0)


def test_screens_are_fetched_when_robots_matches_the_recorded_shape_or_is_absent_as_recorded() -> None:
    web = FakeWeb()
    caller, client = _caller(web)

    with client:
        results = fetch_screens(caller, _screens(), line_chars_min=12)

    assert [(result.id, result.skipped, len(result.lines)) for result in results] == [
        ("daum_home", None, 2),
        ("google_top", None, 2),
    ]


@pytest.mark.parametrize(
    ("google_robots", "response"),
    [
        ("0" * 64, httpx.Response(200, text=ROBOTS_TEXT)),
        (ROBOTS_ABSENT, httpx.Response(200, text=ROBOTS_TEXT)),
        (ROBOTS_SHA, httpx.Response(404, text="없음")),
        (ROBOTS_SHA, httpx.Response(503, text="잠시 뒤")),
    ],
    ids=["changed", "appeared", "disappeared", "unreachable"],
)
def test_a_host_whose_robots_differs_from_the_recorded_shape_is_not_fetched(
    google_robots: str, response: httpx.Response
) -> None:
    web = FakeWeb(robots={"news.daum.test": httpx.Response(404), "news.google.test": response})
    caller, client = _caller(web)

    with client:
        results = fetch_screens(caller, _screens(google_robots=google_robots), line_chars_min=12)

    google = results[1]
    assert google.skipped is not None and "news.google.test" in google.skipped
    assert google.lines == ()
    assert "https://news.google.test/topics/top" not in web.requested
    assert results[0].skipped is None


def test_a_redirected_screen_is_skipped_without_following_it() -> None:
    moved = httpx.Response(302, headers={"Location": "https://elsewhere.test/"})
    web = FakeWeb(pages={"https://news.daum.test/": moved, "https://news.google.test/topics/top": moved})
    caller, client = _caller(web)

    with client:
        results = fetch_screens(caller, _screens(), line_chars_min=12)

    assert all(result.skipped is not None and "302" in result.skipped for result in results)
    assert not [url for url in web.requested if "elsewhere.test" in url]


def test_robots_is_read_once_per_host() -> None:
    web = FakeWeb(
        pages={"https://news.google.test/a": httpx.Response(200), "https://news.google.test/b": httpx.Response(200)}
    )
    caller, client = _caller(web)
    screens = (
        ScrapeScreenConfig(id="a", url="https://news.google.test/a", robots=ROBOTS_SHA),
        ScrapeScreenConfig(id="b", url="https://news.google.test/b", robots=ROBOTS_SHA),
    )

    with client:
        fetch_screens(caller, screens, line_chars_min=12)

    assert web.requested.count("https://news.google.test/robots.txt") == 1


def test_scraping_never_writes_the_tables_selection_and_collection_read(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path)
    agent = FakeScrapeAgent([("policy", "근로장려금 지급일"), ("policy", "에너지바우처")])

    _run(settings, FakeWeb(), agent)

    connection = connect(settings.paths.db_file)
    counts = {table: _count(connection, table) for table in ("keywords", "keyword_snapshots", "keyword_reviews")}
    connection.close()
    assert agent.asked != []
    assert counts == {"keywords": 0, "keyword_snapshots": 0, "keyword_reviews": 0}


def test_the_run_record_api_calls_and_scrape_file_are_left(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path)

    scraped, run_dir = _run(settings, FakeWeb(), FakeScrapeAgent([("policy", "근로장려금 지급일")]))

    connection = connect(settings.paths.db_file)
    run = connection.execute("SELECT COMMAND, TRIGGER_TYPE, EXIT_CODE FROM runs").fetchone()
    screen_calls = connection.execute("SELECT COUNT(*) FROM api_calls WHERE API = 'SCREEN'").fetchone()[0]
    connection.close()
    assert (run["COMMAND"], run["TRIGGER_TYPE"], run["EXIT_CODE"]) == ("SCRAPE", "SCHEDULE", 0)
    assert screen_calls == 4
    assert scraped["error"] is None and scraped["scraped_on"] == TODAY.isoformat()
    assert (run_dir / "raw" / "api").is_dir()


def test_a_pick_not_found_in_the_lines_is_dropped(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path)

    scraped, _ = _run(settings, FakeWeb(), FakeScrapeAgent([("policy", "근로장려금"), ("policy", "기초연금 인상")]))

    assert set(_keywords(scraped)) == {"근로장려금"}
    assert scraped["pick_problems"] == ["제목에 없는 키워드 버림: 기초연금 인상 (policy)"]


def test_a_keyword_picked_under_two_topics_is_kept_once_under_the_earlier_collect_topic(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path)
    agent = FakeScrapeAgent([("economy", "에너지 바우처"), ("policy", "에너지바우처")])

    scraped, _ = _run(settings, FakeWeb(), agent)

    keywords = _keywords(scraped)
    assert list(keywords) == ["에너지바우처"]
    assert keywords["에너지바우처"]["topic"] == "policy"
    assert keywords["에너지바우처"]["screens"] == ["daum_home", "google_top"]


def test_only_the_keyword_own_searchad_row_is_used(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path)

    scraped, _ = _run(settings, FakeWeb(), FakeScrapeAgent([("policy", "근로장려금 지급일")]))

    keywords = _keywords(scraped)
    assert list(keywords) == ["근로장려금지급일"]
    assert (keywords["근로장려금지급일"]["searchad_hit"], keywords["근로장려금지급일"]["volume"]) == (True, 30000)


def test_a_cached_review_is_read_without_asking_and_new_verdicts_are_not_written(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path)
    seeded = connect(settings.paths.db_file)
    cached = KeywordReviewRecord("에너지바우처", "policy", "KEEP", None, None, "s0", NOW.isoformat(), CRITERIA)
    with transaction(seeded):
        record_reviews(seeded, None, [cached])
    seeded.close()
    agent = FakeScrapeAgent([("policy", "근로장려금 지급일"), ("policy", "에너지바우처")])

    scraped, _ = _run(settings, FakeWeb(), agent)

    connection = connect(settings.paths.db_file)
    reviews = _count(connection, "keyword_reviews")
    connection.close()
    keywords = _keywords(scraped)
    assert agent.asked == ["근로장려금지급일"]
    assert keywords["에너지바우처"]["review"] == {
        "keep": True,
        "topic": "policy",
        "reason": None,
        "note": None,
        "cached": True,
    }
    assert reviews == 1


def test_datalab_batches_go_from_the_largest_monthly_volume(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path)
    web = FakeWeb()
    agent = FakeScrapeAgent([("finance", "청년도약계좌"), ("policy", "근로장려금 지급일"), ("policy", "에너지바우처")])

    _run(settings, web, agent)

    assert web.datalab_batches == [["에너지바우처", "근로장려금지급일", "청년도약계좌"]]


def test_rising_uses_the_collection_thresholds_and_needs_a_keep_verdict(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path)
    agent = FakeScrapeAgent([("policy", "근로장려금 지급일"), ("policy", "에너지바우처")])

    scraped, _ = _run(settings, FakeWeb(), agent)

    keywords = _keywords(scraped)
    rising = keywords["근로장려금지급일"]
    assert rising["rising"] is True
    assert rising["trend_multiple"] == pytest.approx(3.0)
    assert rising["search_increase"] >= settings.collector.rising_increase_min
    assert keywords["에너지바우처"]["rising"] is False


def test_a_rejected_keyword_is_never_rising_nor_measured(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path)
    web = FakeWeb()
    agent = FakeScrapeAgent([("policy", "근로장려금 지급일")], rejected={"근로장려금지급일"})

    scraped, _ = _run(settings, web, agent)

    keyword = _keywords(scraped)["근로장려금지급일"]
    assert (keyword["rising"], keyword["trend_multiple"]) == (False, None)
    assert web.datalab_batches == []


def test_a_failed_pick_ends_the_scrape_with_an_error_but_keeps_the_screens(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path)
    agent = FakeScrapeAgent([], pick_error=AgentStepError("SCRAPE_KEYWORDS", FailureKind.LIMIT, "한도"))

    scraped, _ = _run(settings, FakeWeb(), agent)

    connection = connect(settings.paths.db_file)
    exit_code = connection.execute("SELECT EXIT_CODE FROM runs").fetchone()[0]
    connection.close()
    assert exit_code == 1
    assert str(scraped["error"]).startswith("AI 키워드 고르기 실패")
    assert scraped["keywords"] == []
    assert len(scraped["screens"]) == 2


def test_no_lines_end_the_scrape_before_asking_the_ai(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, _screens(google_robots="0" * 64))
    web = FakeWeb(pages={"https://news.daum.test/": httpx.Response(200, text="<p>링크 없음</p>")})
    agent = FakeScrapeAgent([("policy", "근로장려금")])

    scraped, _ = _run(settings, web, agent)

    assert agent.picked_lines is None
    assert str(scraped["error"]).startswith("받은 제목 줄이 없습니다")


def test_every_api_has_a_call_limit(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path)

    limits = call_limits(settings.collector.limits)

    assert set(limits) == set(Api)


def test_an_auth_failure_keeps_the_screens_and_warnings_found_before_it(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path, _screens(google_robots="0" * 64))

    scraped, _ = _run(settings, FakeWeb(searchad_status=401), FakeScrapeAgent([("policy", "근로장려금 지급일")]))

    summary = scraped["summary"]
    assert str(scraped["error"]).startswith("인증에 실패해 스크래핑을 멈췄습니다")
    assert summary["screens"]["daum_home"] == 2
    assert "news.google.test" in summary["screens"]["google_top"]
    assert any("robots.txt 가 확인해 둔 모양과 달라" in warning for warning in summary["warnings"])
