import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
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
)
from blog_auto.collector.datalab import MAX_GROUPS_PER_REQUEST
from blog_auto.collector.ecos import period_range
from blog_auto.collector.gov24 import Gov24Service, normalized_names
from blog_auto.collector.http import Api, CollectorError
from blog_auto.collector.naver_search import NewsItem
from blog_auto.collector.scoring import exclusion_term, is_rising, search_increase, trend_multiple
from blog_auto.collector.searchad import MAX_HINTS_PER_REQUEST, KeywordStat, hint_form
from blog_auto.config import CollectorConfig, EcosCycle, Topic, as_topic
from blog_auto.db.connection import transaction
from blog_auto.db.indicators import upsert_points
from blog_auto.db.keywords import Snapshot, prune_day, same_day_datalab, save_keyword, upsert_snapshot
from blog_auto.db.reviews import VERDICT_KEEP, VERDICT_REJECT, KeywordReviewRecord, latest_reviews, record_reviews
from blog_auto.runlog import EventLog
from blog_auto.text import compact

ORIGIN_SEED = "SEED"
ORIGIN_NEWS = "NEWS"
ORIGIN_GOV24 = "GOV24"
GOV24_TOPIC: Topic = "policy"
DATALAB_EXTRA_DAYS = 3
REVIEW_AI = "AI"
REVIEW_MECHANICAL = "MECHANICAL"


class KeywordStatsSource(Protocol):
    def keyword_stats(self, hints: Sequence[str]) -> list[KeywordStat]: ...


class SearchSource(Protocol):
    def news(self, query: str, display: int) -> list[NewsItem]: ...


class TrendSource(Protocol):
    def daily_ratios(self, keywords: Sequence[str], start: date, end: date) -> dict[str, dict[date, float]]: ...


class IndicatorSource(Protocol):
    def series(
        self, *, stat_code: str, item_code: str, cycle: EcosCycle, start: str, end: str, max_rows: int
    ) -> list[tuple[str, float, str | None]]: ...


class PhraseSource(Protocol):
    def top_phrases(self, titles: Iterable[str], queries: Sequence[str], top_n: int) -> list[str]: ...


class Gov24Source(Protocol):
    def popular_services(self, views_min: int) -> list[Gov24Service]: ...


class KeywordAgent(Protocol):
    def pick_news_keywords(
        self, inputs: Sequence[NewsTopicInput], *, per_topic: int, today: date
    ) -> NewsKeywordPick: ...

    def review_keywords(self, items: Sequence[ReviewItem], *, today: date) -> tuple[KeywordReview, str]: ...

    def review_criteria_hash(self) -> str: ...


@dataclass(frozen=True)
class Sources:
    searchad: KeywordStatsSource
    search: SearchSource
    datalab: TrendSource
    ecos: IndicatorSource | None
    phrases: PhraseSource
    agent: KeywordAgent | None
    gov24: Gov24Source | None = None


@dataclass
class Candidate:
    stat: KeywordStat
    topic: Topic
    origin: str
    exclusion: str | None = None
    review: ReviewVerdict | None = None
    trend: float | None = None
    trend_daily: list[tuple[str, float]] = field(default_factory=list)
    increase: float | None = None
    within_line: bool = False
    outside_topic: Topic | None = None

    @property
    def keyword(self) -> str:
        return self.stat.keyword

    @property
    def volume(self) -> int:
        return self.stat.volume

    def exclusion_reason(self) -> str | None:
        if self.exclusion is not None:
            return f"제외 키워드: {self.exclusion}"
        if self.review is not None and not self.review.keep:
            return f"AI 검토: {self.review.reason} — {self.review.note}"
        if self.outside_topic is not None:
            return f"수집 밖 형식: {self.outside_topic}"
        return None


