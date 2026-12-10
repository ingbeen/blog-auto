import sqlite3
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.collector.ai import (
    KeywordReview,
    NewsKeyword,
    NewsKeywordPick,
    NewsTopicInput,
    RejectedKeyword,
    RejectReason,
    ReviewItem,
    TopicChange,
)
from blog_auto.collector.gov24 import Gov24Service
from blog_auto.collector.http import Api, CollectorError
from blog_auto.collector.naver_search import NewsItem
from blog_auto.collector.pipeline import Collector, CollectSummary, Gov24Summary, Sources
from blog_auto.collector.searchad import KeywordStat
from blog_auto.config import CollectorConfig, EcosCycle, Topic, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.db.reviews import KeywordReviewRecord, record_reviews

WriteConfig = Callable[[dict[str, str]], Path]
TODAY = date(2026, 11, 18)
NOW = datetime(2026, 11, 18, 0, 10, tzinfo=KST)
CRITERIA_HASH = "criteria-now"


def _stat(keyword: str, pc: int | None, mobile: int | None = 0) -> KeywordStat:
    return KeywordStat(
        keyword=keyword, monthly_pc=pc, monthly_mobile=mobile, comp_idx="중간", raw={"relKeyword": keyword}
    )


@dataclass
class FakeSearchAd:
    table: dict[str, list[KeywordStat]]
    error: CollectorError | None = None
    calls: list[list[str]] = field(default_factory=list)

    def keyword_stats(self, hints: Sequence[str]) -> list[KeywordStat]:
        self.calls.append(list(hints))
        if self.error is not None:
            raise self.error
        return [stat for hint in hints for stat in self.table.get(hint, [])]


@dataclass
class FakeSearch:
    titles: dict[str, list[str]] = field(default_factory=dict)
    limit_after: int | None = None
    news_calls: list[str] = field(default_factory=list)

    def news(self, query: str, display: int) -> list[NewsItem]:
        self.news_calls.append(query)
        if self.limit_after is not None and len(self.news_calls) > self.limit_after:
            raise CollectorError(Api.SEARCH, FailureKind.LIMIT, "오늘 호출 상한에 닿았습니다")
        return [NewsItem(title=title, raw={}) for title in self.titles.get(query, [])]


@dataclass
class FakeDatalab:
    series: dict[str, dict[date, float]] = field(default_factory=dict)
    batches: list[list[str]] = field(default_factory=list)

    def daily_ratios(self, keywords: Sequence[str], start: date, end: date) -> dict[str, dict[date, float]]:
        self.batches.append(list(keywords))
        return {keyword: self.series.get(keyword, {}) for keyword in keywords}


@dataclass
class FakePhrases:
    phrases: list[str] = field(default_factory=list)

    def top_phrases(self, titles: Iterable[str], queries: Sequence[str], top_n: int) -> list[str]:
        return self.phrases[:top_n]


@dataclass
class FakeEcos:
    points: list[tuple[str, float, str | None]]
    error: CollectorError | None = None

    def series(
        self, *, stat_code: str, item_code: str, cycle: EcosCycle, start: str, end: str, max_rows: int
    ) -> list[tuple[str, float, str | None]]:
        if self.error is not None:
            raise self.error
        return self.points


@dataclass
class FakeGov24:
    services: list[Gov24Service] = field(default_factory=list)
    error: CollectorError | None = None
    calls: list[int] = field(default_factory=list)

    def popular_services(self, views_min: int) -> list[Gov24Service]:
        self.calls.append(views_min)
        if self.error is not None:
            raise self.error
        return self.services


def _service(name: str, views: int) -> Gov24Service:
    return Gov24Service(service_id=f"id-{name}", name=name, views=views)


@dataclass
class EventList:
    events: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    def event(self, step: str, event: str, **data: Any) -> None:
        self.events.append((step, event, data))


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


