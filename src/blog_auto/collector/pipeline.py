"""수집 흐름 (DESIGN §7.1, D79 · D95).

후보 모으기(시드 키워드 → 연관 키워드, 뉴스 제목 → kiwi → AI 가 뉴스 키워드 고름) → 제외 키워드(1차 거름)
→ AI 검토 → 데이터랩 검색량 증가율 → 블로그 문서 수 → 점수 → 저장, 그리고 ECOS 지표.

API · AI 호출은 트랜잭션 밖에서만 한다 — 호출 기록이 저장 실패와 함께 되돌려지면 호출 상한을 덜 센다.
한 API 가 상한에 닿으면 그 API 만 멈추고 나머지는 계속한다. API 인증 실패는 전체를 멈춘다.
AI 단계가 실패하면 기계적 결과로 진행하고 경고를 남긴다.
"""

import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any, Protocol

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import iso
from blog_auto.collector.ai import (
    KeywordReview,
    NewsKeywordPick,
    NewsTopicInput,
    ReviewItem,
    ReviewVerdict,
    accept_news_picks,
    apply_review,
    compact,
)
from blog_auto.collector.ecos import period_range
from blog_auto.collector.http import Api, CollectorError
from blog_auto.collector.naver_search import NewsItem
from blog_auto.collector.scoring import doc_count_priority, exclusion_term, score, trend_multiple
from blog_auto.collector.searchad import MAX_HINTS_PER_REQUEST, KeywordStat, hint_form
from blog_auto.config import CollectorConfig, EcosCycle, Topic
from blog_auto.db.connection import transaction
from blog_auto.db.indicators import upsert_points
from blog_auto.db.keywords import Snapshot, prune_day, save_keyword, upsert_snapshot
from blog_auto.db.reviews import VERDICT_KEEP, VERDICT_REJECT, KeywordReviewRecord, latest_reviews, record_reviews

ORIGIN_SEED = "SEED"
ORIGIN_NEWS = "NEWS"
DATALAB_GROUPS_PER_REQUEST = 5
# 어제 데이터가 아직 없을 때를 대비해 앞으로 더 받는 날 — 창은 응답의 마지막 날짜에 맞춘다
DATALAB_EXTRA_DAYS = 3
REVIEW_AI = "AI"  # 이번 실행에 AI 가 검토함 (또는 모두 유효한 이전 판정)
REVIEW_MECHANICAL = "MECHANICAL"  # AI 없이 제외 키워드만 — AI 꺼짐 · 실패


class KeywordStatsSource(Protocol):
    def keyword_stats(self, hints: Sequence[str]) -> list[KeywordStat]: ...


class SearchSource(Protocol):
    def blog_total(self, query: str) -> int: ...

    def news(self, query: str, display: int) -> list[NewsItem]: ...


class TrendSource(Protocol):
    def daily_ratios(self, keywords: Sequence[str], start: date, end: date) -> dict[str, dict[date, float]]: ...


class IndicatorSource(Protocol):
    def series(
        self, *, stat_code: str, item_code: str, cycle: EcosCycle, start: str, end: str, max_rows: int
    ) -> list[tuple[str, float, str | None]]: ...


class PhraseSource(Protocol):
    def top_phrases(self, titles: Iterable[str], queries: Sequence[str], top_n: int) -> list[str]: ...


class KeywordAgent(Protocol):
    def pick_news_keywords(
        self, inputs: Sequence[NewsTopicInput], *, per_topic: int, today: date
    ) -> NewsKeywordPick: ...

    def review_keywords(self, items: Sequence[ReviewItem], *, today: date) -> tuple[KeywordReview, str]: ...


class EventLog(Protocol):
    def event(self, step: str, event: str, **data: Any) -> None: ...


@dataclass(frozen=True)
class Sources:
    searchad: KeywordStatsSource
    search: SearchSource
    datalab: TrendSource
    ecos: IndicatorSource | None  # None = ECOS 키 없음
    phrases: PhraseSource
    agent: KeywordAgent | None  # None = AI 단계 없이 기계적으로만


