"""검색량 증가율 · 점수 · 제외 키워드 (DESIGN §7.1, D77 · D79)."""

import math
from collections.abc import Iterable, Sequence


def trend_multiple(daily: Sequence[float], *, recent_days: int, base_days: int, cap: float) -> float | None:
    """오래된 날 → 최근 날 순서의 일별 비율에서 「최근 평균 / 앞 기간 평균」, `cap` 으로 자름.

    앞 기간이 0 이고 최근만 있으면 막 생긴 키워드라 `cap`. 둘 다 0 이면 잴 수 없어 None.
    """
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
    # 검색량이 줄어도 깎지는 않음 — 잴 수 없으면 1
    return max(trend if trend is not None else 1.0, 1.0)


def doc_count_priority(volume: int, trend: float | None) -> float:
    """문서 수를 조회할 후보 순서 — 크기가 중간이어도 빠르게 오르면 앞으로 (D79)."""
    return volume * boost(trend)


def score(volume: int, doc_count: int, trend: float | None, *, volume_per_doc_cap: float) -> float:
    """`log1p(volume) × min(volume / (doc_count + 1), cap) × max(trend, 1)` (DESIGN §7.1 초기식)."""
    if volume < 0 or doc_count < 0:
        raise ValueError(f"월간 검색수 · 블로그 문서 수는 음수일 수 없습니다 (volume={volume}, doc_count={doc_count})")
    return math.log1p(volume) * min(volume / (doc_count + 1), volume_per_doc_cap) * boost(trend)


def exclusion_term(keyword: str, terms: Iterable[str]) -> str | None:
    """걸린 제외 키워드. 검색광고 키워드에는 공백이 없어 양쪽 공백을 빼고 비교한다 (「종목 추천」 → 「종목추천」)."""
    compact = "".join(keyword.split())
    for term in terms:
        compact_term = "".join(term.split())
        if compact_term and compact_term in compact:
            return term
    return None
