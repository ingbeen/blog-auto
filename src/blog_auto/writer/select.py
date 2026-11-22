"""선정 — 후보에 id 를 붙여 AI 에 넘기고, 응답을 id 로 다시 검사한다 (DESIGN §7.2, D95).

후보 풀은 주제마다 점수 상위다 — 전체 점수순이면 한 주제(2026-11-18 수집에서는 환율 계열)가 풀을 독차지해
「형식이 몰리지 않게」를 지킬 수 없다 (사용자 결정 2026-11-18).
"""

import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any, get_args

from blog_auto.collector.ai import compact
from blog_auto.config import Topic
from blog_auto.db.keywords import STATUS_NEW, TrendRow, find_keyword_id, query_trends
from blog_auto.db.posts import RecentPost
from blog_auto.models import SelectResult

STEP_SELECT = "SELECT"
MANUAL_CANDIDATE_ID = "c1"
# 프롬프트의 사유 표 — 코드는 SelectRejectReason 과 같아야 함
SELECT_REJECT_REASONS: Mapping[str, str] = {
    "policy": "주제 정책에 맞지 않음",
    "recent_duplicate": "최근 내 글과 같은 제도 · 지표 · 검색 의도",
    "similar_to_selected": "이번에 고른 다른 후보와 같은 지표 · 비슷한 키워드",
    "hard_to_verify": "공식 출처로 확인하기 어려움",
}
FORMAT_DESCRIPTIONS: Mapping[Topic, str] = {
    "policy": "정책 · 지원 제도 — 신청 · 자격 · 기한이 핵심",
    "economy": "경제 지표 · 발표 해설 — 숫자 발표와 그 뜻이 핵심",
    "finance": "재테크 제도 · 상품 유형 — 고르고 비교하는 기준이 핵심 (고지문 필수)",
}
TOPICS: tuple[Topic, ...] = get_args(Topic)


@dataclass(frozen=True)
class Candidate:
    id: str
    keyword_id: int | None  # None = DB 에 없는 수동 키워드 (선정 뒤에 넣음)
    keyword: str
    topic: Topic | None  # None = 형식 없이 받은 처음 보는 수동 키워드 (선정이 정함)
    monthly_volume: int | None  # PC + 모바일. None = 둘 다 '< 10' 이거나 모름
    doc_count: int | None
    trend_multiple: float | None
    score: float | None


@dataclass(frozen=True)
class Pick:
    candidate: Candidate
    format: Topic
    search_intent: str
    reason: str


def candidate_pool(
    connection: sqlite3.Connection, *, topics: Sequence[Topic], per_topic: int, today: date, days: int
) -> list[Candidate]:
    """주제마다 NEW 후보를 점수순으로 per_topic 개씩. id 는 c1, c2 … (주제 순서대로)."""
    since = (today - timedelta(days=days - 1)).isoformat()
    rows = [
        row
        for topic in topics
        for row in query_trends(connection, since=since, topic=topic.upper(), status=STATUS_NEW, limit=per_topic)
    ]
    return [_candidate(f"c{number}", row) for number, row in enumerate(rows, start=1)]


def manual_candidate(connection: sqlite3.Connection, keyword: str, topic: Topic | None) -> Candidate:
    """`--keyword` 하나 — DB 에 있으면 가장 최근 지표를 같이 보여 준다."""
    rows = query_trends(connection, since="0000-00-00", topic=None, status=None, limit=1, keyword=keyword)
    if rows:
        return _candidate(MANUAL_CANDIDATE_ID, rows[0])
    return Candidate(MANUAL_CANDIDATE_ID, find_keyword_id(connection, keyword), keyword, topic, None, None, None, None)


def select_variables(
    candidates: Sequence[Candidate],
    *,
    count: int,
    today: date,
    recent: Sequence[RecentPost],
    topic_policy: str,
    fixed_format: Topic | None,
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
        "formats": "\n".join(f"- {topic}: {FORMAT_DESCRIPTIONS[topic]}" for topic in TOPICS),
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
    result: SelectResult, candidates: Sequence[Candidate], *, count: int, fixed_format: Topic | None
) -> tuple[list[Pick], list[str]]:
    """받아들인 선정과 문제 목록. 모르는 id · 제외와 겹침 · 같은 후보 두 번 · 비슷한 키워드 · 개수 초과는 버린다."""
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
            # 두 곳에 있으면 쓰지 않는 쪽 (주제 정책 「애매하면 쓰지 않는 쪽」)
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
        picks.append(Pick(candidate, fmt, entry.search_intent.strip(), entry.reason))
    return picks, problems


def _similar(left: str, right: str) -> bool:
    # 띄어쓰기 · 문장부호를 빼고 한쪽이 다른 쪽을 품으면 같은 지표로 봄 (「환율」 · 「엔화환율」)
    a, b = compact(left), compact(right)
    return bool(a) and bool(b) and (a in b or b in a)


def _topic(value: str) -> Topic:
    for topic in TOPICS:
        if topic == value.lower():
            return topic
    raise RuntimeError(f"내부 불변조건 위반: keywords.TOPIC 이 모르는 값 ({value})")


def _candidate(candidate_id: str, row: TrendRow) -> Candidate:
    volumes = [value for value in (row.monthly_pc, row.monthly_mobile) if value is not None]
    return Candidate(
        id=candidate_id,
        keyword_id=row.keyword_id,
        keyword=row.keyword,
        topic=_topic(row.topic),
        monthly_volume=sum(volumes) if volumes else None,
        doc_count=row.doc_count,
        trend_multiple=row.trend_multiple,
        score=row.score,
    )


def _candidate_view(candidate: Candidate) -> dict[str, Any]:
    view = asdict(candidate)
    del view["keyword_id"]
    trend = view.pop("trend_multiple")
    # 사람이 읽는 꼴 — 배수 1.24 는 검색량 증가율 +24%
    view["growth"] = None if trend is None else f"{(trend - 1) * 100:+.0f}%"
    view["score"] = None if candidate.score is None else round(candidate.score, 2)
    return view


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1)
