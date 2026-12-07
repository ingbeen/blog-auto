from datetime import date, timedelta

import pytest

from blog_auto.season.events import SeasonEvent, SeasonKind
from blog_auto.season.volume import (
    best_term,
    is_weak,
    last_year_estimate,
    last_year_start,
    last_year_term,
    rise_lead_days,
    score_of,
    search_terms,
    series_start,
)

STRIP = ("개봉일", "공개일", "방송일")
LAST_DAY = date(2026, 12, 5)
ANCHOR = date(2025, 12, 31)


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
    series = {**_flat(date(2025, 12, 9), date(2026, 1, 7), 10.0), **_flat(date(2026, 11, 6), LAST_DAY, 1.0)}

    assert last_year_estimate(2730, series, last_year_start=ANCHOR, last_day=LAST_DAY) == 27300


def test_last_years_window_is_twenty_two_days_before_to_seven_days_after_the_start() -> None:
    inside = {date(2025, 12, 9): 30.0, date(2026, 1, 7): 30.0}
    outside = {date(2025, 12, 8): 1000.0, date(2026, 1, 8): 1000.0}
    recent = _flat(date(2026, 11, 6), LAST_DAY, 1.0)

    assert last_year_estimate(300, {**inside, **outside, **recent}, last_year_start=ANCHOR, last_day=LAST_DAY) == 600


def test_no_last_year_estimate_without_recent_searches_to_scale_by() -> None:
    series = _flat(date(2025, 12, 9), date(2026, 1, 7), 10.0)

    assert last_year_estimate(2730, series, last_year_start=ANCHOR, last_day=LAST_DAY) is None


def test_no_last_year_estimate_below_the_measurable_volume() -> None:
    series = {**_flat(date(2025, 12, 9), date(2026, 1, 7), 10.0), **_flat(date(2026, 11, 6), LAST_DAY, 1.0)}

    assert last_year_estimate(9, series, last_year_start=ANCHOR, last_day=LAST_DAY) is None


def _event(name: str, start: date, end: date | None = None, kind: SeasonKind = "holiday") -> SeasonEvent:
    return SeasonEvent(kind, name, start, end or start, "", "test")


def _days(name: str, *days: date) -> list[tuple[date, str]]:
    return [(day, name) for day in days]


def test_a_leap_day_start_compares_with_the_last_day_of_february_last_year() -> None:
    assert last_year_start(_event("축제", date(2028, 2, 29), kind="festival"), []) == date(2027, 2, 28)


def test_a_non_holiday_compares_with_the_same_date_last_year_even_when_a_holiday_shares_its_name() -> None:
    special = [*_days("추석", date(2027, 9, 14)), *_days("추석", date(2026, 9, 25))]

    assert last_year_start(_event("추석", date(2027, 9, 14), kind="festival"), special) == date(2026, 9, 14)


def test_a_lunar_holiday_compares_with_the_same_holiday_last_year() -> None:
    special = [
        *_days("추석", date(2027, 9, 14), date(2027, 9, 15), date(2027, 9, 16)),
        *_days("추석", date(2026, 9, 24), date(2026, 9, 25), date(2026, 9, 26)),
    ]

    assert last_year_start(_event("추석 연휴", date(2027, 9, 14), date(2027, 9, 16)), special) == date(2026, 9, 24)


def test_a_long_holiday_starting_before_the_holiday_keeps_that_lead_last_year() -> None:
    special = [*_days("추석", date(2027, 9, 14)), *_days("추석", date(2026, 9, 24))]

    assert last_year_start(_event("추석 연휴", date(2027, 9, 11), date(2027, 9, 16)), special) == date(2026, 9, 21)


def test_a_fixed_date_holiday_compares_with_the_same_date_last_year() -> None:
    special = [*_days("1월1일", date(2027, 1, 1)), *_days("1월1일", date(2026, 1, 1))]

    assert last_year_start(_event("1월1일 연휴", date(2027, 1, 1), date(2027, 1, 3)), special) == date(2026, 1, 1)


LATER_CHUSEOK = [
    *_days("추석", date(2028, 10, 2), date(2028, 10, 3), date(2028, 10, 4)),
    *_days("추석", date(2027, 9, 14), date(2027, 9, 15), date(2027, 9, 16)),
]


@pytest.mark.parametrize(
    ("event", "anchor"),
    [
        (_event("추석 연휴", date(2028, 9, 30), date(2028, 10, 4)), date(2027, 9, 12)),
        (_event("추석", date(2028, 10, 3)), date(2027, 9, 15)),
    ],
    ids=["long_holiday_from_two_days_before", "second_day_alone"],
)
def test_a_holiday_later_than_last_year_keeps_its_place_in_last_years_run(event: SeasonEvent, anchor: date) -> None:
    assert last_year_start(event, LATER_CHUSEOK) == anchor


