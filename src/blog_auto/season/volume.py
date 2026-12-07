import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import date, timedelta

from blog_auto.season.events import SeasonEvent, SeasonKind
from blog_auto.season.special_days import holiday_names, names_a_day
from blog_auto.text import compact

YEAR_OR_EDITION = re.compile(r"20\d\d|제?\d+회")
YEAR = re.compile(r"20\d\d")
TERM_CHARS_MIN = 2
RECENT_DAYS = 30
LAST_YEAR_BEFORE_DAYS = 22
LAST_YEAR_AFTER_DAYS = 7
RISE_AVERAGE_DAYS = 7
SAME_HOLIDAY_DAYS = 31
MEASURABLE_MIN = 10
CURRENT_ONLY_KINDS: frozenset[SeasonKind] = frozenset({"release"})


def search_terms(
    name: str,
    *,
    keyword: str | None,
    suggested: Sequence[str],
    common_name: bool,
    strip_words: Sequence[str],
) -> list[str]:
    named = [] if common_name else [name, _without(name, lambda token: bool(YEAR_OR_EDITION.fullmatch(token)))]
    manual = [] if keyword is None else [_without(keyword, lambda token: token in strip_words)]
    terms = [compact(text) for text in (*named, *manual, *suggested)]
    return list(dict.fromkeys(term for term in terms if len(term) >= TERM_CHARS_MIN))


def last_year_term(term: str) -> str:
    return YEAR.sub(lambda match: str(int(match.group()) - 1), term)


def best_term(terms: Sequence[str], volumes: Mapping[str, int]) -> tuple[str, int] | None:
    measured = [(term, volumes[term]) for term in terms if term in volumes]
    return max(measured, key=lambda pair: pair[1], default=None)


def last_year_start(event: SeasonEvent, special_days: Collection[tuple[date, str]]) -> date | None:
    if event.kind != "holiday":
        return year_back(event.start)
    found = {
        anchor
        for name in holiday_names(event.name)
        if names_a_day(name) and (anchor := _holiday_last_year(event, name, special_days)) is not None
    }
    return found.pop() if len(found) == 1 else None


def _holiday_last_year(event: SeasonEvent, name: str, special_days: Collection[tuple[date, str]]) -> date | None:
    days = {day for day, day_name in special_days if day_name == name}
    this_year = [day for day in days if event.start <= day <= event.end]
    if not this_year:
        return None
    target = year_back(min(this_year))
    near = [past for past in days if abs((past - target).days) <= SAME_HOLIDAY_DAYS]
    if not near:
        return None
    nearest = min(near, key=lambda past: abs((past - target).days))
    return event.start - (_run_first(min(this_year), days) - _run_first(nearest, days))


def _run_first(day: date, days: Collection[date]) -> date:
    while day - timedelta(days=1) in days:
        day -= timedelta(days=1)
    return day


def series_start(last_year_starts: Iterable[date], *, lookback_days: int) -> date:
    before = max(LAST_YEAR_BEFORE_DAYS, lookback_days + RISE_AVERAGE_DAYS - 1)
    return min(last_year_starts) - timedelta(days=before)


def last_year_estimate(
    volume: int, series: Mapping[date, float], *, last_year_start: date, last_day: date
) -> int | None:
    if volume < MEASURABLE_MIN:
        return None
    recent = sum(series.get(last_day - timedelta(days=offset), 0.0) for offset in range(RECENT_DAYS))
    if recent <= 0:
        return None
    first = last_year_start - timedelta(days=LAST_YEAR_BEFORE_DAYS)
    window = [first + timedelta(days=offset) for offset in range(LAST_YEAR_BEFORE_DAYS + LAST_YEAR_AFTER_DAYS + 1)]
    past = sum(series.get(day, 0.0) for day in window if day <= last_day)
    return round(volume * past / recent)


def rise_lead_days(
    series: Mapping[date, float], *, last_year_start: date, lookback_days: int, peak_ratio: float
) -> int | None:
    if lookback_days < 1:
        raise ValueError(f"검색이 오르기 시작한 날을 찾을 일수는 1 이상이어야 합니다 (받은 {lookback_days})")
    if not 0 < peak_ratio <= 1:
        raise ValueError(f"검색이 오르기 시작한 날의 정점 대비 비율은 0 초과 1 이하여야 합니다 (받은 {peak_ratio})")
    first = last_year_start - timedelta(days=lookback_days)
    days = [first + timedelta(days=offset) for offset in range(lookback_days + LAST_YEAR_AFTER_DAYS + 1)]
    averages = [
        sum(series.get(day - timedelta(days=back), 0.0) for back in range(RISE_AVERAGE_DAYS)) / RISE_AVERAGE_DAYS
        for day in days
    ]
    peak = max(averages)
    if peak <= 0:
        return None
    rise = next(day for day, average in zip(days, averages, strict=True) if average >= peak * peak_ratio)
    if rise == first:
        return None
    return (last_year_start - rise).days


def score_of(kind: SeasonKind, current: int | None, last_year: int | None) -> int | None:
    if current is None:
        return None
    if kind in CURRENT_ONLY_KINDS or last_year is None:
        return current
    return max(current, last_year)


def is_weak(score: int | None, *, volume_min: int) -> bool:
    return score is not None and MEASURABLE_MIN <= score < volume_min


def _without(text: str, drop: Callable[[str], bool]) -> str:
    return " ".join(token for token in text.split() if not drop(token))


def year_back(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:
        return day.replace(year=day.year - 1, day=day.day - 1)
