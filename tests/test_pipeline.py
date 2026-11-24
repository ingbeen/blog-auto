"""수집 흐름 — 뉴스 키워드 먼저 증가율, 월간 검색수 × 증가율 순 문서 수 조회, 제외 · 상한 기록 (D79)."""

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
from blog_auto.collector.http import Api, CollectorError
from blog_auto.collector.naver_search import NewsItem
from blog_auto.collector.pipeline import Collector, CollectSummary, Sources
from blog_auto.collector.searchad import KeywordStat
from blog_auto.config import CollectorConfig, EcosCycle, Topic, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.db.reviews import KeywordReviewRecord, record_reviews

WriteConfig = Callable[[dict[str, str]], Path]
TODAY = date(2026, 11, 18)
NOW = datetime(2026, 11, 18, 0, 10, tzinfo=KST)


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
    doc_counts: dict[str, int] = field(default_factory=dict)
    limit_after: int | None = None
    blog_calls: list[str] = field(default_factory=list)

    def news(self, query: str, display: int) -> list[NewsItem]:
        return [NewsItem(title=title, raw={}) for title in self.titles.get(query, [])]

    def blog_total(self, query: str) -> int:
        self.blog_calls.append(query)
        if self.limit_after is not None and len(self.blog_calls) > self.limit_after:
            raise CollectorError(Api.SEARCH, FailureKind.LIMIT, "오늘 호출 상한에 닿았습니다")
        return self.doc_counts.get(query, 0)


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
            "doc_count_top_n": 10,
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
) -> CollectSummary:
    sources = Sources(
        searchad=searchad,
        search=search or FakeSearch(),
        datalab=datalab or FakeDatalab(),
        ecos=ecos,
        phrases=phrases or FakePhrases(),
        agent=agent,
    )
    return Collector(config, sources, connection, EventList(), today=TODAY, now=lambda: NOW).run()


def _stored(connection: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    rows = connection.execute(
        "SELECT k.KEYWORD, k.TOPIC, k.STATUS, k.STATUS_REASON, s.ORIGIN, s.DOC_COUNT, s.TREND_MULTIPLE, s.SCORE"
        " FROM keywords k JOIN keyword_snapshots s ON s.KEYWORD_ID = k.ID"
    ).fetchall()
    return {row["KEYWORD"]: row for row in rows}


def test_news_candidates_are_measured_first(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """데이터랩 자리가 모자라면 뉴스 키워드가 월간 검색수 큰 시드 키워드 후보보다 먼저 잰다 (D79).

    Given: 시드 키워드 후보 2개(1000 · 500), 뉴스 키워드 1개(100), 데이터랩 1개만
    When: 수집하면
    Then: 데이터랩 요청은 뉴스 구 하나
    """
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
    """뉴스 구로 검색광고를 부르면 그 구 자신의 행만 후보가 된다 — 연관 키워드는 넣지 않는다.

    Given: 뉴스 구 「뉴스 구」의 응답에 자기 행과 연관 행
    When: 수집하면
    Then: 뉴스구는 NEWS 로 저장, 뉴스구연관은 없음
    """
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


def test_doc_count_order_is_volume_times_trend(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """블로그 문서 수 조회 자리가 하나면 월간 검색수 × 증가율(배수)이 큰 후보가 받는다 (D79).

    Given: A 1000 · 평탄(1.0), B 600 · 두 배로 오름(2.0), 문서 수 자리 1개
    When: 수집하면
    Then: 블로그 문서 수는 B 만 조회
    """
    flat = {date(2026, 11, day): 1.0 for day in range(14, 18)}
    rising = {date(2026, 11, 14): 1.0, date(2026, 11, 15): 1.0, date(2026, 11, 16): 2.0, date(2026, 11, 17): 2.0}
    search = FakeSearch()

    _run(
        config.model_copy(update={"doc_count_top_n": 1}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 1000), _stat("B", 600)]}),
        search=search,
        datalab=FakeDatalab(series={"A": flat, "B": rising}),
    )

    assert search.blog_calls == ["B"]