@pytest.fixture
def config(write_config: WriteConfig, tmp_path: Path) -> CollectorConfig:
    base = load_settings(write_config({}), tmp_path / ".env").collector
    return base.model_copy(
        update={
            "topics": ("policy",),
            "seeds": {"policy": ("시드",)},
            "news_queries": {"policy": ("뉴스 질의",)},
            "exclude_terms": ("선거",),
            "datalab_top_n": 10,
            "trend_recent_days": 2,
            "trend_base_days": 2,
            "trend_multiple_cap": 5.0,
        }
    )


def _run(
    config: CollectorConfig,
    connection: sqlite3.Connection,
    *,
    searchad: FakeSearchAd,
    search: FakeSearch | None = None,
    datalab: FakeDatalab | None = None,
    phrases: FakePhrases | None = None,
    ecos: FakeEcos | None = None,
    agent: "FakeAgent | None" = None,
    holiday_queries: dict[Topic, list[str]] | None = None,
    gov24: FakeGov24 | None = None,
) -> CollectSummary:
    sources = Sources(
        searchad=searchad,
        search=search or FakeSearch(),
        datalab=datalab or FakeDatalab(),
        ecos=ecos,
        phrases=phrases or FakePhrases(),
        agent=agent,
        gov24=gov24,
    )
    return Collector(
        config, sources, connection, EventList(), today=TODAY, now=lambda: NOW, holiday_queries=holiday_queries
    ).run()


def _stored(connection: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    rows = connection.execute(
        "SELECT k.KEYWORD, k.TOPIC, k.STATUS, k.STATUS_REASON, s.ORIGIN, s.TREND_MULTIPLE, s.SEARCH_INCREASE,"
        " s.RISING FROM keywords k JOIN keyword_snapshots s ON s.KEYWORD_ID = k.ID"
    ).fetchall()
    return {row["KEYWORD"]: row for row in rows}


def test_news_candidates_are_measured_first(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    datalab = FakeDatalab()
    searchad = FakeSearchAd(
        {"시드": [_stat("큰키워드", 1000), _stat("중간키워드", 500)], "뉴스구": [_stat("뉴스구", 100)]}
    )

    _run(
        config.model_copy(update={"datalab_top_n": 1}),
        connection,
        searchad=searchad,
        search=FakeSearch(titles={"뉴스 질의": ["제목"]}),
        datalab=datalab,
        phrases=FakePhrases(["뉴스 구"]),
    )

    assert datalab.batches == [["뉴스구"]]


def test_news_hint_adds_only_its_own_row(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    searchad = FakeSearchAd({"뉴스구": [_stat("뉴스구", 100), _stat("뉴스구연관", 9999)]})

    _run(
        config,
        connection,
        searchad=searchad,
        search=FakeSearch(titles={"뉴스 질의": ["제목"]}),
        phrases=FakePhrases(["뉴스 구"]),
    )

    stored = _stored(connection)
    assert stored["뉴스구"]["ORIGIN"] == "NEWS"
    assert "뉴스구연관" not in stored


def test_lower_case_news_keyword_finds_the_upper_case_row_searchad_returns(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad = FakeSearchAd({"isa": [_stat("ISA", 100)], "ISA": [_stat("ISA", 100)]})

    _run(
        config,
        connection,
        searchad=searchad,
        search=FakeSearch(titles={"뉴스 질의": ["isa 비과세 한도"]}),
        phrases=FakePhrases(["isa"]),
    )

    assert _stored(connection)["ISA"]["ORIGIN"] == "NEWS"


RISING_SERIES = {date(2026, 11, 14): 1.0, date(2026, 11, 15): 1.0, date(2026, 11, 16): 3.0, date(2026, 11, 17): 3.0}


def test_review_asks_news_keywords_first_then_seeds_by_volume(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    agent = FakeAgent(pick=NewsKeywordPick(keywords=[NewsKeyword(topic="policy", keyword="뉴스구")]))

    _run(
        config.model_copy(update={"review_top_n": 2}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)], "뉴스구": [_stat("뉴스구", 100)]}),
        search=FakeSearch(titles={"뉴스 질의": ["뉴스구 제목"]}),
        agent=agent,
    )

    assert agent.reviewed == [["뉴스구", "A"]]
    assert set(_stored(connection)) == {"뉴스구", "A"}


def test_line_keeps_excluded_rows_above_it_and_drops_candidates_below_it(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    _run(
        config.model_copy(update={"review_top_n": 1}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("지방선거X", 2000), _stat("A", 1000), _stat("B", 500)]}),
    )

    stored = _stored(connection)
    excluded = stored["지방선거X"]
    assert set(stored) == {"지방선거X", "A"}
    assert (excluded["STATUS"], excluded["STATUS_REASON"], excluded["RISING"]) == ("EXCLUDED", "제외 키워드: 선거", 0)
    assert stored["A"]["STATUS"] == "NEW"


def test_without_ai_review_datalab_still_measures_only_inside_the_line(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    datalab = FakeDatalab()

    _run(
        config.model_copy(update={"review_top_n": 1}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}),
        datalab=datalab,
    )

    assert datalab.batches == [["A"]]


def test_measured_candidate_stores_its_search_increase(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 30_000)]}),
        datalab=FakeDatalab(series={"A": RISING_SERIES}),
    )

    assert _stored(connection)["A"]["SEARCH_INCREASE"] == pytest.approx(2000.0)


