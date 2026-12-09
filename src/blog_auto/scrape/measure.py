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
from blog_auto.collector.http import Api, CollectorError
from blog_auto.collector.pipeline import DATALAB_EXTRA_DAYS, KeywordStatsSource, PhraseSource, TrendSource
from blog_auto.collector.scoring import exclusion_term, is_rising, search_increase, trend_multiple
from blog_auto.collector.searchad import MAX_HINTS_PER_REQUEST, KeywordStat
from blog_auto.config import CollectorConfig, Topic, as_topic
from blog_auto.db.reviews import VERDICT_KEEP, latest_reviews
from blog_auto.runlog import EventLog
from blog_auto.scrape.screens import ScreenResult
from blog_auto.text import compact

REVIEW_AI = "AI"
REVIEW_FAILED = "FAILED"
REVIEW_NONE = "NONE"


class ScrapeAgent(Protocol):
    def pick_scrape_keywords(
        self, lines: Sequence[str], frequent_phrases: Sequence[str], *, per_topic: int, today: date
    ) -> NewsKeywordPick: ...

    def review_keywords(self, items: Sequence[ReviewItem], *, today: date) -> tuple[KeywordReview, str]: ...

    def review_criteria_hash(self) -> str: ...


@dataclass(frozen=True)
class ScrapeSources:
    searchad: KeywordStatsSource
    datalab: TrendSource
    phrases: PhraseSource
    agent: ScrapeAgent


@dataclass
class ScrapeKeyword:
    picked: str
    topic: Topic
    screens: list[str]
    stat: KeywordStat | None = None
    exclusion: str | None = None
    review: ReviewVerdict | None = None
    review_cached: bool = False
    outside_topic: Topic | None = None
    trend: float | None = None
    increase: float | None = None
    trend_daily: list[tuple[str, float]] = field(default_factory=list)
    rising: bool = False

    @property
    def keyword(self) -> str:
        return self.picked if self.stat is None else self.stat.keyword

    @property
    def volume(self) -> int:
        return 0 if self.stat is None else self.stat.volume

    def usable(self) -> bool:
        if self.stat is None or self.volume <= 0 or self.exclusion is not None or self.outside_topic is not None:
            return False
        return self.review is None or self.review.keep

    def as_json(self) -> dict[str, Any]:
        stat = self.stat
        return {
            "keyword": self.keyword,
            "picked": self.picked,
            "topic": self.topic,
            "screens": self.screens,
            "searchad_hit": stat is not None,
            "monthly_pc": None if stat is None else stat.monthly_pc,
            "monthly_mobile": None if stat is None else stat.monthly_mobile,
            "volume": self.volume,
            "exclusion": self.exclusion,
            "review": None if self.review is None else {**asdict(self.review), "cached": self.review_cached},
            "outside_topic": self.outside_topic,
            "trend_multiple": self.trend,
            "search_increase": self.increase,
            "rising": self.rising,
            "datalab_daily": self.trend_daily or None,
            "searchad_raw": None if stat is None else dict(stat.raw),
        }


@dataclass
class ScrapeSummary:
    screens: dict[str, int | str] = field(default_factory=dict)
    lines: int = 0
    phrase_pool: int = 0
    picked: int = 0
    searchad_hits: int = 0
    review_mode: str = REVIEW_NONE
    review_cached: int = 0
    review_asked: int = 0
    kept: int = 0
    trend_measured: int = 0
    rising: int = 0
    exhausted: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScrapeResult:
    scraped_on: str
    screens: list[ScreenResult]
    summary: ScrapeSummary = field(default_factory=ScrapeSummary)
    frequent_phrases: list[str] = field(default_factory=list)
    picked: dict[str, list[str]] = field(default_factory=dict)
    pick_problems: list[str] = field(default_factory=list)
    review_problems: list[str] = field(default_factory=list)
    keywords: list[ScrapeKeyword] = field(default_factory=list)
    error: str | None = None

    def as_json(self, run_key: str) -> dict[str, Any]:
        return {
            "run_key": run_key,
            "scraped_on": self.scraped_on,
            "error": self.error,
            "summary": self.summary.as_dict(),
            "screens": [asdict(screen) for screen in self.screens],
            "frequent_phrases": self.frequent_phrases,
            "picked": self.picked,
            "pick_problems": self.pick_problems,
            "review_problems": self.review_problems,
            "keywords": [keyword.as_json() for keyword in self.keywords],
        }