def test_excluded_above_cutoff_are_stored_without_calls(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    """잘린 선 위의 제외 후보는 API 를 부르지 않고 EXCLUDED + 사유로 남고, 선 아래는 남지 않는다.

    Given: X(제외 키워드 선거, 2000) · A(1000) · B(500), 문서 수 자리 1개
    When: 수집하면
    Then: 문서 수는 A 만, X 는 EXCLUDED(제외 키워드: 선거) · 점수 없음, B 는 저장 안 됨
    """
    search = FakeSearch(doc_counts={"A": 10})

    _run(
        config.model_copy(update={"doc_count_top_n": 1}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("지방선거X", 2000), _stat("A", 1000), _stat("B", 500)]}),
        search=search,
    )

    stored = _stored(connection)
    excluded = stored["지방선거X"]
    assert search.blog_calls == ["A"]
    assert (excluded["STATUS"], excluded["STATUS_REASON"], excluded["SCORE"]) == (
        "EXCLUDED",
        "제외 키워드: 선거",
        None,
    )
    assert stored["A"]["SCORE"] is not None
    assert "B" not in stored


def test_search_limit_stops_further_calls_but_keeps_rows(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    """검색 상한에 닿으면 남은 문서 수 조회를 부르지 않고, 후보는 문서 수 · 점수 없이 남는다.

    Given: 후보 A · B · C, 두 번째 문서 수 조회에서 상한
    When: 수집하면
    Then: 조회는 A · B 두 번, A 만 점수, B · C 는 점수 없음, 상한 API 목록에 SEARCH
    """
    search = FakeSearch(doc_counts={"A": 10}, limit_after=1)

    summary = _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 3000), _stat("B", 2000), _stat("C", 1000)]}),
        search=search,
    )

    stored = _stored(connection)
    assert search.blog_calls == ["A", "B"]
    assert [stored[name]["SCORE"] is None for name in ("A", "B", "C")] == [False, True, True]
    assert summary.exhausted == ["SEARCH"]


def test_auth_failure_stops_collect(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """인증 실패는 건너뛰지 않고 수집 전체를 멈춘다 (DESIGN §9).

    Given: 검색광고가 auth 실패
    When: 수집하면
    Then: CollectorError(auth) 가 올라온다
    """
    error = CollectorError(Api.SEARCHAD, FailureKind.AUTH, "HTTP 403")

    with pytest.raises(CollectorError) as excinfo:
        _run(config, connection, searchad=FakeSearchAd({}, error=error))

    assert excinfo.value.kind is FailureKind.AUTH


def test_trend_window_ends_at_last_available_day(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """어제 데이터가 아직 없으면 창을 응답의 마지막 날에 맞춘다 — 없는 날을 0 으로 채워 증가율을 깎지 않게.

    Given: 오늘 11-18, 데이터는 11-13 ~ 11-16 (11-17 없음), 앞 1 · 1 → 최근 3 · 3
    When: 수집하면
    Then: 증가율(배수) 3.0 = +200% (11-17 을 0 으로 봤다면 0.75 = -25%)
    """
    series = {date(2026, 11, 13): 1.0, date(2026, 11, 14): 1.0, date(2026, 11, 15): 3.0, date(2026, 11, 16): 3.0}

    _run(
        config,
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 1000)]}),
        datalab=FakeDatalab(series={"A": series}),
    )

    assert _stored(connection)["A"]["TREND_MULTIPLE"] == pytest.approx(3.0)


