from collections.abc import Iterable, Sequence

SEARCHAD_MONTH_DAYS = 30


def trend_multiple(daily: Sequence[float], *, recent_days: int, base_days: int, cap: float) -> float | None:
    _check_window(daily, recent_days=recent_days, base_days=base_days)
    base_mean = sum(daily[:base_days]) / base_days
    recent_mean = sum(daily[base_days:]) / recent_days
    if base_mean == 0:
        return cap if recent_mean > 0 else None
    return min(recent_mean / base_mean, cap)


def search_increase(daily: Sequence[float], *, volume: int, recent_days: int, base_days: int) -> float | None:
    _check_window(daily, recent_days=recent_days, base_days=base_days)
    if volume < 0:
        raise ValueError(f"월간 검색수는 음수일 수 없습니다 (volume={volume})")
    window_mean = sum(daily) / len(daily)
    if window_mean == 0:
        return None
    estimates = [volume / SEARCHAD_MONTH_DAYS * value / window_mean for value in daily]
    return sum(estimates[base_days:]) - sum(estimates[:base_days]) * recent_days / base_days


def is_rising(
    *, reviewed: bool, increase: float | None, trend: float | None, increase_min: float, growth_min: float
) -> bool:
    if increase is None or trend is None:
        return False
    return reviewed and increase >= increase_min and trend >= 1 + growth_min


def exclusion_term(keyword: str, terms: Iterable[str]) -> str | None:
    compact = "".join(keyword.split())
    for term in terms:
        compact_term = "".join(term.split())
        if compact_term and compact_term in compact:
            return term
    return None


def _check_window(daily: Sequence[float], *, recent_days: int, base_days: int) -> None:
    if recent_days < 1 or base_days < 1:
        raise ValueError(f"기간은 1일 이상이어야 합니다 (recent_days={recent_days}, base_days={base_days})")
    if len(daily) != recent_days + base_days:
        raise ValueError(f"일별 값은 {recent_days + base_days}개여야 합니다 (받은 {len(daily)}개)")
