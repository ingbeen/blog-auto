from datetime import date, timedelta

import pytest

from blog_auto.season.events import SeasonKind
from blog_auto.season.volume import (
    best_term,
    is_weak,
    last_year_estimate,
    last_year_term,
    score_of,
    search_terms,
    series_start,
)

STRIP = ("개봉일", "공개일", "방송일")
LAST_DAY = date(2026, 12, 5)


def _terms(
    name: str, *, keyword: str | None = None, suggested: tuple[str, ...] = (), common_name: bool = False
) -> list[str]:
    return search_terms(name, keyword=keyword, suggested=suggested, common_name=common_name, strip_words=STRIP)


def test_year_and_edition_words_are_dropped_from_the_name_but_the_full_name_is_measured_too() -> None:
    assert _terms("제3회 익산 크리스마스 마켓") == ["제3회익산크리스마스마켓", "익산크리스마스마켓"]


def test_a_year_inside_the_name_is_dropped_wherever_it_stands() -> None:
    assert _terms("문구전 2026 겨울") == ["문구전2026겨울", "문구전겨울"]


def test_release_date_words_are_dropped_from_the_manual_keyword() -> None:
    assert _terms("듄: 파트 3", keyword="듄 파트 3 개봉일") == ["듄파트3"]


def test_suggested_terms_are_measured_after_the_name_in_their_order() -> None:
    assert _terms("기독탄신일 연휴", suggested=("크리스마스 연휴", "크리스마스")) == [
        "기독탄신일연휴",
        "크리스마스연휴",
        "크리스마스",
    ]


def test_a_common_name_is_measured_only_through_the_other_terms() -> None:
    assert _terms("청어", suggested=("청어 영화",), common_name=True) == ["청어영화"]


def test_a_common_name_keeps_the_manual_keyword() -> None:
    assert _terms("현혹", keyword="현혹 개봉일", common_name=True) == ["현혹"]


def test_terms_shorter_than_two_characters_are_not_measured() -> None:
    assert _terms("동", suggested=("동지",)) == ["동지"]


def test_a_year_moves_back_one_year_for_last_year_and_other_terms_stay() -> None:
    assert (last_year_term("2027공휴일"), last_year_term("화천산천어축제")) == ("2026공휴일", "화천산천어축제")


def test_the_best_term_is_the_largest_measured_volume_and_the_first_on_a_tie() -> None:
    volumes = {"듄파트3개봉일": 2400, "듄파트3": 190600, "듄3": 190600}

    assert best_term(["미측정", "듄파트3개봉일", "듄파트3", "듄3"], volumes) == ("듄파트3", 190600)


def test_no_best_term_when_none_was_measured() -> None:
    assert best_term(["미측정"], {}) is None


def _flat(start: date, end: date, ratio: float) -> dict[date, float]:
    return {start + timedelta(days=offset): ratio for offset in range((end - start).days + 1)}


def test_last_year_estimate_scales_the_volume_by_last_years_window_over_the_recent_thirty_days() -> None:
    start = date(2026, 12, 31)
    series = {**_flat(date(2025, 12, 9), date(2026, 1, 7), 10.0), **_flat(date(2026, 11, 6), LAST_DAY, 1.0)}

    assert last_year_estimate(2730, series, start=start, last_day=LAST_DAY) == 27300


def test_last_years_window_is_twenty_two_days_before_to_seven_days_after_the_start() -> None:
    start = date(2026, 12, 31)
    inside = {date(2025, 12, 9): 30.0, date(2026, 1, 7): 30.0}
    outside = {date(2025, 12, 8): 1000.0, date(2026, 1, 8): 1000.0}
    recent = _flat(date(2026, 11, 6), LAST_DAY, 1.0)

    assert last_year_estimate(300, {**inside, **outside, **recent}, start=start, last_day=LAST_DAY) == 600


def test_no_last_year_estimate_without_recent_searches_to_scale_by() -> None:
    series = _flat(date(2025, 12, 9), date(2026, 1, 7), 10.0)

    assert last_year_estimate(2730, series, start=date(2026, 12, 31), last_day=LAST_DAY) is None


def test_no_last_year_estimate_below_the_measurable_volume() -> None:
    series = {**_flat(date(2025, 12, 9), date(2026, 1, 7), 10.0), **_flat(date(2026, 11, 6), LAST_DAY, 1.0)}

    assert last_year_estimate(9, series, start=date(2026, 12, 31), last_day=LAST_DAY) is None


def test_a_leap_day_start_compares_with_the_last_day_of_february_last_year() -> None:
    series = {**_flat(date(2027, 2, 6), date(2027, 3, 7), 5.0), **_flat(date(2028, 1, 9), date(2028, 2, 7), 1.0)}

    assert last_year_estimate(100, series, start=date(2028, 2, 29), last_day=date(2028, 2, 7)) == 500


def test_the_series_starts_at_the_earliest_last_year_window() -> None:
    assert series_start([date(2027, 1, 9), date(2026, 12, 31)]) == date(2025, 12, 9)


@pytest.mark.parametrize(
    ("kind", "current", "last_year", "score"),
    [
        ("release", 5000, 90000, 5000),
        ("festival", 2730, 115533, 115533),
        ("holiday", 32980, 1000, 32980),
        ("festival", 4000, None, 4000),
        ("festival", None, None, None),
    ],
)
def test_a_release_is_judged_by_its_current_volume_and_other_kinds_by_the_larger(
    kind: SeasonKind, current: int | None, last_year: int | None, score: int | None
) -> None:
    assert score_of(kind, current, last_year) == score


@pytest.mark.parametrize(
    ("score", "weak"), [(None, False), (0, False), (9, False), (10, True), (9999, True), (10000, False)]
)
def test_only_a_measurable_score_below_the_minimum_is_weak(score: int | None, weak: bool) -> None:
    assert is_weak(score, volume_min=10000) is weak