@dataclass
class TopicSummary:
    news_titles: int = 0
    news_pool: int = 0
    news_picked: int = 0
    news_hits: int = 0
    candidates: int = 0
    excluded: int = 0
    rising: int = 0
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
class Gov24Summary:
    services: int = 0
    names: int = 0
    asked: int = 0
    added: int = 0


@dataclass
class CollectSummary:
    topics: dict[str, TopicSummary]
    news_mode: str = REVIEW_MECHANICAL
    review: ReviewSummary = field(default_factory=ReviewSummary)
    gov24: Gov24Summary | None = None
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
        holiday_queries: Mapping[Topic, Sequence[str]] | None = None,
    ) -> None:
        self._config = config
        self._sources = sources
        self._connection = connection
        self._log = log
        self._today = today
        self._now = now
        self._run_id = run_id
        self._holiday_queries: Mapping[Topic, Sequence[str]] = holiday_queries or {}
        self._summary = CollectSummary(topics={topic: TopicSummary() for topic in config.topics})
        self._allowed: set[str] = set()
        self._written: set[int] = set()

    def run(self) -> CollectSummary:
        candidates = self._gather()
        for candidate in candidates.values():
            candidate.exclusion = exclusion_term(candidate.keyword, self._config.exclude_terms)
        self._allowed = self._review(candidates)
        self._summary.trend_measured = self._measure_trends(candidates)
        self._store_lines(candidates)
        self._summary.pruned = self._prune_day()
        self._summary.indicators = self._collect_indicators()
        self._log.event("collect", "summary", **self._summary.as_dict())
        return self._summary

    def _gather(self) -> dict[str, Candidate]:
        services = self._popular_services()
        candidates: dict[str, Candidate] = {}
        news_inputs: list[NewsTopicInput] = []
        for topic in self._config.topics:
            seeds = _dedupe(form for form in (hint_form(seed) for seed in self._config.seeds.get(topic, ())) if form)
            for batch in _chunks(seeds, MAX_HINTS_PER_REQUEST):
                for stat in self._guard(Api.SEARCHAD, partial(self._sources.searchad.keyword_stats, batch)) or []:
                    _add(candidates, stat, topic, ORIGIN_SEED)
            queries = _dedupe([*self._config.news_queries.get(topic, ()), *self._holiday_queries.get(topic, ())])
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
                by_keyword = {stat.keyword.upper(): stat for stat in stats}
                for hint in batch:
                    stat = by_keyword.get(hint.upper())
                    if stat is not None:
                        summary.news_hits += 1
                        _add(candidates, stat, topic, ORIGIN_NEWS)
            self._log.event("collect", "news_keywords", topic=topic, keywords=keywords, hits=summary.news_hits)
        self._add_gov24(candidates, services)
        return candidates

    def _popular_services(self) -> list[Gov24Service]:
        if not self._config.gov24:
            return []
        self._summary.gov24 = summary = Gov24Summary()
        source = self._sources.gov24
        if source is None:
            self._warn("DATA_GO_KR_SERVICE_KEY 가 비어 정부24 서비스 후보를 건너뜁니다 (docs/SETUP.md §11)")
            return []
        services = self._guard(Api.DATA_GO_KR, partial(source.popular_services, self._config.gov24_views_min)) or []
        summary.services = len(services)
        return services

    def _add_gov24(self, candidates: dict[str, Candidate], services: Sequence[Gov24Service]) -> None:
        summary = self._summary.gov24
        if summary is None or not services:
            return
        ranked = sorted(services, key=lambda service: -service.views)
        names = _dedupe(name for service in ranked for name in normalized_names(service.name))
        hints = [name for name in names if name.upper() not in candidates]
        summary.names = len(names)
        added: list[str] = []
        for batch in _chunks(hints, MAX_HINTS_PER_REQUEST):
            stats = self._guard(Api.SEARCHAD, partial(self._sources.searchad.keyword_stats, batch))
            if stats is None:
                continue
            summary.asked += len(batch)
            by_keyword = {stat.keyword.upper(): stat for stat in stats}
            for hint in batch:
                stat = by_keyword.get(hint.upper())
                if stat is not None and stat.keyword.upper() not in candidates:
                    _add(candidates, stat, GOV24_TOPIC, ORIGIN_GOV24)
                    if stat.volume > 0:
                        added.append(stat.keyword)
        summary.added = len(added)
        self._log.event("collect", "gov24", services=summary.services, names=summary.names, added=added)

    def _pick_news_keywords(self, inputs: Sequence[NewsTopicInput]) -> dict[Topic, list[str]]:
        per_topic = self._config.news_phrase_top_n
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

    def _review(self, candidates: dict[str, Candidate]) -> set[str]:
        summary = self._summary.review
        pool = [candidate for topic in self._config.topics for candidate in self._draw_line(candidates, topic)]
        summary.pool = len(pool)
        in_pool = {c.keyword.upper() for c in pool}
        agent = self._sources.agent
        if agent is None or not pool:
            return in_pool

        since = iso(self._now() - timedelta(days=self._config.review_valid_days))
        criteria_hash = agent.review_criteria_hash()
        cached = latest_reviews(self._connection, [c.keyword for c in pool], since, criteria_hash)
        for candidate in pool:
            record = cached.get(candidate.keyword)
            if record is not None:
                candidate.review = ReviewVerdict(
                    keep=record.verdict == VERDICT_KEEP,
                    topic=as_topic(record.topic),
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
                self._warn(f"AI 후보 검토 실패 — 제외 키워드만으로 진행: {exc}")
                self._apply_verdicts(pool)
                return in_pool
            verdicts, problems = apply_review(items, review)
            summary.problems = problems
            if problems:
                self._log.event("collect", "review_problems", problems=problems)
            self._save_reviews(verdicts, session_id, criteria_hash)
            for candidate in to_ask:
                candidate.review = verdicts.get(candidate.keyword)

        summary.mode = REVIEW_AI
        self._apply_verdicts(pool)
        return {c.keyword.upper() for c in pool if c.review is None or c.review.keep}

    def _apply_verdicts(self, pool: Sequence[Candidate]) -> None:
        summary = self._summary.review
        for candidate in pool:
            if candidate.review is None:
                continue
            if candidate.review.keep:
                summary.kept += 1
                if candidate.review.topic not in self._config.topics:
                    candidate.outside_topic = candidate.review.topic
                elif candidate.review.topic != candidate.topic:
                    summary.topic_changed += 1
                    candidate.topic = candidate.review.topic
            else:
                summary.rejected += 1

    def _draw_line(self, candidates: dict[str, Candidate], topic: Topic) -> list[Candidate]:
        pool: list[Candidate] = []
        ranked = sorted((c for c in candidates.values() if c.topic == topic and c.volume > 0), key=_news_first)
        for candidate in ranked:
            if len(pool) >= self._config.review_top_n:
                break
            candidate.within_line = True
            if candidate.exclusion is None:
                pool.append(candidate)
        return pool

    def _save_reviews(self, verdicts: dict[str, ReviewVerdict], session_id: str, criteria_hash: str) -> None:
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
                criteria_hash=criteria_hash,
            )
            for keyword, verdict in verdicts.items()
        ]
        with transaction(self._connection):
            record_reviews(self._connection, self._run_id, records)

    def _usable(self, candidate: Candidate) -> bool:
        if candidate.exclusion_reason() is not None or candidate.volume <= 0:
            return False
        return candidate.keyword.upper() in self._allowed

    def _rising(self, candidate: Candidate) -> bool:
        return self._usable(candidate) and is_rising(
            reviewed=candidate.review is not None and candidate.review.keep,
            increase=candidate.increase,
            trend=candidate.trend,
            increase_min=self._config.rising_increase_min,
            growth_min=self._config.rising_growth_min,
        )

    def _measure_trends(self, candidates: dict[str, Candidate]) -> int:
        config = self._config
        eligible = [c for c in candidates.values() if self._usable(c)]
        days = config.trend_recent_days + config.trend_base_days
        earlier = same_day_datalab(self._connection, self._today.isoformat(), [c.keyword for c in eligible])
        measured = 0
        for candidate in eligible:
            daily = earlier.get(candidate.keyword)
            if daily is not None and len(daily) == days:
                self._set_measurement(candidate, daily)
                measured += 1
        slots = max(config.datalab_top_n - measured, 0)
        chosen = sorted((c for c in eligible if not c.trend_daily), key=_news_first)[:slots]
        chosen.sort(key=lambda c: (-c.volume, c.keyword))
        end = self._today - timedelta(days=1)
        start = end - timedelta(days=days - 1 + DATALAB_EXTRA_DAYS)
        for batch in _chunks(chosen, MAX_GROUPS_PER_REQUEST):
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
                self._set_measurement(candidate, [(day.isoformat(), series.get(day, 0.0)) for day in window])
                measured += 1
        return measured

    def _set_measurement(self, candidate: Candidate, daily: list[tuple[str, float]]) -> None:
        config = self._config
        values = [value for _, value in daily]
        candidate.trend = trend_multiple(
            values,
            recent_days=config.trend_recent_days,
            base_days=config.trend_base_days,
            cap=config.trend_multiple_cap,
        )
        candidate.increase = search_increase(
            values, volume=candidate.volume, recent_days=config.trend_recent_days, base_days=config.trend_base_days
        )
        candidate.trend_daily = daily

    def _store_lines(self, candidates: dict[str, Candidate]) -> None:
        for topic in self._config.topics:
            summary = self._summary.topics[topic]
            rows = sorted((c for c in candidates.values() if c.topic == topic and c.within_line), key=_news_first)
            summary.candidates = sum(1 for c in rows if self._usable(c))
            summary.excluded = sum(1 for c in rows if c.exclusion_reason() is not None)
            summary.rising = sum(1 for c in rows if self._rising(c))
            summary.stored = self._store(rows)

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
                    reassign_topic=candidate.review is not None and candidate.review.keep,
                )
                self._written.add(keyword_id)
                upsert_snapshot(
                    self._connection,
                    Snapshot(
                        keyword_id=keyword_id,
                        collected_on=self._today.isoformat(),
                        origin=candidate.origin,
                        monthly_pc=candidate.stat.monthly_pc,
                        monthly_mobile=candidate.stat.monthly_mobile,
                        comp_idx=candidate.stat.comp_idx,
                        trend_multiple=candidate.trend,
                        search_increase=candidate.increase,
                        rising=self._rising(candidate),
                        raw={
                            "searchad": candidate.stat.raw,
                            "datalab_daily": candidate.trend_daily or None,
                            "review": None if candidate.review is None else asdict(candidate.review),
                        },
                    ),
                )
        return len(rows)

    def _prune_day(self) -> int:
        if not self._written:
            return 0
        with transaction(self._connection):
            removed = prune_day(self._connection, self._today.isoformat(), self._written)
        if removed:
            self._log.event("collect", "pruned_same_day", removed=removed)
        return removed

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

    def _guard[T](self, api: Api, action: Callable[[], T]) -> T | None:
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


def _news_first(candidate: Candidate) -> tuple[bool, int, str]:
    return candidate.origin != ORIGIN_NEWS, -candidate.volume, candidate.keyword


def _add(candidates: dict[str, Candidate], stat: KeywordStat, topic: Topic, origin: str) -> None:
    key = stat.keyword.upper()
    existing = candidates.get(key)
    if existing is None:
        candidates[key] = Candidate(stat=stat, topic=topic, origin=origin)
    elif origin == ORIGIN_NEWS:
        existing.origin = ORIGIN_NEWS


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
