"""수집의 AI 단계 — 뉴스 키워드 고르기 · 후보 키워드 검토 (D95).

기계적 1차 결과를 AI 에 넘기고, AI 응답(JSON 스키마)을 스크립트가 다시 검사한다.
- 뉴스 키워드: 제목 안에 없는 글자로 만든 키워드는 버린다 (지어낸 검색어 차단)
- 검토: id 집합을 맞춰 본다 — 모르는 id 는 버리고, 두 곳에 있으면 reject, 빠진 id 는 판정 없음
"""

import json
import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel

from blog_auto.agent.calls import AgentCaller
from blog_auto.agent.invoke import Runner, run_subprocess
from blog_auto.agent.prompts import render_prompt, topic_policy
from blog_auto.config import AgentConfig, Topic
from blog_auto.runlog import RunLog

STEP_NEWS_KEYWORDS = "NEWS_KEYWORDS"
STEP_KEYWORD_REVIEW = "KEYWORD_REVIEW"

RejectReason = Literal[
    "stock_or_coin",
    "company_or_brand",
    "person",
    "politics",
    "entertainment",
    "incident",
    "health",
    "off_topic",
    "too_broad",
]
# 프롬프트의 사유 표 · 사람이 보는 사유 문구 — 코드는 RejectReason 과 같아야 함
REJECT_REASONS: Mapping[str, str] = {
    "stock_or_coin": "개별 종목 · 코인 · 시세",
    "company_or_brand": "특정 기업 · 브랜드 · 상품 · 서비스 이름",
    "person": "사람 이름 · 직함",
    "politics": "정당 · 정치인 · 선거",
    "entertainment": "연예",
    "incident": "사건 · 사고 · 재난 소식",
    "health": "질병 · 치료 같은 건강 · 의료 조언",
    "off_topic": "정책 · 경제 · 재테크와 무관",
    "too_broad": "너무 넓어 검색 의도를 알 수 없음",
}
_NON_WORD = re.compile(r"[^0-9A-Za-z가-힣]")


# ---------------------------------------------------------------- 응답 모델 (JSON 스키마의 원천)


class NewsKeyword(BaseModel):
    topic: Topic
    keyword: str


class NewsKeywordPick(BaseModel):
    keywords: list[NewsKeyword]


class RejectedKeyword(BaseModel):
    id: str
    reason: RejectReason
    note: str


class TopicChange(BaseModel):
    id: str
    topic: Topic


class KeywordReview(BaseModel):
    keep: list[str]
    reject: list[RejectedKeyword]
    topic_changes: list[TopicChange]


# ---------------------------------------------------------------- 입력 · 판정


@dataclass(frozen=True)
class NewsTopicInput:
    topic: Topic
    queries: Sequence[str]
    titles: Sequence[str]
    frequent_phrases: Sequence[str]


@dataclass(frozen=True)
class ReviewItem:
    id: str
    keyword: str
    topic: Topic


@dataclass(frozen=True)
class ReviewVerdict:
    keep: bool
    topic: Topic
    reason: str | None
    note: str | None


def compact(text: str) -> str:
    # 띄어쓰기 · 문장부호를 뺀 비교용 — 검색광고 힌트도 이 꼴이면 받음
    return _NON_WORD.sub("", text).upper()


def accept_news_picks(
    pick: NewsKeywordPick, inputs: Sequence[NewsTopicInput], per_topic: int
) -> tuple[dict[Topic, list[str]], list[str]]:
    """주제마다 받아들인 키워드와 문제 목록. 제목에 없는 키워드 · 모르는 주제 · 겹침 · 개수 초과는 버린다."""
    titles = {item.topic: [compact(title) for title in item.titles] for item in inputs}
    accepted: dict[Topic, list[str]] = {item.topic: [] for item in inputs}
    seen: set[tuple[Topic, str]] = set()
    problems: list[str] = []
    for picked in pick.keywords:
        form = compact(picked.keyword)
        if picked.topic not in titles:
            problems.append(f"입력에 없는 주제: {picked.topic} ({picked.keyword})")
        elif not form:
            problems.append(f"빈 키워드: {picked.keyword!r}")
        elif not any(form in title for title in titles[picked.topic]):
            problems.append(f"제목에 없는 키워드 버림: {picked.keyword} ({picked.topic})")
        elif (picked.topic, form) in seen:
            problems.append(f"겹친 키워드 버림: {picked.keyword} ({picked.topic})")
        elif len(accepted[picked.topic]) >= per_topic:
            problems.append(f"주제당 {per_topic}개 초과 버림: {picked.keyword} ({picked.topic})")
        else:
            seen.add((picked.topic, form))
            accepted[picked.topic].append(picked.keyword)
    return accepted, problems


