import json
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any, get_args

from blog_auto.config import FormatConfig, Topic, as_topic
from blog_auto.db.keywords import STATUS_NEW, TrendRow, find_keyword_id, query_trends
from blog_auto.db.posts import RecentPost
from blog_auto.models import SelectResult
from blog_auto.text import compact

STEP_SELECT = "SELECT"
MANUAL_CANDIDATE_ID = "c1"
SELECT_REJECT_REASONS: Mapping[str, str] = {
    "policy": "주제 정책에 맞지 않음",
    "recent_duplicate": "최근 내 글과 같은 제도 · 지표 · 검색 의도",
    "similar_to_selected": "이번에 고른 다른 후보와 같은 지표 · 비슷한 키워드",
    "hard_to_verify": "공식 출처로 확인하기 어려움",
}
TOPICS: tuple[Topic, ...] = get_args(Topic)


@dataclass(frozen=True)
class Candidate:
    id: str
    keyword_id: int | None
    keyword: str
    topic: Topic | None
    monthly_volume: int | None
    trend_multiple: float | None
    search_increase: float | None
    rising: bool


@dataclass(frozen=True)
class Pick:
    candidate: Candidate
    format: Topic
    search_intent: str
    reason: str


def candidate_pool(
    connection: sqlite3.Connection, *, topics: Sequence[Topic], per_topic: int, today: date, days: int
) -> list[Candidate]:
    since = (today - timedelta(days=days - 1)).isoformat()
    rows = [
        row
        for topic in topics
        for row in query_trends(connection, since=since, topic=topic.upper(), status=STATUS_NEW, limit=per_topic)
    ]
    return [_candidate(f"c{number}", row) for number, row in enumerate(rows, start=1)]


def manual_candidate(connection: sqlite3.Connection, keyword: str, topic: Topic | None) -> Candidate:
    rows = query_trends(connection, since="0000-00-00", topic=None, status=None, limit=1, keyword=keyword)
    if rows:
        return _candidate(MANUAL_CANDIDATE_ID, rows[0])
    return Candidate(MANUAL_CANDIDATE_ID, find_keyword_id(connection, keyword), keyword, topic, None, None, None, False)


def select_variables(
    candidates: Sequence[Candidate],
    *,
    count: int,
    today: date,
    recent: Sequence[RecentPost],
    topic_policy: str,
    formats: Mapping[Topic, FormatConfig],
    fixed_format: Topic | None,
    choosable: Sequence[Topic],
) -> dict[str, Any]:
    return {
        "today": today.isoformat(),
        "count": count,
        "candidates_json": _json([_candidate_view(candidate) for candidate in candidates]),
        "recent_posts_json": _json(
            [
                {
                    "title": post.title,
                    "keyword": post.keyword,
                    "format": post.format,
                    "search_intent": post.search_intent,
                    "created_at": post.created_at,
                }
                for post in recent
            ]
        ),
        "topic_policy": topic_policy,
        "formats": "\n".join(f"- {topic}: {formats[topic].description}" for topic in choosable),
        "format_rule": ""
        if fixed_format is None
        else f"형식은 `{fixed_format}` 로 정해져 있다 — 모든 선택에 이 형식을 쓴다",
        "reasons": "\n".join(
            [
                "| 코드 | 뜻 |",
                "| --- | --- |",
                *(f"| `{code}` | {text} |" for code, text in SELECT_REJECT_REASONS.items()),
            ]
        ),
    }


def accept_selection(
    result: SelectResult,
    candidates: Sequence[Candidate],
    *,
    count: int,
    fixed_format: Topic | None,
    choosable: Collection[Topic],
) -> tuple[list[Pick], list[str]]:
    by_id = {candidate.id: candidate for candidate in candidates}
    problems: list[str] = []
    rejected: set[str] = set()
    for entry in result.rejected:
        if entry.id not in by_id:
            problems.append(f"모르는 id 버림(제외): {entry.id}")
        else:
            rejected.add(entry.id)
    picks: list[Pick] = []
    for entry in result.selected:
        candidate = by_id.get(entry.id)
        if candidate is None:
            problems.append(f"모르는 id 버림: {entry.id}")
            continue
        if entry.id in rejected:
            problems.append(f"선정 · 제외 둘 다: {entry.id} {candidate.keyword} → 제외")
            continue
        if any(pick.candidate.id == entry.id for pick in picks):
            problems.append(f"같은 후보를 두 번 고름: {entry.id} {candidate.keyword}")
            continue
        similar = next((pick for pick in picks if _similar(pick.candidate.keyword, candidate.keyword)), None)
        if similar is not None:
            problems.append(f"비슷한 키워드 버림: {candidate.keyword} (이미 고른 {similar.candidate.keyword})")
            continue
        if len(picks) >= count:
            problems.append(f"{count}개 초과 버림: {entry.id} {candidate.keyword}")
            continue
        fmt = entry.format
        if fixed_format is not None and fmt != fixed_format:
            problems.append(f"정해진 형식과 다름: {candidate.keyword} {fmt} → {fixed_format}")
            fmt = fixed_format
        elif fmt not in choosable:
            if candidate.topic is None or candidate.topic not in choosable:
                raise RuntimeError(
                    f"내부 불변조건 위반: 고를 수 있는 형식 {sorted(choosable)} 밖의 후보 주제 "
                    f"({candidate.keyword} {candidate.topic})"
                )
            problems.append(f"고를 수 없는 형식: {candidate.keyword} {fmt} → {candidate.topic}")
            fmt = candidate.topic
        picks.append(Pick(candidate, fmt, entry.search_intent.strip(), entry.reason))
    return picks, problems


def _similar(left: str, right: str) -> bool:
    a, b = compact(left), compact(right)
    return bool(a) and bool(b) and (a in b or b in a)


def _candidate(candidate_id: str, row: TrendRow) -> Candidate:
    volumes = [value for value in (row.monthly_pc, row.monthly_mobile) if value is not None]
    return Candidate(
        id=candidate_id,
        keyword_id=row.keyword_id,
        keyword=row.keyword,
        topic=as_topic(row.topic),
        monthly_volume=sum(volumes) if volumes else None,
        trend_multiple=row.trend_multiple,
        search_increase=row.search_increase,
        rising=bool(row.rising),
    )


def _candidate_view(candidate: Candidate) -> dict[str, Any]:
    view = asdict(candidate)
    del view["keyword_id"]
    trend = view.pop("trend_multiple")
    view["growth"] = None if trend is None else f"{round((trend - 1) * 100):+}%"
    view["search_increase"] = None if candidate.search_increase is None else round(candidate.search_increase)
    return view


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1)
