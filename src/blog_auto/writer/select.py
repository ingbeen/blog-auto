import json
import re
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from typing import Any, get_args

from blog_auto.collector.scoring import exclusion_term
from blog_auto.config import FormatConfig, Topic, as_topic
from blog_auto.db.keywords import STATUS_NEW, TrendRow, find_keyword_id, query_trends
from blog_auto.db.posts import RecentPost
from blog_auto.models import SelectedTopic, SelectResult
from blog_auto.season.board import ORIGIN_LABELS, SeasonBoard, SeasonLine
from blog_auto.season.events import MONEY_KINDS
from blog_auto.season.volume import MEASURABLE_MIN
from blog_auto.text import compact

STEP_SELECT = "SELECT"
MANUAL_CANDIDATE_ID = "c1"
SEASON_ID_PREFIX = "s"
SELECT_REJECT_REASONS: Mapping[str, str] = {
    "policy": "주제 정책에 맞지 않음",
    "recent_duplicate": "최근 내 글과 같은 제도 · 지표 · 검색 의도",
    "similar_to_selected": "이번에 고른 다른 후보와 같은 지표 · 비슷한 키워드",
    "hard_to_verify": "공식 출처로 확인하기 어려움",
    "weak_season": "시즌 글감으로 약함 — 찾는 사람이 적은 지역 · 소규모 행사나 기념일",
}
TOPICS: tuple[Topic, ...] = get_args(Topic)
SEASON_KEYWORD = re.compile(r"[0-9A-Za-z가-힣]+(?: [0-9A-Za-z가-힣]+)*")
SEASON_KEYWORD_CHARS_MAX = 30
THEME_DOT = re.compile(r"\s*·\s*")
_NOT_KEYWORD_CHARS = re.compile(r"[^0-9A-Za-z가-힣]+")


@dataclass(frozen=True)
class SeasonInfo:
    signature: str
    kind: Topic
    start: date
    end: date
    deadline: date
    urgent: bool
    late: bool
    detail: str
    origin: str
    keyword: str | None
    search_term: str | None
    volume: int | None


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
    season: SeasonInfo | None = None
    evergreen: bool = False


@dataclass(frozen=True)
class Pick:
    candidate: Candidate
    format: Topic
    search_intent: str
    reason: str
    theme: str | None = None


def candidate_pool(
    connection: sqlite3.Connection,
    *,
    topics: Sequence[Topic],
    per_topic: int,
    today: date,
    days: int,
    evergreen_topics: Collection[Topic],
    skip_terms: Sequence[str],
) -> list[Candidate]:
    since = (today - timedelta(days=days - 1)).isoformat()
    rows = [
        row
        for topic in topics
        for row in query_trends(connection, since=since, topic=topic.upper(), status=STATUS_NEW, limit=per_topic)
    ]
    pooled = {row.keyword_id for row in rows}
    evergreen = [
        row
        for topic in topics
        if topic in evergreen_topics
        for row in _evergreen_rows(
            connection, topic, since=since, pooled=pooled, skip_terms=skip_terms, limit=per_topic
        )
    ]
    return [_candidate(f"c{number}", row) for number, row in enumerate(rows, start=1)] + [
        replace(_candidate(f"c{number}", row), evergreen=True)
        for number, row in enumerate(evergreen, start=len(rows) + 1)
    ]


def _evergreen_rows(
    connection: sqlite3.Connection,
    topic: Topic,
    *,
    since: str,
    pooled: Collection[int],
    skip_terms: Sequence[str],
    limit: int,
) -> list[TrendRow]:
    rows = query_trends(connection, since=since, topic=topic.upper(), status=STATUS_NEW, limit=None, order="volume")
    kept = [
        row
        for row in rows
        if not row.rising and row.keyword_id not in pooled and exclusion_term(row.keyword, skip_terms) is None
    ]
    return kept[:limit]