@pytest.mark.parametrize(("with_ai", "expected"), [(True, 1), (False, 0)], ids=["ai_passed", "no_ai_review"])
def test_rising_needs_an_ai_review_pass(
    config: CollectorConfig, connection: sqlite3.Connection, with_ai: bool, expected: int
) -> None:
    summary = _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 30_000)]}),
        datalab=FakeDatalab(series={"A": RISING_SERIES}),
        agent=FakeAgent() if with_ai else None,
    )

    assert _stored(connection)["A"]["RISING"] == expected
    assert summary.topics["policy"].rising == expected


def test_second_collect_on_the_same_day_reuses_that_days_datalab_measurement(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad = FakeSearchAd({"시드": [_stat("A", 30_000)]})
    _run(config, connection, searchad=searchad, datalab=FakeDatalab(series={"A": RISING_SERIES}), agent=FakeAgent())
    second_datalab = FakeDatalab()

    _run(config, connection, searchad=searchad, datalab=second_datalab, agent=FakeAgent())

    stored = _stored(connection)["A"]
    assert second_datalab.batches == []
    assert (stored["SEARCH_INCREASE"], stored["RISING"]) == (pytest.approx(2000.0), 1)


def test_same_day_rerun_measures_only_the_slots_the_earlier_run_left(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad = FakeSearchAd({"시드": [_stat("A", 30_000), _stat("B", 20_000), _stat("C", 10_000)]})
    series = {"A": RISING_SERIES, "B": RISING_SERIES, "C": RISING_SERIES}
    _run(config.model_copy(update={"datalab_top_n": 1}), connection, searchad=searchad, datalab=FakeDatalab(series))
    second_datalab = FakeDatalab(series)

    _run(config.model_copy(update={"datalab_top_n": 2}), connection, searchad=searchad, datalab=second_datalab)

    assert second_datalab.batches == [["B"]]
    assert {name: row["SEARCH_INCREASE"] is None for name, row in _stored(connection).items()} == {
        "A": False,
        "B": False,
        "C": True,
    }


def test_same_day_rerun_measures_again_when_the_window_length_changed(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad = FakeSearchAd({"시드": [_stat("A", 30_000)]})
    _run(config, connection, searchad=searchad, datalab=FakeDatalab(series={"A": RISING_SERIES}))
    second_datalab = FakeDatalab(series={"A": {date(2026, 11, 13): 1.0, **RISING_SERIES}})

    _run(config.model_copy(update={"trend_base_days": 3}), connection, searchad=searchad, datalab=second_datalab)

    assert second_datalab.batches == [["A"]]


def test_search_limit_stops_further_calls_but_keeps_rows(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    search = FakeSearch(limit_after=1)

    summary = _run(
        config.model_copy(update={"news_queries": {"policy": ("질의1", "질의2", "질의3")}}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 3000)]}),
        search=search,
    )

    assert search.news_calls == ["질의1", "질의2"]
    assert summary.exhausted == ["SEARCH"]
    assert "A" in _stored(connection)


def test_holiday_queries_follow_the_topic_queries_and_a_repeated_one_is_searched_once(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    search = FakeSearch()

    _run(
        config,
        connection,
        searchad=FakeSearchAd({}),
        search=search,
        holiday_queries={"policy": ["설 명절 지원", "뉴스 질의"]},
    )

    assert search.news_calls == ["뉴스 질의", "설 명절 지원"]


def test_auth_failure_stops_collect(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    error = CollectorError(Api.SEARCHAD, FailureKind.AUTH, "HTTP 403")

    with pytest.raises(CollectorError) as excinfo:
        _run(config, connection, searchad=FakeSearchAd({}, error=error))

    assert excinfo.value.kind is FailureKind.AUTH


def test_trend_window_ends_at_last_available_day(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    series = {date(2026, 11, 13): 1.0, date(2026, 11, 14): 1.0, date(2026, 11, 15): 3.0, date(2026, 11, 16): 3.0}

    _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 1000)]}),
        datalab=FakeDatalab(series={"A": series}),
    )

    assert _stored(connection)["A"]["TREND_MULTIPLE"] == pytest.approx(3.0)