@dataclass
class Candidate:
    stat: KeywordStat
    topic: Topic
    origin: str
    exclusion: str | None = None
    review: ReviewVerdict | None = None
    trend: float | None = None
    trend_daily: list[tuple[str, float]] = field(default_factory=list)
    doc_count: int | None = None

    @property
    def keyword(self) -> str:
        return self.stat.keyword

    @property
    def volume(self) -> int:
        return self.stat.volume

    @property
    def rejected_by_review(self) -> bool:
        return self.review is not None and not self.review.keep

    def exclusion_reason(self) -> str | None:
        if self.exclusion is not None:
            return f"제외 키워드: {self.exclusion}"
        if self.review is not None and not self.review.keep:
            return f"AI 검토: {self.review.reason} — {self.review.note}"
        return None


@dataclass
class TopicSummary:
    news_titles: int = 0
    news_pool: int = 0
    news_picked: int = 0
    news_hits: int = 0
    candidates: int = 0
    excluded: int = 0
    doc_counted: int = 0
    stored: int = 0


@dataclass
class ReviewSummary:
    mode: str = REVIEW_MECHANICAL
    pool: int = 0
    cached: int = 0
    asked: int = 0
    kept: int = 0
    rejected: int = 0
    topic_changed: int = 0
    problems: list[str] = field(default_factory=list)


