import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, timedelta

from blog_auto.season.events import SeasonKind
from blog_auto.text import compact

YEAR_OR_EDITION = re.compile(r"20\d\d|제?\d+회")
YEAR = re.compile(r"20\d\d")
TERM_CHARS_MIN = 2
RECENT_DAYS = 30
LAST_YEAR_BEFORE_DAYS = 22
LAST_YEAR_AFTER_DAYS = 7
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


def series_start(starts: Iterable[date]) -> date:
    return min(_year_back(start) for start in starts) - timedelta(days=LAST_YEAR_BEFORE_DAYS)


def last_year_estimate(volume: int, series: Mapping[date, float], *, start: date, last_day: date) -> int | None:
    if volume < MEASURABLE_MIN:
        return None
    recent = sum(series.get(last_day - timedelta(days=offset), 0.0) for offset in range(RECENT_DAYS))
    if recent <= 0:
        return None
    first = _year_back(start) - timedelta(days=LAST_YEAR_BEFORE_DAYS)
    window = [first + timedelta(days=offset) for offset in range(LAST_YEAR_BEFORE_DAYS + LAST_YEAR_AFTER_DAYS + 1)]
    past = sum(series.get(day, 0.0) for day in window if day <= last_day)
    return round(volume * past / recent)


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


def _year_back(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:
        return day.replace(year=day.year - 1, day=day.day - 1)