def test_day_missing_from_datalab_counts_as_zero_searches(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    series = {date(2026, 11, 14): 2.0, date(2026, 11, 16): 3.0, date(2026, 11, 17): 3.0}

    _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 1000)]}),
        datalab=FakeDatalab(series={"A": series}),
    )

    assert _stored(connection)["A"]["TREND_MULTIPLE"] == pytest.approx(3.0)


def test_under_ten_on_both_devices_is_not_a_candidate(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    _run(config, connection, searchad=FakeSearchAd({"시드": [_stat("작은", None, None), _stat("A", 1000)]}))

    assert set(_stored(connection)) == {"A"}


def test_indicators_are_stored_or_skipped_with_warning(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    with_ecos = _run(config, connection, searchad=FakeSearchAd({}), ecos=FakeEcos(points=[("202610", 2.5, "연%")]))
    without_ecos = _run(config, connection, searchad=FakeSearchAd({}))

    assert with_ecos.indicators == {series.id: 1 for series in config.ecos_series}
    assert any("ECOS_API_KEY" in warning for warning in without_ecos.warnings)


def test_indicator_failure_is_a_warning_per_series(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    error = CollectorError(Api.ECOS, FailureKind.OTHER, "StatisticSearch.row 에 기간(TIME)이 없는 행이 있습니다")

    summary = _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 1000)]}),
        ecos=FakeEcos(points=[], error=error),
    )

    assert summary.indicators == {}
    assert summary.warnings.count(str(error)) == len(config.ecos_series)
    assert "A" in _stored(connection)


@dataclass
class FakeAgent:
    pick: NewsKeywordPick | None = None
    reject: dict[str, tuple[RejectReason, str]] = field(default_factory=dict)
    topic_changes: dict[str, Topic] = field(default_factory=dict)
    fail_pick: bool = False
    fail_review: bool = False
    reviewed: list[list[str]] = field(default_factory=list)
    criteria_hash: str = CRITERIA_HASH

    def review_criteria_hash(self) -> str:
        return self.criteria_hash

    def pick_news_keywords(self, inputs: Sequence[NewsTopicInput], *, per_topic: int, today: date) -> NewsKeywordPick:
        if self.fail_pick:
            raise AgentStepError("NEWS_KEYWORDS", FailureKind.LIMIT, "사용 한도에 닿음")
        return self.pick or NewsKeywordPick(keywords=[])

    def review_keywords(self, items: Sequence[ReviewItem], *, today: date) -> tuple[KeywordReview, str]:
        self.reviewed.append([item.keyword for item in items])
        if self.fail_review:
            raise AgentStepError("KEYWORD_REVIEW", FailureKind.OTHER, "응답이 스키마와 맞지 않습니다")
        review = KeywordReview(
            keep=[item.id for item in items if item.keyword not in self.reject],
            reject=[
                RejectedKeyword(id=item.id, reason=self.reject[item.keyword][0], note=self.reject[item.keyword][1])
                for item in items
                if item.keyword in self.reject
            ],
            topic_changes=[
                TopicChange(id=item.id, topic=self.topic_changes[item.keyword])
                for item in items
                if item.keyword in self.topic_changes
            ],
        )
        return review, "session-1"