def season_pool(board: SeasonBoard, *, window_max: int, season_max: int, money_max: int) -> list[Candidate]:
    lines = [line for line in board.lines if (money_max if _is_money(line.row.event.kind) else season_max) > 0]
    urgent = [line for line in lines if line.state == "urgent"]
    taken = {True: 0, False: 0}
    window: list[SeasonLine] = []
    for line in lines:
        money = _is_money(line.row.event.kind)
        if line.state == "window" and taken[money] < window_max:
            window.append(line)
            taken[money] += 1
    return [
        _season_candidate(f"{SEASON_ID_PREFIX}{number}", line)
        for number, line in enumerate([*urgent, *window], start=1)
    ]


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
    themes: Mapping[Topic, Sequence[str]],
    fixed_format: Topic | None,
    choosable: Sequence[Topic],
    season_max: int,
    money_max: int,
) -> dict[str, Any]:
    listed: list[Topic] = list(choosable)
    for candidate in candidates:
        if candidate.season is not None and candidate.season.kind not in listed:
            listed.append(candidate.season.kind)
    seasons = [candidate.season for candidate in candidates if candidate.season is not None]
    return {
        "today": today.isoformat(),
        "count": count,
        "season_max": season_max if any(not _is_money(season.kind) for season in seasons) else 0,
        "money_max": money_max if any(_is_money(season.kind) for season in seasons) else 0,
        "money_kinds": " · ".join(f"`{kind}`" for kind in TOPICS if kind in MONEY_KINDS),
        "keyword_chars_max": SEASON_KEYWORD_CHARS_MAX,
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
        "formats": "\n".join(f"- {topic}: {formats[topic].description}" for topic in listed),
        "themes": "\n".join(
            f"- {topic}: {json.dumps(list(themes[topic]), ensure_ascii=False)}" for topic in listed if themes[topic]
        ),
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
    season_max: int,
    money_max: int,
    themes: Mapping[Topic, Sequence[str]],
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
        if candidate.season is not None:
            money = _is_money(candidate.season.kind)
            cap = money_max if money else season_max
            if sum(_season_group(pick.candidate) == money for pick in picks) >= cap:
                what = "재테크 · 정책 일정" if money else "시즌"
                problems.append(f"{what} 글 상한 {cap}편 초과 버림: {entry.id} {candidate.keyword}")
                continue
            keyword, problem = _season_keyword(entry, candidate.keyword, candidate.season)
            if problem is not None:
                problems.append(problem)
            if keyword is None:
                continue
            candidate = replace(candidate, keyword=keyword)
        similar = next((pick for pick in picks if _similar(pick.candidate.keyword, candidate.keyword)), None)
        if similar is not None:
            problems.append(f"비슷한 키워드 버림: {candidate.keyword} (이미 고른 {similar.candidate.keyword})")
            continue
        if len(picks) >= count:
            problems.append(f"{count}개 초과 버림: {entry.id} {candidate.keyword}")
            continue
        fmt = entry.format
        if candidate.season is not None:
            if fmt != candidate.season.kind:
                problems.append(f"시즌 후보는 일정의 형식으로: {candidate.keyword} {fmt} → {candidate.season.kind}")
            fmt = candidate.season.kind
        elif fixed_format is not None and fmt != fixed_format:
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
        theme, problem = _theme(entry.theme, fmt, candidate.keyword, themes[fmt])
        if problem is not None:
            problems.append(problem)
        picks.append(Pick(candidate, fmt, entry.search_intent.strip(), entry.reason, theme))
    return picks, problems


def _theme(given: str | None, fmt: Topic, keyword: str, allowed: Sequence[str]) -> tuple[str | None, str | None]:
    chosen = None if given is None else THEME_DOT.sub("·", given.strip())
    shown = "(없음)" if chosen is None else f"「{chosen}」"
    if not allowed:
        return None, None if chosen is None else f"글 주제를 고르지 않는 형식이라 버림: {keyword} {fmt} {shown}"
    if chosen in allowed:
        return chosen, None
    return allowed[0], f"글 주제가 {fmt} 목록 밖이라 첫째로: {keyword} {shown} → 「{allowed[0]}」"


def _is_money(kind: Topic) -> bool:
    return kind in MONEY_KINDS


def _season_group(candidate: Candidate) -> bool | None:
    return None if candidate.season is None else _is_money(candidate.season.kind)


def _similar(left: str, right: str) -> bool:
    a, b = compact(left), compact(right)
    return bool(a) and bool(b) and (a in b or b in a)


def _season_keyword(entry: SelectedTopic, name: str, season: SeasonInfo) -> tuple[str | None, str | None]:
    given = " ".join((entry.keyword or "").split())
    if season.keyword is not None:
        changed = given and given != season.keyword
        return season.keyword, f"손 표 키워드로 바꿈: 「{given}」 → 「{season.keyword}」" if changed else None
    if SEASON_KEYWORD.fullmatch(given) and len(given) <= SEASON_KEYWORD_CHARS_MAX:
        return given, None
    fallback = " ".join(_NOT_KEYWORD_CHARS.sub(" ", name).split())
    if not fallback or len(fallback) > SEASON_KEYWORD_CHARS_MAX:
        return None, f"시즌 키워드를 만들 수 없어 버림: {entry.id} {name} (받은 키워드 「{given}」)"
    return fallback, f"시즌 키워드 꼴이 아니라 일정 이름으로: 「{given}」 → 「{fallback}」"


def _season_candidate(candidate_id: str, line: SeasonLine) -> Candidate:
    event = line.row.event
    judged = _judged(line)
    info = SeasonInfo(
        signature=line.signature,
        kind=event.kind,
        start=event.start,
        end=event.end,
        deadline=line.deadline,
        urgent=line.state == "urgent",
        late=line.row.late,
        detail=event.detail,
        origin=ORIGIN_LABELS[line.origin],
        keyword=line.keyword,
        search_term=None if judged is None else judged[0],
        volume=None if judged is None else judged[1],
    )
    return Candidate(candidate_id, None, event.name, event.kind, None, None, None, False, season=info)


def _judged(line: SeasonLine) -> tuple[str | None, int] | None:
    measure = line.measure
    if measure is None or measure.terms is None or measure.score is None or measure.score < MEASURABLE_MIN:
        return None
    return measure.term, measure.score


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
    season = candidate.season
    if season is not None:
        return {
            "id": candidate.id,
            "keyword": candidate.keyword,
            "season": {
                "kind": season.kind,
                "start": season.start.isoformat(),
                "end": season.end.isoformat(),
                "deadline": season.deadline.isoformat(),
                "urgent": season.urgent,
                "late": season.late,
                "detail": season.detail,
                "origin": season.origin,
                "keyword": season.keyword,
                "search_term": season.search_term,
                "volume": season.volume,
            },
        }
    view = asdict(candidate)
    del view["keyword_id"]
    del view["season"]
    trend = view.pop("trend_multiple")
    view["growth"] = None if trend is None else f"{round((trend - 1) * 100):+}%"
    view["search_increase"] = None if candidate.search_increase is None else round(candidate.search_increase)
    return view


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1)