@pytest.mark.parametrize(
    ("event", "special"),
    [
        (
            _event("개천절 · 추석 · 한글날 연휴", date(2025, 10, 3), date(2025, 10, 9)),
            [
                *_days("개천절", date(2025, 10, 3), date(2024, 10, 3)),
                *_days("추석", date(2025, 10, 5), date(2025, 10, 6), date(2025, 10, 7)),
                *_days("추석", date(2024, 9, 16), date(2024, 9, 17), date(2024, 9, 18)),
                *_days("한글날", date(2025, 10, 9), date(2024, 10, 9)),
            ],
        ),
        (
            _event("어린이날 · 부처님오신날 연휴", date(2025, 5, 3), date(2025, 5, 6)),
            [
                *_days("어린이날", date(2025, 5, 5), date(2024, 5, 5)),
                *_days("부처님오신날", date(2025, 5, 5), date(2024, 5, 15)),
            ],
        ),
    ],
    ids=["chuseok_with_fixed_holidays", "children_and_buddha_together"],
)
def test_a_long_holiday_whose_holidays_moved_differently_has_no_last_year_start(
    event: SeasonEvent, special: list[tuple[date, str]]
) -> None:
    assert last_year_start(event, special) is None


def test_a_long_holiday_of_two_holidays_uses_the_one_found_in_both_years() -> None:
    special = [*_days("부처님오신날", date(2027, 5, 13)), *_days("부처님오신날", date(2026, 5, 24))]

    event = _event("어린이날 · 부처님오신날 연휴", date(2027, 5, 13), date(2027, 5, 16))

    assert last_year_start(event, special) == date(2026, 5, 24)


def test_holidays_named_only_as_substitute_or_temporary_are_not_matched_by_name() -> None:
    special = [
        *_days("대체공휴일", date(2027, 2, 9), date(2026, 3, 2)),
        *_days("임시공휴일", date(2027, 2, 5), date(2026, 3, 3)),
        *_days("설날", date(2027, 2, 6), date(2026, 2, 16)),
    ]

    alone = last_year_start(_event("대체공휴일", date(2027, 2, 9)), special)
    with_seollal = last_year_start(_event("임시공휴일 · 설날 연휴", date(2027, 2, 5), date(2027, 2, 9)), special)

    assert (alone, with_seollal) == (None, date(2026, 2, 15))


@pytest.mark.parametrize(
    "special",
    [[], _days("추석", date(2027, 9, 14)), [*_days("추석", date(2027, 9, 14)), *_days("추석", date(2026, 8, 13))]],
    ids=["no_special_days", "no_holiday_last_year", "last_year_holiday_too_far"],
)
def test_a_holiday_not_found_last_year_has_no_last_year_start(special: list[tuple[date, str]]) -> None:
    assert last_year_start(_event("추석 연휴", date(2027, 9, 14), date(2027, 9, 16)), special) is None


@pytest.mark.parametrize(("lookback_days", "start"), [(10, date(2025, 12, 9)), (38, date(2025, 11, 17))])
def test_the_series_starts_early_enough_for_both_the_estimate_window_and_the_rise_lookback(
    lookback_days: int, start: date
) -> None:
    assert series_start([date(2026, 1, 9), ANCHOR], lookback_days=lookback_days) == start


def _rise(series: dict[date, float], lookback_days: int = 38) -> int | None:
    return rise_lead_days(series, last_year_start=ANCHOR, lookback_days=lookback_days, peak_ratio=0.25)


def _from(offset: int, until: int = 7) -> dict[date, float]:
    return _flat(ANCHOR + timedelta(days=offset), ANCHOR + timedelta(days=until), 10.0)


@pytest.mark.parametrize("peak_ratio", [0.0, 1.01])
def test_a_peak_ratio_outside_zero_to_one_is_refused(peak_ratio: float) -> None:
    with pytest.raises(ValueError, match="비율"):
        rise_lead_days(_from(-4), last_year_start=ANCHOR, lookback_days=38, peak_ratio=peak_ratio)


def test_the_rise_is_the_first_day_the_seven_day_average_reaches_a_quarter_of_its_peak() -> None:
    assert _rise(_from(-4)) == 3


def test_a_rise_after_the_start_is_a_negative_lead() -> None:
    assert _rise(_from(2)) == -3


def test_a_spike_after_seven_days_past_the_start_does_not_set_the_peak() -> None:
    assert _rise({**_from(-4), ANCHOR + timedelta(days=8): 10000.0}) == 3


@pytest.mark.parametrize(
    "series",
    [{}, _flat(ANCHOR - timedelta(days=50), ANCHOR + timedelta(days=7), 10.0)],
    ids=["no_searches", "already_searched_before_the_lookback"],
)
def test_no_rise_without_searches_or_when_they_were_already_up_at_the_first_looked_day(
    series: dict[date, float],
) -> None:
    assert _rise(series) is None


@pytest.mark.parametrize(("lookback_days", "lead"), [(10, None), (11, 10)])
def test_a_rise_on_the_first_looked_day_is_unknown_but_one_day_later_is_kept(
    lookback_days: int, lead: int | None
) -> None:
    assert _rise(_from(-11), lookback_days=lookback_days) == lead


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
