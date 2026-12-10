import gzip
import json
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from blog_auto.clock import KST
from blog_auto.collector.ai import KeywordReview, NewsKeywordPick, NewsTopicInput, ReviewItem
from blog_auto.collector.command import holiday_queries, run_collect
from blog_auto.config import ConfigError, Settings, Topic, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.season import StoredEvent, upsert_events
from blog_auto.season.events import SeasonEvent, SeasonKind

WriteConfig = Callable[[dict[str, str]], Path]
FIXTURES = Path(__file__).parent / "fixtures" / "collector"
NOW = datetime(2026, 11, 18, 0, 10, tzinfo=KST)
TODAY = NOW.date()
HORIZON_DAYS = 42
HOLIDAY_TABLE: dict[Topic, dict[str, list[str]]] = {
    "policy": {"설날": ["설 명절 지원", "설 연휴 무료"], "추석": ["추석 명절 지원"]}
}
ENV = {
    "NAVER_CLIENT_ID": "hub-client-id-0001",
    "NAVER_CLIENT_SECRET": "hub-client-secret-0001",
    "NAVER_AD_CUSTOMER_ID": "customer-0001",
    "NAVER_AD_API_KEY": "ad-access-license-0001",
    "NAVER_AD_SECRET_KEY": "ad-secret-key-0001",
    "ECOS_API_KEY": "ecos-key-abcdef123456",
}


class KeepAllAgent:
    def pick_news_keywords(self, inputs: Sequence[NewsTopicInput], *, per_topic: int, today: date) -> NewsKeywordPick:
        return NewsKeywordPick(keywords=[])

    def review_keywords(self, items: Sequence[ReviewItem], *, today: date) -> tuple[KeywordReview, str]:
        return KeywordReview(keep=[item.id for item in items], reject=[], topic_changes=[]), "session-test"

    def review_criteria_hash(self) -> str:
        return "criteria-test"


class NoPhrases:
    def top_phrases(self, titles: Iterable[str], queries: Sequence[str], top_n: int) -> list[str]:
        return []


def _respond(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    if host == "api.searchad.naver.com":
        return httpx.Response(200, text=(FIXTURES / "searchad-keywordstool.json").read_text(encoding="utf-8"))
    if path == "/search/v1/news":
        return httpx.Response(200, text=(FIXTURES / "search-news.json").read_text(encoding="utf-8"))
    if path == "/search-trend/v1/search":
        recorded = json.loads((FIXTURES / "datalab-search.json").read_text(encoding="utf-8"))
        groups = json.loads(request.content)["keywordGroups"]
        sample = recorded["results"][0]
        recorded["results"] = [
            {**sample, "title": group["groupName"], "keywords": group["keywords"]} for group in groups
        ]
        return httpx.Response(200, json=recorded)
    if host == "ecos.bok.or.kr":
        return httpx.Response(200, text=(FIXTURES / "ecos-statisticsearch.json").read_text(encoding="utf-8"))
    if host == "api.odcloud.kr":
        return httpx.Response(200, text=(FIXTURES / "gov24-servicelist.json").read_text(encoding="utf-8"))
    raise AssertionError(f"예상하지 못한 요청: {request.url}")


def _settings(
    write_config: WriteConfig, tmp_path: Path, env: dict[str, str], replacements: dict[str, str] | None = None
) -> Settings:
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
            **(replacements or {}),
        }
    )
    env_file = tmp_path / ".env"
    env_file.write_text("".join(f"{key}={value}\n" for key, value in env.items()), encoding="utf-8")
    return load_settings(config_file, env_file)


def test_every_call_is_recorded_with_raw_file_and_no_secret(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, ENV)

    outcome = run_collect(
        settings,
        trigger_type="MANUAL",
        transport=httpx.MockTransport(_respond),
        now=lambda: NOW,
        sleep=lambda _: None,
        phrase_source=NoPhrases,
        agent_factory=lambda *_: None,
    )

    raw_files = sorted((outcome.run_dir / "raw" / "api").glob("*.json.gz"))
    texts = [gzip.decompress(path.read_bytes()).decode("utf-8") for path in raw_files]
    texts.append((outcome.run_dir / "run.jsonl").read_text(encoding="utf-8"))
    connection = connect(settings.paths.db_file)
    run = connection.execute("SELECT COMMAND, FINISHED_AT, EXIT_CODE, SUMMARY_JSON FROM runs").fetchone()
    call_rows = connection.execute("SELECT COUNT(*) FROM api_calls").fetchone()[0]
    connection.close()
    texts.append(run["SUMMARY_JSON"])

    assert outcome.exit_code == 0
    assert (run["COMMAND"], run["FINISHED_AT"] is not None, run["EXIT_CODE"]) == ("COLLECT", True, 0)
    assert call_rows == len(raw_files) == sum(outcome.calls.values()) > 0
    assert set(outcome.calls) == {"SEARCHAD", "SEARCH", "DATALAB", "ECOS"}
    assert not [secret for secret in ENV.values() for text in texts if secret in text]


