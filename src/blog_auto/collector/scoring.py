import math
from collections.abc import Iterable, Sequence


def trend_multiple(daily: Sequence[float], *, recent_days: int, base_days: int, cap: float) -> float | None:
    if recent_days < 1 or base_days < 1:
        raise ValueError(f"기간은 1일 이상이어야 합니다 (recent_days={recent_days}, base_days={base_days})")
    if len(daily) != recent_days + base_days:
        raise ValueError(f"일별 값은 {recent_days + base_days}개여야 합니다 (받은 {len(daily)}개)")
    base_mean = sum(daily[:base_days]) / base_days
    recent_mean = sum(daily[base_days:]) / recent_days
    if base_mean == 0:
        return cap if recent_mean > 0 else None
    return min(recent_mean / base_mean, cap)


def boost(trend: float | None) -> float:
    return max(trend if trend is not None else 1.0, 1.0)


def doc_count_priority(volume: int, trend: float | None) -> float:
    return volume * boost(trend)


def score(volume: int, doc_count: int, trend: float | None, *, volume_per_doc_cap: float) -> float:
    if volume < 0 or doc_count < 0:
        raise ValueError(f"월간 검색수 · 블로그 문서 수는 음수일 수 없습니다 (volume={volume}, doc_count={doc_count})")
    return math.log1p(volume) * min(volume / (doc_count + 1), volume_per_doc_cap) * boost(trend)


def exclusion_term(keyword: str, terms: Iterable[str]) -> str | None:
    compact = "".join(keyword.split())
    for term in terms:
        compact_term = "".join(term.split())
        if compact_term and compact_term in compact:
            return term
    return None