def test_ai_rejected_candidate_is_stored_as_excluded_and_not_measured(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    datalab = FakeDatalab()
    agent = FakeAgent(reject={"대형종목": ("stock_or_coin", "개별 종목 시세")})

    _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("대형종목", 3000), _stat("A", 1000)]}),
        datalab=datalab,
        agent=agent,
    )

    rejected = _stored(connection)["대형종목"]
    assert datalab.batches == [["A"]]
    assert (rejected["STATUS"], rejected["STATUS_REASON"]) == ("EXCLUDED", "AI 검토: stock_or_coin — 개별 종목 시세")


def test_ai_topic_change_is_saved(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    two_topics = config.model_copy(
        update={
            "topics": ("policy", "finance"),
            "seeds": {"policy": ("시드",)},
            "news_queries": {},
        }
    )

    _run(
        two_topics,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("적금계산기", 1000)]}),
        agent=FakeAgent(topic_changes={"적금계산기": "finance"}),
    )

    assert _stored(connection)["적금계산기"]["TOPIC"] == "FINANCE"


@pytest.mark.parametrize("outside", ["festival", "finance"])
def test_topic_change_outside_the_collect_topics_is_excluded_and_not_measured(
    outside: Topic, config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    datalab = FakeDatalab()

    _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("크리스마스마켓", 3000), _stat("A", 1000)]}),
        datalab=datalab,
        agent=FakeAgent(topic_changes={"크리스마스마켓": outside}),
    )

    moved = _stored(connection)["크리스마스마켓"]
    assert datalab.batches == [["A"]]
    assert (moved["TOPIC"], moved["STATUS"], moved["STATUS_REASON"]) == (
        "POLICY",
        "EXCLUDED",
        f"수집 밖 형식: {outside}",
    )


def test_topic_change_outside_the_collect_topics_counts_as_excluded_in_the_summary(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    summary = _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("크리스마스마켓", 3000), _stat("A", 1000)]}),
        agent=FakeAgent(topic_changes={"크리스마스마켓": "festival"}),
    )

    assert (summary.topics["policy"].candidates, summary.topics["policy"].excluded) == (1, 1)
    assert (summary.review.kept, summary.review.topic_changed) == (2, 0)


def test_cached_verdict_outside_the_collect_topics_is_excluded_without_asking_again(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    record_reviews(
        connection,
        None,
        [KeywordReviewRecord("A", "festival", "KEEP", None, None, "old", "2026-11-17T00:10:00+09:00", CRITERIA_HASH)],
    )
    agent = FakeAgent()

    _run(config, connection, searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}), agent=agent)

    assert agent.reviewed == [["B"]]
    assert _stored(connection)["A"]["STATUS_REASON"] == "수집 밖 형식: festival"


def test_review_failure_falls_back_to_exclude_keywords(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    summary = _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}),
        agent=FakeAgent(fail_review=True),
    )

    assert {name: row["STATUS"] for name, row in _stored(connection).items()} == {"A": "NEW", "B": "NEW"}
    assert summary.review.mode == "MECHANICAL"
    assert any("AI 후보 검토 실패" in warning for warning in summary.warnings)


def test_on_review_failure_cached_verdicts_still_apply_their_topic(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    record_reviews(
        connection,
        None,
        [KeywordReviewRecord("A", "realestate", "KEEP", None, None, "old", "2026-11-17T00:10:00+09:00", CRITERIA_HASH)],
    )

    _run(
        config.model_copy(update={"topics": ("policy", "realestate")}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}),
        agent=FakeAgent(fail_review=True),
    )

    assert _stored(connection)["A"]["TOPIC"] == "REALESTATE"