def test_under_ten_on_both_devices_is_not_a_candidate(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """경계: PC · 모바일 모두 '< 10' 이면 월간 검색수 0 이라 후보에서 빠진다.

    Given: 작은(< 10 · < 10) · A(1000)
    When: 수집하면
    Then: A 만 저장
    """
    _run(config, connection, searchad=FakeSearchAd({"시드": [_stat("작은", None, None), _stat("A", 1000)]}))

    assert set(_stored(connection)) == {"A"}


def test_indicators_are_stored_or_skipped_with_warning(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """ECOS 지표는 설정한 시리즈마다 저장하고, 키가 없으면 경고를 남기고 건너뛴다.

    Given: 지표 소스가 있을 때와 없을 때
    When: 수집하면
    Then: 있으면 시리즈마다 1점 저장, 없으면 경고에 ECOS_API_KEY
    """
    with_ecos = _run(config, connection, searchad=FakeSearchAd({}), ecos=FakeEcos(points=[("202610", 2.5, "연%")]))
    without_ecos = _run(config, connection, searchad=FakeSearchAd({}))

    assert with_ecos.indicators == {series.id: 1 for series in config.ecos_series}
    assert any("ECOS_API_KEY" in warning for warning in without_ecos.warnings)


def test_indicator_failure_is_a_warning_per_series(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """ECOS 시리즈가 other 로 실패하면(응답 모양이 다름) 그 시리즈만 경고로 넘기고 수집은 끝까지 간다.

    Given: 시계열마다 CollectorError(other) 를 던지는 지표 소스, 후보 A
    When: 수집하면
    Then: 지표 저장 없음, 그 오류의 경고가 시리즈마다 하나, 후보 A 는 저장
    """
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


# ---------------------------------------------------------------- AI 단계 (D95)


@dataclass
class FakeAgent:
    pick: NewsKeywordPick | None = None
    reject: dict[str, tuple[RejectReason, str]] = field(default_factory=dict)
    topic_changes: dict[str, Topic] = field(default_factory=dict)
    fail_pick: bool = False
    fail_review: bool = False
    reviewed: list[list[str]] = field(default_factory=list)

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


def test_ai_rejected_candidate_gives_up_its_doc_count_slot(
    config: CollectorConfig, connection: sqlite3.Connection
) -> None:
    """AI 가 뺀 후보는 호출 자리를 쓰지 않고, 사유 코드와 함께 EXCLUDED 로 남는다.

    Given: 대형종목(3000, AI 가 stock_or_coin 으로 뺌) · A(1000), 문서 수 자리 1개
    When: 수집하면
    Then: 문서 수는 A 만, 대형종목은 「AI 검토: stock_or_coin — 개별 종목 시세」
    """
    search = FakeSearch()
    agent = FakeAgent(reject={"대형종목": ("stock_or_coin", "개별 종목 시세")})

    _run(
        config.model_copy(update={"doc_count_top_n": 1}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("대형종목", 3000), _stat("A", 1000)]}),
        search=search,
        agent=agent,
    )

    rejected = _stored(connection)["대형종목"]
    assert search.blog_calls == ["A"]
    assert (rejected["STATUS"], rejected["STATUS_REASON"]) == ("EXCLUDED", "AI 검토: stock_or_coin — 개별 종목 시세")


def test_ai_topic_change_is_saved(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """AI 가 주제를 바꾸면 그 주제로 문서 수를 조회하고 저장한다.

    Given: policy 시드에서 나온 적금계산기, AI 가 finance 로 재분류
    When: 수집하면
    Then: 저장된 주제는 FINANCE
    """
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


def test_review_failure_falls_back_to_exclude_keywords(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """AI 검토가 실패하면 수집을 멈추지 않고 제외 키워드만으로 진행하며 경고를 남긴다.

    Given: 검토가 실패하는 AI, 후보 A(2000) · B(1000), 문서 수 자리 2개
    When: 수집하면
    Then: A · B 모두 문서 수 조회, 검토 방식 MECHANICAL, 경고에 「AI 후보 검토 실패」
    """
    search = FakeSearch()

    summary = _run(
        config.model_copy(update={"doc_count_top_n": 2}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}),
        search=search,
        agent=FakeAgent(fail_review=True),
    )

    assert search.blog_calls == ["A", "B"]
    assert summary.review.mode == "MECHANICAL"
    assert any("AI 후보 검토 실패" in warning for warning in summary.warnings)


def test_valid_previous_verdict_is_not_asked_again(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """유효 기간 안의 이전 판정은 다시 묻지 않고 쓰고, 기간이 지난 판정은 다시 묻는다.

    Given: A 는 하루 전 REJECT, B 는 40일 전 KEEP (유효 30일)
    When: 수집하면
    Then: AI 에는 B 만 묻고, A 는 이전 판정대로 EXCLUDED
    """
    record_reviews(
        connection,
        None,
        [
            KeywordReviewRecord("A", "policy", "REJECT", "person", "인물", "old", "2026-11-17T00:10:00+09:00"),
            KeywordReviewRecord("B", "policy", "KEEP", None, None, "older", "2026-10-09T00:10:00+09:00"),
        ],
    )
    agent = FakeAgent()

    _run(config, connection, searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}), agent=agent)

    assert agent.reviewed == [["B"]]
    assert _stored(connection)["A"]["STATUS"] == "EXCLUDED"


def test_cached_verdict_with_unknown_topic_stops(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """이전 판정의 주제가 형식이 아니면 내부 불변조건 위반으로 멈춘다 — 후보의 처음 주제로 조용히 바꾸지 않는다.

    Given: 유효 기간 안의 KEEP 판정, 주제가 「health」
    When: 수집하면
    Then: RuntimeError
    """
    record_reviews(
        connection,
        None,
        [KeywordReviewRecord("A", "health", "KEEP", None, None, "old", "2026-11-17T00:10:00+09:00")],
    )

    with pytest.raises(RuntimeError, match="내부 불변조건 위반"):
        _run(config, connection, searchad=FakeSearchAd({"시드": [_stat("A", 2000)]}), agent=FakeAgent())


def test_review_covers_top_n_only(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """AI 검토는 주제마다 월간 검색수 상위 review_top_n 개만 보내고, 검토받지 않은 후보는 호출 자리를 쓰지 않는다.

    Given: review_top_n 1, 후보 A(2000) · B(1000), 문서 수 자리 2개
    When: 수집하면
    Then: AI 에는 A 만, 문서 수도 A 만
    """
    search = FakeSearch()
    agent = FakeAgent()

    _run(
        config.model_copy(update={"review_top_n": 1, "doc_count_top_n": 2}),
        connection,
        searchad=FakeSearchAd({"시드": [_stat("A", 2000), _stat("B", 1000)]}),
        search=search,
        agent=agent,
    )

    assert agent.reviewed == [["A"]]
    assert search.blog_calls == ["A"]


def test_news_keywords_not_in_titles_are_dropped(config: CollectorConfig, connection: sqlite3.Connection) -> None:
    """AI 가 고른 뉴스 키워드 중 제목에 없는 것은 버리고, 있는 것만 공백을 빼 검색광고에 넣는다.

    Given: 제목 「청년 월세 지원 확대」, AI 가 「월세 지원」 · 「근로장려금」을 고름
    When: 수집하면
    Then: 뉴스 키워드 검색광고 호출은 [월세지원] 하나
    """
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
    """AI 뉴스 키워드 고르기가 실패하면 kiwi 빈도순 후보로 진행하고 경고를 남긴다.

    Given: 고르기가 실패하는 AI, kiwi 후보 「뉴스 구」
    When: 수집하면
    Then: 검색광고에 [뉴스구], 경고에 「AI 뉴스 키워드 고르기 실패」
    """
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
    """같은 날 다시 수집하면 그 날 결과를 통째로 바꾼다 — 이번에 다시 모이지 않은 옛 행은 지우고, 다른 날은 둔다 (D77).

    Given: 오늘 수집된 옛키워드 · 어제 수집된 어제키워드 스냅샷
    When: 오늘 A 만 모이는 수집을 하면
    Then: 오늘 행은 A 만, 어제 행은 그대로, 지운 수 1
    """
    for keyword, day in (("옛키워드", "2026-11-18"), ("어제키워드", "2026-11-17")):
        keyword_id = save_keyword(connection, keyword=keyword, topic="POLICY", exclusion_reason=None, now="x")
        upsert_snapshot(
            connection,
            Snapshot(keyword_id, day, "NEWS", 10, 10, None, 1, None, 1.0, raw={}),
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
    """경계: 이번 수집이 한 행도 못 쓰면(예: 검색광고 상한) 같은 날 이전 결과를 지우지 않는다.

    Given: 오늘 수집된 옛키워드, 후보가 하나도 안 나오는 수집
    When: 수집하면
    Then: 옛키워드 행이 남고 지운 수 0
    """
    keyword_id = save_keyword(connection, keyword="옛키워드", topic="POLICY", exclusion_reason=None, now="x")
    upsert_snapshot(connection, Snapshot(keyword_id, "2026-11-18", "NEWS", 10, 10, None, 1, None, 1.0, raw={}))

    summary = _run(config, connection, searchad=FakeSearchAd({}))

    assert connection.execute("SELECT COUNT(*) FROM keyword_snapshots").fetchone()[0] == 1
    assert summary.pruned == 0