def apply_review(items: Sequence[ReviewItem], review: KeywordReview) -> tuple[dict[str, ReviewVerdict], list[str]]:
    """키워드마다 판정과 문제 목록. 판정이 빠진 키워드는 결과에 없다 (이번에는 검토 없이 진행)."""
    by_id = {item.id: item for item in items}
    problems: list[str] = []
    rejected: dict[str, RejectedKeyword] = {}
    for entry in review.reject:
        if entry.id not in by_id:
            problems.append(f"모르는 id 버림: {entry.id}")
        else:
            rejected[entry.id] = entry
    kept: set[str] = set()
    for item_id in review.keep:
        if item_id not in by_id:
            problems.append(f"모르는 id 버림: {item_id}")
        elif item_id in rejected:
            # 두 곳에 있으면 쓰지 않는 쪽 (주제 정책 「애매하면 쓰지 않는 쪽」)
            problems.append(f"keep · reject 둘 다: {item_id} → reject")
        else:
            kept.add(item_id)
    topics: dict[str, Topic] = {change.id: change.topic for change in review.topic_changes if change.id in kept}
    verdicts: dict[str, ReviewVerdict] = {}
    for item_id, item in by_id.items():
        if item_id in rejected:
            entry = rejected[item_id]
            verdicts[item.keyword] = ReviewVerdict(keep=False, topic=item.topic, reason=entry.reason, note=entry.note)
        elif item_id in kept:
            verdicts[item.keyword] = ReviewVerdict(
                keep=True, topic=topics.get(item_id, item.topic), reason=None, note=None
            )
    missing = len(by_id) - len(verdicts)
    if missing:
        problems.append(f"판정이 빠진 후보 {missing}개 — 이번에는 검토 없이 진행")
    return verdicts, problems


# ---------------------------------------------------------------- claude -p 호출


class ClaudeKeywordAgent:
    """`claude -p` 로 두 단계를 부르고, 호출마다 `agent_calls` 한 행과 실행 폴더의 원문을 남긴다."""

    def __init__(
        self,
        *,
        agent: AgentConfig,
        connection: sqlite3.Connection,
        run_id: int | None,
        run_log: RunLog,
        environ: Mapping[str, str],
        known_secrets: Sequence[str],
        now: Callable[[], datetime],
        runner: Runner = run_subprocess,
    ) -> None:
        self._agent = agent
        self._raw_dir = run_log.run_dir / "raw" / "agent"
        self._caller = AgentCaller(
            agent=agent,
            connection=connection,
            run_id=run_id,
            runs_dir=run_log.runs_dir,
            environ=environ,
            known_secrets=known_secrets,
            now=now,
            runner=runner,
        )

    def pick_news_keywords(self, inputs: Sequence[NewsTopicInput], *, per_topic: int, today: date) -> NewsKeywordPick:
        prompt = render_prompt(
            "news_keywords.md",
            today=today.isoformat(),
            per_topic=per_topic,
            topics_json=_json([asdict(item) for item in inputs]),
            topic_policy=topic_policy(),
        )
        output, _ = self._caller.call(
            STEP_NEWS_KEYWORDS, self._agent.steps.news_keywords, prompt, NewsKeywordPick, raw_dir=self._raw_dir
        )
        return output

    def review_keywords(self, items: Sequence[ReviewItem], *, today: date) -> tuple[KeywordReview, str]:
        prompt = render_prompt(
            "keyword_review.md",
            today=today.isoformat(),
            candidates_json=_json([asdict(item) for item in items]),
            reasons="\n".join(
                ["| 코드 | 뜻 |", "| --- | --- |", *(f"| `{code}` | {text} |" for code, text in REJECT_REASONS.items())]
            ),
            topic_policy=topic_policy(),
        )
        return self._caller.call(
            STEP_KEYWORD_REVIEW, self._agent.steps.keyword_review, prompt, KeywordReview, raw_dir=self._raw_dir
        )


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1)