def test_valid_previous_verdict_is_not_asked_again(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    record_reviews(
        connection,
        None,
        [
            KeywordReviewRecord(
                "A", "policy", "REJECT", "person", "인물", "old", "2026-11-17T00:10:00+09:00", CRITERIA_HASH
            ),
            KeywordReviewRecord("B", "policy", "KEEP", None, None, "older", "2026-10-09T00:10:00+09:00", CRITERIA_HASH),
        ],
    )
    agent = FakeAgent()

    _run(config, connection, searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}), agent=agent)

    assert agent.reviewed == [["B"]]
    assert _stored(connection)["A"]["STATUS"] == "EXCLUDED"


def test_verdict_not_made_under_the_current_criteria_is_asked_again(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    record_reviews(
        connection,
        None,
        [KeywordReviewRecord("A", "policy", "KEEP", None, None, "old", "2026-11-17T00:10:00+09:00", "criteria-before")],
    )
    connection.execute(
        "INSERT INTO keyword_reviews (KEYWORD, TOPIC, VERDICT, SESSION_ID, REVIEWED_AT) VALUES (?, ?, ?, ?, ?)",
        ("B", "policy", "KEEP", "before-v9", "2026-11-17T00:10:00+09:00"),
    )
    agent = FakeAgent(topic_changes={"A": "realestate"})

    _run(
        config.model_copy(update={"topics": ("policy", "realestate")}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}),
        agent=agent,
    )

    assert agent.reviewed == [["A", "B"]]
    assert _stored(connection)["A"]["TOPIC"] == "REALESTATE"