class Scraper:
    def __init__(
        self,
        config: CollectorConfig,
        sources: ScrapeSources,
        connection: sqlite3.Connection,
        log: EventLog,
        *,
        today: date,
        now: Callable[[], datetime],
    ) -> None:
        self._config = config
        self._sources = sources
        self._connection = connection
        self._log = log
        self._today = today
        self._now = now

    def run(self, screens: Sequence[ScreenResult]) -> ScrapeResult:
        result = ScrapeResult(scraped_on=self._today.isoformat(), screens=list(screens))
        summary = result.summary
        for screen in screens:
            summary.screens[screen.id] = len(screen.lines) if screen.skipped is None else screen.skipped
            if screen.skipped is not None:
                self._warn(summary, screen.skipped)
        lines = _dedupe(line for screen in screens for line in screen.lines)
        summary.lines = len(lines)
        if not lines:
            result.error = "받은 제목 줄이 없습니다 — 화면을 하나도 받지 못했거나 화면에 링크 글자가 없습니다"
            return result
        result.frequent_phrases = self._sources.phrases.top_phrases(lines, (), self._config.news_phrase_pool)
        summary.phrase_pool = len(result.frequent_phrases)
        try:
            pick = self._sources.agent.pick_scrape_keywords(
                lines, result.frequent_phrases, per_topic=self._config.news_phrase_top_n, today=self._today
            )
        except AgentStepError as exc:
            result.error = f"AI 키워드 고르기 실패 — {exc}"
            return result
        inputs = [
            NewsTopicInput(topic=topic, queries=(), titles=lines, frequent_phrases=result.frequent_phrases)
            for topic in self._config.topics
        ]
        accepted, result.pick_problems = accept_news_picks(pick, inputs, self._config.news_phrase_top_n)
        result.picked = {topic: list(keywords) for topic, keywords in accepted.items()}
        if result.pick_problems:
            self._log.event("scrape", "pick_problems", problems=result.pick_problems)
        result.keywords = self._candidates(accepted, screens)
        summary.picked = len(result.keywords)
        try:
            self._measure(result, summary)
        except CollectorError as exc:
            if exc.kind is not FailureKind.AUTH:
                raise RuntimeError(
                    f"내부 불변조건 위반: 인증 실패가 아닌 API 오류가 스크래핑 흐름 밖으로 나옴 ({exc})"
                ) from exc
            result.error = (
                f"인증에 실패해 스크래핑을 멈췄습니다 — {exc}\n→ .env 의 키 값과 콘솔의 API 사용 설정을 확인하세요"
            )
        return result

    def _measure(self, result: ScrapeResult, summary: ScrapeSummary) -> None:
        self._attach_stats(result.keywords, summary)
        for keyword in result.keywords:
            keyword.exclusion = exclusion_term(keyword.keyword, self._config.exclude_terms)
        self._review(result, summary)
        summary.trend_measured = self._measure_trends(result.keywords, summary)
        for keyword in result.keywords:
            keyword.rising = keyword.usable() and is_rising(
                reviewed=keyword.review is not None and keyword.review.keep,
                increase=keyword.increase,
                trend=keyword.trend,
                increase_min=self._config.rising_increase_min,
                growth_min=self._config.rising_growth_min,
            )
        summary.kept = sum(1 for keyword in result.keywords if keyword.usable() and keyword.review is not None)
        summary.rising = sum(1 for keyword in result.keywords if keyword.rising)

    def _candidates(
        self, accepted: Mapping[Topic, Sequence[str]], screens: Sequence[ScreenResult]
    ) -> list[ScrapeKeyword]:
        screen_lines = [(screen.id, [compact(line) for line in screen.lines]) for screen in screens]
        seen: set[str] = set()
        found: list[ScrapeKeyword] = []
        for topic in self._config.topics:
            for picked in accepted.get(topic, ()):
                form = compact(picked)
                if not form or form in seen:
                    continue
                seen.add(form)
                where = [screen_id for screen_id, lines in screen_lines if any(form in line for line in lines)]
                found.append(ScrapeKeyword(picked=picked, topic=topic, screens=where))
        return found

    def _attach_stats(self, keywords: Sequence[ScrapeKeyword], summary: ScrapeSummary) -> None:
        by_form = {compact(keyword.picked): keyword for keyword in keywords}
        hints = list(by_form)
        for start in range(0, len(hints), MAX_HINTS_PER_REQUEST):
            batch = hints[start : start + MAX_HINTS_PER_REQUEST]
            stats = self._guard(summary, Api.SEARCHAD, partial(self._sources.searchad.keyword_stats, batch))
            by_keyword = {stat.keyword.upper(): stat for stat in stats or []}
            for hint in batch:
                stat = by_keyword.get(hint.upper())
                if stat is not None:
                    by_form[hint].stat = stat
                    summary.searchad_hits += 1

    def _review(self, result: ScrapeResult, summary: ScrapeSummary) -> None:
        pool = [keyword for keyword in result.keywords if keyword.usable()]
        if not pool:
            return
        agent = self._sources.agent
        since = iso(self._now() - timedelta(days=self._config.review_valid_days))
        cached = latest_reviews(
            self._connection, [keyword.keyword for keyword in pool], since, agent.review_criteria_hash()
        )
        for keyword in pool:
            record = cached.get(keyword.keyword)
            if record is not None:
                keyword.review = ReviewVerdict(
                    keep=record.verdict == VERDICT_KEEP,
                    topic=as_topic(record.topic),
                    reason=record.reason,
                    note=record.note,
                )
                keyword.review_cached = True
        summary.review_cached = sum(1 for keyword in pool if keyword.review_cached)
        to_ask = [keyword for keyword in pool if keyword.review is None]
        summary.review_asked = len(to_ask)
        summary.review_mode = REVIEW_AI
        if to_ask:
            items = [
                ReviewItem(id=f"k{index}", keyword=keyword.keyword, topic=keyword.topic)
                for index, keyword in enumerate(to_ask)
            ]
            try:
                review, _ = agent.review_keywords(items, today=self._today)
            except AgentStepError as exc:
                summary.review_mode = REVIEW_FAILED
                self._warn(summary, f"AI 후보 검토 실패 — 이전 판정만 씀: {exc}")
            else:
                verdicts, result.review_problems = apply_review(items, review)
                if result.review_problems:
                    self._log.event("scrape", "review_problems", problems=result.review_problems)
                for keyword in to_ask:
                    keyword.review = verdicts.get(keyword.keyword)
        for keyword in pool:
            verdict = keyword.review
            if verdict is None or not verdict.keep:
                continue
            if verdict.topic not in self._config.topics:
                keyword.outside_topic = verdict.topic
            else:
                keyword.topic = verdict.topic

    def _measure_trends(self, keywords: Sequence[ScrapeKeyword], summary: ScrapeSummary) -> int:
        config = self._config
        days = config.trend_recent_days + config.trend_base_days
        chosen = sorted((keyword for keyword in keywords if keyword.usable()), key=lambda k: (-k.volume, k.keyword))
        end = self._today - timedelta(days=1)
        start = end - timedelta(days=days - 1 + DATALAB_EXTRA_DAYS)
        measured = 0
        for index in range(0, len(chosen), MAX_GROUPS_PER_REQUEST):
            batch = chosen[index : index + MAX_GROUPS_PER_REQUEST]
            names = [keyword.keyword for keyword in batch]
            ratios = self._guard(summary, Api.DATALAB, partial(self._sources.datalab.daily_ratios, names, start, end))
            present = [day for series in (ratios or {}).values() for day in series]
            if ratios is None or not present:
                continue
            last = max(present)
            window = [last - timedelta(days=days - 1 - offset) for offset in range(days)]
            for keyword in batch:
                series = ratios.get(keyword.keyword)
                if series is None:
                    continue
                daily = [(day.isoformat(), series.get(day, 0.0)) for day in window]
                values = [value for _, value in daily]
                keyword.trend = trend_multiple(
                    values,
                    recent_days=config.trend_recent_days,
                    base_days=config.trend_base_days,
                    cap=config.trend_multiple_cap,
                )
                keyword.increase = search_increase(
                    values,
                    volume=keyword.volume,
                    recent_days=config.trend_recent_days,
                    base_days=config.trend_base_days,
                )
                keyword.trend_daily = daily
                measured += 1
        return measured

    def _guard[T](self, summary: ScrapeSummary, api: Api, action: Callable[[], T]) -> T | None:
        if api.value in summary.exhausted:
            return None
        try:
            return action()
        except CollectorError as exc:
            if exc.kind is FailureKind.AUTH:
                raise
            if exc.kind is FailureKind.LIMIT:
                summary.exhausted.append(exc.api.value)
            self._warn(summary, str(exc))
            return None

    def _warn(self, summary: ScrapeSummary, message: str) -> None:
        summary.warnings.append(message)
        self._log.event("scrape", "warning", message=message)


def _dedupe(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