@dataclass
class CollectSummary:
    topics: dict[str, TopicSummary]
    news_mode: str = REVIEW_MECHANICAL
    review: ReviewSummary = field(default_factory=ReviewSummary)
    trend_measured: int = 0
    pruned: int = 0
    indicators: dict[str, int] = field(default_factory=dict)
    exhausted: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class Collector:
    def __init__(
        self,
        config: CollectorConfig,
        sources: Sources,
        connection: sqlite3.Connection,
        log: EventLog,
        *,
        today: date,
        now: Callable[[], datetime],
        run_id: int | None = None,
    ) -> None:
        self._config = config
        self._sources = sources
        self._connection = connection
        self._log = log
        self._today = today
        self._now = now
        self._run_id = run_id
        self._summary = CollectSummary(topics={topic: TopicSummary() for topic in config.topics})
        # None = 제한 없음 (기계적 거름만). 집합이면 AI 가 통과시킨 키워드만 호출 자리를 쓴다
        self._allowed: set[str] | None = None
        self._written: set[int] = set()

    def run(self) -> CollectSummary:
        candidates = self._gather()
        for candidate in candidates.values():
            candidate.exclusion = exclusion_term(candidate.keyword, self._config.exclude_terms)
        self._allowed = self._review(candidates)
        self._summary.trend_measured = self._measure_trends(candidates)
        self._count_and_store(candidates)
        self._summary.pruned = self._prune_day()
        self._summary.indicators = self._collect_indicators()
        self._log.event("collect", "summary", **self._summary.as_dict())
        return self._summary

    # ------------------------------------------------------------ 후보 모으기
    def _gather(self) -> dict[str, Candidate]:
        # 키는 대문자 — 검색광고가 영문을 대문자로 돌려줌 (ISA · IRP)
        candidates: dict[str, Candidate] = {}
        news_inputs: list[NewsTopicInput] = []
        for topic in self._config.topics:
            seeds = _dedupe(form for form in (hint_form(seed) for seed in self._config.seeds.get(topic, ())) if form)
            for batch in _chunks(seeds, MAX_HINTS_PER_REQUEST):
                for stat in self._guard(Api.SEARCHAD, partial(self._sources.searchad.keyword_stats, batch)) or []:
                    _add(candidates, stat, topic, ORIGIN_SEED)
            queries = self._config.news_queries.get(topic, ())
            titles: list[str] = []
            for query in queries:
                items = (
                    self._guard(Api.SEARCH, partial(self._sources.search.news, query, self._config.news_display)) or []
                )
                titles.extend(item.title for item in items)
            pool = self._sources.phrases.top_phrases(titles, queries, self._config.news_phrase_pool) if titles else []
            news_inputs.append(NewsTopicInput(topic=topic, queries=queries, titles=titles, frequent_phrases=pool))
            self._summary.topics[topic].news_titles = len(titles)
            self._summary.topics[topic].news_pool = len(pool)

        for topic, keywords in self._pick_news_keywords(news_inputs).items():
            summary = self._summary.topics[topic]
            summary.news_picked = len(keywords)
            hints = _dedupe(form for form in (compact(keyword) for keyword in keywords) if form)
            for batch in _chunks(hints, MAX_HINTS_PER_REQUEST):
                stats = self._guard(Api.SEARCHAD, partial(self._sources.searchad.keyword_stats, batch)) or []
                # 그 키워드 자신의 행만 — 연관 키워드까지 넣으면 뉴스 후보가 수천 개로 늘어남
                by_keyword = {stat.keyword.upper(): stat for stat in stats}
                for hint in batch:
                    stat = by_keyword.get(hint.upper())
                    if stat is not None:
                        summary.news_hits += 1
                        _add(candidates, stat, topic, ORIGIN_NEWS)
            self._log.event("collect", "news_keywords", topic=topic, keywords=keywords, hits=summary.news_hits)
        return candidates

    def _pick_news_keywords(self, inputs: Sequence[NewsTopicInput]) -> dict[Topic, list[str]]:
        per_topic = self._config.news_phrase_top_n
        # 기계적 결과 — AI 가 없거나 실패하면 kiwi 빈도순 상위
        mechanical: dict[Topic, list[str]] = {item.topic: list(item.frequent_phrases[:per_topic]) for item in inputs}
        agent = self._sources.agent
        if agent is None or not any(item.titles for item in inputs):
            return mechanical
        try:
            pick = agent.pick_news_keywords(inputs, per_topic=per_topic, today=self._today)
        except AgentStepError as exc:
            self._warn(f"AI 뉴스 키워드 고르기 실패 — kiwi 빈도순으로 진행: {exc}")
            return mechanical
        accepted, problems = accept_news_picks(pick, inputs, per_topic)
        self._summary.news_mode = REVIEW_AI
        if problems:
            self._log.event("collect", "news_keywords_problems", problems=problems)
        return accepted

    # ------------------------------------------------------------ AI 검토 (D95)
    def _review(self, candidates: dict[str, Candidate]) -> set[str] | None:
        """AI 가 통과시킨 키워드 집합. None 이면 AI 없이 제외 키워드만으로 거른 상태."""
        summary = self._summary.review
        pool: list[Candidate] = []
        for topic in self._config.topics:
            ranked = sorted(
                (c for c in candidates.values() if c.topic == topic and c.exclusion is None and c.volume > 0),
                key=lambda c: (-c.volume, c.keyword),
            )
            pool.extend(ranked[: self._config.review_top_n])
        summary.pool = len(pool)
        agent = self._sources.agent
        if agent is None or not pool:
            return None

        since = iso(self._now() - timedelta(days=self._config.review_valid_days))
        cached = latest_reviews(self._connection, [c.keyword for c in pool], since)
        for candidate in pool:
            record = cached.get(candidate.keyword)
            if record is not None:
                candidate.review = ReviewVerdict(
                    keep=record.verdict == VERDICT_KEEP,
                    topic=_topic(record.topic, candidate.topic),
                    reason=record.reason,
                    note=record.note,
                )
        summary.cached = sum(1 for c in pool if c.review is not None)
        to_ask = [c for c in pool if c.review is None]
        summary.asked = len(to_ask)
        if to_ask:
            items = [ReviewItem(id=f"k{index}", keyword=c.keyword, topic=c.topic) for index, c in enumerate(to_ask)]
            try:
                review, session_id = agent.review_keywords(items, today=self._today)
            except AgentStepError as exc:
                # 이전 판정(캐시)의 제외는 그대로 두고, 나머지는 제외 키워드만으로
                self._warn(f"AI 후보 검토 실패 — 제외 키워드만으로 진행: {exc}")
                return None
            verdicts, problems = apply_review(items, review)
            summary.problems = problems
            if problems:
                self._log.event("collect", "review_problems", problems=problems)
            self._save_reviews(verdicts, session_id)
            for candidate in to_ask:
                candidate.review = verdicts.get(candidate.keyword)

        summary.mode = REVIEW_AI
        for candidate in pool:
            if candidate.review is None:
                continue
            if candidate.review.keep:
                summary.kept += 1
                if candidate.review.topic != candidate.topic:
                    summary.topic_changed += 1
                    candidate.topic = candidate.review.topic
            else:
                summary.rejected += 1
        # 판정이 빠진 후보는 이번에는 검토 없이 통과 (캐시하지 않아 다음 실행에 다시 물음)
        return {c.keyword.upper() for c in pool if c.review is None or c.review.keep}

    def _save_reviews(self, verdicts: dict[str, ReviewVerdict], session_id: str) -> None:
        now = iso(self._now())
        records = [
            KeywordReviewRecord(
                keyword=keyword,
                topic=verdict.topic,
                verdict=VERDICT_KEEP if verdict.keep else VERDICT_REJECT,
                reason=verdict.reason,
                note=verdict.note,
                session_id=session_id,
                reviewed_at=now,
            )
            for keyword, verdict in verdicts.items()
        ]
        with transaction(self._connection):
            record_reviews(self._connection, self._run_id, records)

    def _usable(self, candidate: Candidate) -> bool:
        """호출 자리(데이터랩 · 문서 수)를 쓸 수 있는 후보."""
        if candidate.exclusion is not None or candidate.rejected_by_review or candidate.volume <= 0:
            return False
        return self._allowed is None or candidate.keyword.upper() in self._allowed

    # ------------------------------------------------------------ 데이터랩 검색량 증가율 (D79)
    def _measure_trends(self, candidates: dict[str, Candidate]) -> int:
        config = self._config
        eligible = [c for c in candidates.values() if self._usable(c)]
        # 뉴스 키워드(가장 새로운 신호) 먼저, 남은 자리는 월간 검색수 순
        chosen = sorted(eligible, key=lambda c: (c.origin != ORIGIN_NEWS, -c.volume, c.keyword))[: config.datalab_top_n]
        # 한 요청 안에서 가장 큰 값이 100 → 크기가 비슷한 것끼리 묶어야 작은 키워드가 0 근처로 눌리지 않음
        chosen.sort(key=lambda c: (-c.volume, c.keyword))
        days = config.trend_recent_days + config.trend_base_days
        end = self._today - timedelta(days=1)
        start = end - timedelta(days=days - 1 + DATALAB_EXTRA_DAYS)
        measured = 0
        for batch in _chunks(chosen, DATALAB_GROUPS_PER_REQUEST):
            ratios = self._guard(
                Api.DATALAB, partial(self._sources.datalab.daily_ratios, [c.keyword for c in batch], start, end)
            )
            present = [day for series in (ratios or {}).values() for day in series]
            if ratios is None or not present:
                continue
            last = max(present)
            window = [last - timedelta(days=days - 1 - offset) for offset in range(days)]
            for candidate in batch:
                series = ratios.get(candidate.keyword)
                if series is None:
                    continue
                # 응답에 없는 날은 검색이 없던 날로 봄
                daily = [series.get(day, 0.0) for day in window]
                candidate.trend = trend_multiple(
                    daily,
                    recent_days=config.trend_recent_days,
                    base_days=config.trend_base_days,
                    cap=config.trend_multiple_cap,
                )
                candidate.trend_daily = [(day.isoformat(), value) for day, value in zip(window, daily, strict=True)]
                measured += 1
        return measured

    # ------------------------------------------------------------ 블로그 문서 수 · 저장
    def _count_and_store(self, candidates: dict[str, Candidate]) -> None:
        for topic in self._config.topics:
            summary = self._summary.topics[topic]
            pool = sorted(
                (c for c in candidates.values() if c.topic == topic and c.volume > 0),
                key=lambda c: (-doc_count_priority(c.volume, c.trend), c.keyword),
            )
            summary.candidates = sum(1 for c in pool if self._usable(c))
            selected: list[Candidate] = []
            excluded: list[Candidate] = []
            for candidate in pool:
                if candidate.exclusion_reason() is not None:
                    # 잘린 선 위에서 제외된 것만 남김 — 무엇이 왜 빠졌는지 보이게
                    excluded.append(candidate)
                    continue
                if not self._usable(candidate):
                    continue
                if len(selected) >= self._config.doc_count_top_n:
                    break
                selected.append(candidate)
            for candidate in selected:
                candidate.doc_count = self._guard(
                    Api.SEARCH, partial(self._sources.search.blog_total, candidate.keyword)
                )
            summary.excluded = len(excluded)
            summary.doc_counted = sum(1 for c in selected if c.doc_count is not None)
            summary.stored = self._store([*selected, *excluded])

    def _store(self, rows: Sequence[Candidate]) -> int:
        now = iso(self._now())
        with transaction(self._connection):
            for candidate in rows:
                keyword_id = save_keyword(
                    self._connection,
                    keyword=candidate.keyword,
                    topic=candidate.topic.upper(),
                    exclusion_reason=candidate.exclusion_reason(),
                    now=now,
                    # AI 가 주제를 다시 정했으면 처음 주제보다 그 판정을 따름
                    reassign_topic=candidate.review is not None and candidate.review.keep,
                )
                self._written.add(keyword_id)
                candidate_score = (
                    None
                    if candidate.doc_count is None
                    else score(
                        candidate.volume,
                        candidate.doc_count,
                        candidate.trend,
                        volume_per_doc_cap=self._config.volume_per_doc_cap,
                    )
                )
                upsert_snapshot(
                    self._connection,
                    Snapshot(
                        keyword_id=keyword_id,
                        collected_on=self._today.isoformat(),
                        origin=candidate.origin,
                        monthly_pc=candidate.stat.monthly_pc,
                        monthly_mobile=candidate.stat.monthly_mobile,
                        comp_idx=candidate.stat.comp_idx,
                        doc_count=candidate.doc_count,
                        trend_multiple=candidate.trend,
                        score=candidate_score,
                        raw={
                            "searchad": candidate.stat.raw,
                            "datalab_daily": candidate.trend_daily or None,
                            "blog_total": candidate.doc_count,
                            "review": None if candidate.review is None else asdict(candidate.review),
                        },
                    ),
                )
        return len(rows)

    def _prune_day(self) -> int:
        # 한 행도 못 썼으면(전부 실패) 이전 결과를 지우지 않음
        if not self._written:
            return 0
        with transaction(self._connection):
            removed = prune_day(self._connection, self._today.isoformat(), self._written)
        if removed:
            self._log.event("collect", "pruned_same_day", removed=removed)
        return removed

    # ------------------------------------------------------------ ECOS 지표
    def _collect_indicators(self) -> dict[str, int]:
        ecos = self._sources.ecos
        if ecos is None:
            self._warn("ECOS_API_KEY 가 비어 지표 수집을 건너뜁니다 (docs/SETUP.md §9)")
            return {}
        stored: dict[str, int] = {}
        for series in self._config.ecos_series:
            start, end = period_range(series.cycle, series.lookback, self._today)
            points = self._guard(
                Api.ECOS,
                partial(
                    ecos.series,
                    stat_code=series.stat_code,
                    item_code=series.item_code,
                    cycle=series.cycle,
                    start=start,
                    end=end,
                    max_rows=series.lookback,
                ),
            )
            if points is None:
                continue
            with transaction(self._connection):
                stored[series.id] = upsert_points(self._connection, series.id, points, iso(self._now()))
        return stored

    # ------------------------------------------------------------ 실패 처리
    def _guard[T](self, api: Api, action: Callable[[], T]) -> T | None:
        # 상한에 닿은 API 는 다시 부르지 않음 — 429 를 받고도 계속 부르면 제한이 길어짐
        # (검색광고 API 공지 2020-12-18)
        if api.value in self._summary.exhausted:
            return None
        try:
            return action()
        except CollectorError as exc:
            if exc.kind is FailureKind.AUTH:
                self._log.event("collect", "auth_failed", api=exc.api.value, message=str(exc))
                raise
            if exc.kind is FailureKind.LIMIT:
                if exc.api.value not in self._summary.exhausted:
                    self._summary.exhausted.append(exc.api.value)
                    self._warn(str(exc))
            else:
                self._warn(str(exc))
            return None

    def _warn(self, message: str) -> None:
        self._summary.warnings.append(message)
        self._log.event("collect", "warning", message=message)


def _add(candidates: dict[str, Candidate], stat: KeywordStat, topic: Topic, origin: str) -> None:
    key = stat.keyword.upper()
    existing = candidates.get(key)
    if existing is None:
        candidates[key] = Candidate(stat=stat, topic=topic, origin=origin)
    elif origin == ORIGIN_NEWS:
        # 시드 키워드에서도 나온 키워드가 뉴스에도 나오면 「지금 뉴스에 있다」가 더 중요한 신호
        existing.origin = ORIGIN_NEWS


def _topic(value: str, fallback: Topic) -> Topic:
    for topic in ("policy", "economy", "finance"):
        if value == topic:
            return topic
    return fallback


def _dedupe(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value.upper() not in seen:
            seen.add(value.upper())
            result.append(value)
    return result


def _chunks[T](values: Sequence[T], size: int) -> list[Sequence[T]]:
    return [values[index : index + size] for index in range(0, len(values), size)]