def test_verdicts_saved_by_a_collect_are_reused_under_the_same_criteria(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    agent = FakeAgent()
    searchad = FakeSearchAd({"시드": [_stat("A", 2000)]})

    _run(config, connection, searchad=searchad, agent=agent)
    _run(config, connection, searchad=searchad, agent=agent)

    assert agent.reviewed == [["A"]]


def test_cached_verdict_with_unknown_topic_stops(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    record_reviews(
        connection,
        None,
        [KeywordReviewRecord("A", "health", "KEEP", None, None, "old", "2026-11-17T00:10:00+09:00", CRITERIA_HASH)],
    )

    with pytest.raises(RuntimeError, match="내부 불변조건 위반"):
        _run(config, connection, searchad=FakeSearchAd({"시드": [_stat("A", 2000)]}), agent=FakeAgent())


def test_review_covers_top_n_only(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    agent = FakeAgent()

    _run(
        config.model_copy(update={"review_top_n": 1}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}),
        agent=agent,
    )

    assert agent.reviewed == [["A"]]
    assert set(_stored(connection)) == {"A"}


def test_news_keywords_not_in_titles_are_dropped(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    searchad = FakeSearchAd({})
    pick = NewsKeywordPick(
        keywords=[NewsKeyword(topic="policy", keyword="월세 지원"), NewsKeyword(topic="policy", keyword="근로장려금")]
    )

    _run(
        config,
        connection,
        searchad=searchad,
        search=FakeSearch(titles={"뉴스 질의": ["청년 월세 지원 확대"]}),
        phrases=FakePhrases(["청년 월세"]),
        agent=FakeAgent(pick=pick),
    )

    assert searchad.calls[-1] == ["월세지원"]


def test_news_pick_failure_falls_back_to_kiwi(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    searchad = FakeSearchAd({})

    summary = _run(
        config,
        connection,
        searchad=searchad,
        search=FakeSearch(titles={"뉴스 질의": ["제목"]}),
        phrases=FakePhrases(["뉴스 구"]),
        agent=FakeAgent(fail_pick=True),
    )

    assert searchad.calls[-1] == ["뉴스구"]
    assert any("AI 뉴스 키워드 고르기 실패" in warning for warning in summary.warnings)


def test_same_day_rerun_replaces_the_days_result(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    for keyword, day in (("옛키워드", "2026-11-18"), ("어제키워드", "2026-11-17")):
        keyword_id = save_keyword(connection, keyword=keyword, topic="POLICY", exclusion_reason=None, now="x")
        upsert_snapshot(
            connection,
            Snapshot(keyword_id, day, "NEWS", 10, 10, None, None, 1.0, False, raw={}),
        )

    summary = _run(config, connection, searchad=FakeSearchAd({"시드": [_stat("A", 1000)]}))

    rows = connection.execute(
        "SELECT k.KEYWORD, s.COLLECTED_ON FROM keyword_snapshots s JOIN keywords k ON k.ID = s.KEYWORD_ID"
        " ORDER BY s.COLLECTED_ON"
    ).fetchall()
    assert [(row["KEYWORD"], row["COLLECTED_ON"]) for row in rows] == [
        ("어제키워드", "2026-11-17"),
        ("A", "2026-11-18"),
    ]
    assert summary.pruned == 1


def test_run_that_wrote_nothing_keeps_earlier_rows(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    keyword_id = save_keyword(connection, keyword="옛키워드", topic="POLICY", exclusion_reason=None, now="x")
    upsert_snapshot(connection, Snapshot(keyword_id, "2026-11-18", "NEWS", 10, 10, None, None, 1.0, False, raw={}))

    summary = _run(config, connection, searchad=FakeSearchAd({}))

    assert connection.execute("SELECT COUNT(*) FROM keyword_snapshots").fetchone()[0] == 1
    assert summary.pruned == 0


def _gov24_world() -> tuple[FakeSearchAd, FakeSearch, FakePhrases, FakeGov24]:
    searchad = FakeSearchAd(
        {
            "시드": [_stat("A", 1000)],
            "뉴스구": [_stat("뉴스구", 100)],
            "국민내일배움카드": [_stat("국민내일배움카드", 500), _stat("내일배움카드", 9000)],
        }
    )
    gov24 = FakeGov24([_service("국민내일배움카드", 5228896), _service("뉴스 구", 10)])
    return searchad, FakeSearch(titles={"뉴스 질의": ["제목"]}), FakePhrases(["뉴스 구"]), gov24


def test_gov24_off_leaves_calls_candidates_and_warnings_as_without_a_gov24_source(
    config: CollectorConfig, tmp_path: Path
) -> None:
    results: list[tuple[list[list[str]], dict[str, tuple[str, str]], list[str], Gov24Summary | None]] = []
    gov24_calls: list[int] = []
    for name, with_source in (("without", False), ("off", True)):
        searchad, search, phrases, gov24 = _gov24_world()
        opened = connect(tmp_path / f"{name}.db")
        summary = _run(
            config, opened, searchad=searchad, search=search, phrases=phrases, gov24=gov24 if with_source else None
        )
        stored = {key: (row["ORIGIN"], row["STATUS"]) for key, row in _stored(opened).items()}
        opened.close()
        results.append((searchad.calls, stored, summary.warnings, summary.gov24))
        gov24_calls.extend(gov24.calls)

    assert results[0] == results[1]
    assert (results[1][3], gov24_calls) == (None, [])


def test_gov24_name_joins_as_a_policy_candidate_with_only_its_own_row(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad, search, phrases, gov24 = _gov24_world()

    summary = _run(
        config.model_copy(update={"gov24": True}),
        connection,
        searchad=searchad,
        search=search,
        phrases=phrases,
        gov24=gov24,
    )

    stored = _stored(connection)
    assert (stored["국민내일배움카드"]["ORIGIN"], stored["국민내일배움카드"]["TOPIC"]) == ("GOV24", "POLICY")
    assert "내일배움카드" not in stored
    assert summary.gov24 == Gov24Summary(services=2, names=2, asked=1, added=1)


def test_gov24_name_already_found_by_seeds_or_news_keeps_their_topic_and_origin_and_is_not_asked(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad, search, phrases, gov24 = _gov24_world()
    searchad.table["부동산시드"] = [_stat("버팀목전세자금대출", 700)]
    gov24.services.append(_service("버팀목전세자금대출", 644223))
    two_topics = config.model_copy(
        update={
            "gov24": True,
            "topics": ("policy", "realestate"),
            "seeds": {"policy": ("시드",), "realestate": ("부동산시드",)},
        }
    )

    _run(two_topics, connection, searchad=searchad, search=search, phrases=phrases, gov24=gov24)

    stored = _stored(connection)
    assert (stored["버팀목전세자금대출"]["TOPIC"], stored["버팀목전세자금대출"]["ORIGIN"]) == ("REALESTATE", "SEED")
    assert stored["뉴스구"]["ORIGIN"] == "NEWS"
    assert searchad.calls[-1] == ["국민내일배움카드"]


def test_gov24_candidate_takes_its_line_place_by_volume_like_a_seed_not_ahead_like_news(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad = FakeSearchAd(
        {"시드": [_stat("큰시드", 1000)], "뉴스구": [_stat("뉴스구", 100)], "정부서비스": [_stat("정부서비스", 500)]}
    )

    _run(
        config.model_copy(update={"gov24": True, "review_top_n": 2}),
        connection,
        searchad=searchad,
        search=FakeSearch(titles={"뉴스 질의": ["제목"]}),
        phrases=FakePhrases(["뉴스 구"]),
        gov24=FakeGov24([_service("정부서비스", 50000)]),
    )

    assert set(_stored(connection)) == {"뉴스구", "큰시드"}


def test_gov24_on_without_a_key_warns_and_collects_the_rest(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    summary = _run(
        config.model_copy(update={"gov24": True}), connection, searchad=FakeSearchAd({"시드": [_stat("A", 1000)]})
    )

    assert any("DATA_GO_KR_SERVICE_KEY" in warning for warning in summary.warnings)
    assert "A" in _stored(connection)


def test_gov24_auth_failure_stops_collect_before_any_search_or_ai_call(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad, search, phrases, _ = _gov24_world()
    gov24 = FakeGov24(error=CollectorError(Api.DATA_GO_KR, FailureKind.AUTH, "HTTP 401"))

    with pytest.raises(CollectorError) as excinfo:
        _run(
            config.model_copy(update={"gov24": True}),
            connection,
            searchad=searchad,
            search=search,
            phrases=phrases,
            gov24=gov24,
            agent=FakeAgent(),
        )

    assert excinfo.value.kind is FailureKind.AUTH
    assert (searchad.calls, search.news_calls) == ([], [])


def test_gov24_failure_other_than_auth_is_a_warning_and_the_rest_is_collected(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad, search, phrases, _ = _gov24_world()
    error = CollectorError(Api.DATA_GO_KR, FailureKind.OTHER, "정부24 가 조회수 조건을 지키지 않았습니다")

    summary = _run(
        config.model_copy(update={"gov24": True}),
        connection,
        searchad=searchad,
        search=search,
        phrases=phrases,
        gov24=FakeGov24(error=error),
    )

    assert str(error) in summary.warnings
    assert set(_stored(connection)) == {"A", "뉴스구"}


def test_gov24_new_candidate_count_leaves_out_rows_without_searches(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad = FakeSearchAd(
        {"국민내일배움카드": [_stat("국민내일배움카드", 500)], "긴서비스이름": [_stat("긴서비스이름", 0)]}
    )
    gov24 = FakeGov24([_service("국민내일배움카드", 5228896), _service("긴 서비스 이름", 40000)])

    summary = _run(config.model_copy(update={"gov24": True}), connection, searchad=searchad, gov24=gov24)

    assert summary.gov24 == Gov24Summary(services=2, names=2, asked=2, added=1)


def test_gov24_checked_count_leaves_out_names_searchad_did_not_answer(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    searchad = FakeSearchAd({}, error=CollectorError(Api.SEARCHAD, FailureKind.LIMIT, "오늘 호출 상한에 닿았습니다"))
    gov24 = FakeGov24([_service("국민내일배움카드", 5228896)])

    summary = _run(config.model_copy(update={"gov24": True}), connection, searchad=searchad, gov24=gov24)

    assert summary.gov24 == Gov24Summary(services=1, names=1, asked=0, added=0)