def test_collect_with_gov24_on_asks_the_service_list_first_and_keeps_its_key_out_of_the_records(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    env = {**ENV, "DATA_GO_KR_SERVICE_KEY": "data-go-kr-key-0001"}
    settings = _settings(write_config, tmp_path, env, {"gov24 = false": "gov24 = true"})
    hosts: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return _respond(request)

    outcome = run_collect(
        settings,
        trigger_type="MANUAL",
        transport=httpx.MockTransport(respond),
        now=lambda: NOW,
        sleep=lambda _: None,
        phrase_source=NoPhrases,
        agent_factory=lambda *_: None,
    )

    raw_files = sorted((outcome.run_dir / "raw" / "api").glob("*.json.gz"))
    texts = [gzip.decompress(path.read_bytes()).decode("utf-8") for path in raw_files]
    texts.append((outcome.run_dir / "run.jsonl").read_text(encoding="utf-8"))
    assert (outcome.exit_code, hosts[0], outcome.calls["DATA_GO_KR"]) == (0, "api.odcloud.kr", 1)
    assert outcome.summary is not None and outcome.summary.gov24 is not None
    assert (outcome.summary.gov24.services, outcome.summary.warnings) == (3, [])
    assert not [secret for secret in env.values() for text in texts if secret in text]


def test_missing_naver_keys_stop_before_any_call(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, {"ECOS_API_KEY": ENV["ECOS_API_KEY"]})

    with pytest.raises(ConfigError, match="NAVER_CLIENT_ID.*NAVER_AD_SECRET_KEY"):
        run_collect(settings, trigger_type="MANUAL", transport=httpx.MockTransport(_respond), now=lambda: NOW)

    assert not settings.paths.db_file.exists()


def test_ai_review_verdicts_are_linked_to_the_run(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, ENV)

    outcome = run_collect(
        settings,
        trigger_type="MANUAL",
        transport=httpx.MockTransport(_respond),
        now=lambda: NOW,
        sleep=lambda _: None,
        phrase_source=NoPhrases,
        agent_factory=lambda *_: KeepAllAgent(),
    )

    connection = connect(settings.paths.db_file)
    run_id = connection.execute("SELECT ID FROM runs WHERE RUN_KEY = ?", (outcome.run_key,)).fetchone()[0]
    review_runs = {row[0] for row in connection.execute("SELECT RUN_ID FROM keyword_reviews")}
    connection.close()

    assert outcome.summary is not None
    assert outcome.summary.review.mode == "AI"
    assert review_runs == {run_id}


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _put(connection: sqlite3.Connection, name: str, start: date, kind: SeasonKind = "holiday") -> None:
    event = SeasonEvent(kind, name, start, start, "", "test")
    upsert_events(connection, [StoredEvent("MANUAL", f"{start}-{name}", event)], now=NOW.isoformat())


@pytest.mark.parametrize(("offset", "joins"), [(0, True), (HORIZON_DAYS - 1, True), (HORIZON_DAYS, False), (-1, False)])
def test_holiday_queries_join_only_while_the_holiday_starts_within_the_horizon(
    connection: sqlite3.Connection, offset: int, joins: bool
) -> None:
    _put(connection, "설날 연휴", TODAY + timedelta(days=offset))

    found = holiday_queries(connection, HOLIDAY_TABLE, today=TODAY, horizon_days=HORIZON_DAYS)

    assert found == ({"policy": ["설 명절 지원", "설 연휴 무료"]} if joins else {})


def test_an_event_named_after_a_holiday_but_not_a_holiday_adds_no_queries(connection: sqlite3.Connection) -> None:
    _put(connection, "설날 민속 한마당", TODAY + timedelta(days=5), kind="festival")

    found = holiday_queries(connection, HOLIDAY_TABLE, today=TODAY, horizon_days=HORIZON_DAYS)

    assert found == {}


def test_several_lines_of_one_holiday_add_its_queries_once(connection: sqlite3.Connection) -> None:
    for day in range(3):
        _put(connection, "설날", TODAY + timedelta(days=10 + day))
    _put(connection, "설날 연휴", TODAY + timedelta(days=9))

    found = holiday_queries(connection, HOLIDAY_TABLE, today=TODAY, horizon_days=HORIZON_DAYS)

    assert found == {"policy": ["설 명절 지원", "설 연휴 무료"]}


def test_a_holiday_missing_from_the_table_adds_no_queries(connection: sqlite3.Connection) -> None:
    _put(connection, "1월1일 연휴", TODAY + timedelta(days=5))

    found = holiday_queries(connection, HOLIDAY_TABLE, today=TODAY, horizon_days=HORIZON_DAYS)

    assert found == {}


def test_collect_searches_the_holiday_queries_with_their_topic(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, ENV)
    seeded = connect(settings.paths.db_file)
    _put(seeded, "설날 연휴", TODAY + timedelta(days=20))
    seeded.close()
    queries: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/search/v1/news":
            queries.append(request.url.params["query"])
        return _respond(request)

    run_collect(
        settings,
        trigger_type="MANUAL",
        transport=httpx.MockTransport(respond),
        now=lambda: NOW,
        sleep=lambda _: None,
        phrase_source=NoPhrases,
        agent_factory=lambda *_: None,
    )

    assert queries[:4] == ["지원금 신청", "지급 대상", "설 명절 지원", "설 연휴 무료"]
