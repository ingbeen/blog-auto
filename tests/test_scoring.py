import pytest

from blog_auto.collector.scoring import exclusion_term, is_rising, search_increase, trend_multiple

INCREASE_MIN = 1000
GROWTH_MIN = 0.10


@pytest.mark.parametrize(
    ("daily", "expected"),
    [
        ([2.0, 2.0, 4.0], 2.0),
        ([4.0, 4.0, 2.0], 0.5),
        ([1.0, 1.0, 100.0], 5.0),
        ([0.0, 0.0, 3.0], 5.0),
    ],
    ids=["rising", "falling_is_not_floored", "capped", "new_keyword_is_capped"],
)
def test_trend_multiple_is_recent_over_base_capped(daily: list[float], expected: float) -> None:
    assert trend_multiple(daily, recent_days=1, base_days=2, cap=5.0) == pytest.approx(expected)


def test_trend_multiple_without_any_search_is_none() -> None:
    assert trend_multiple([0.0, 0.0, 0.0], recent_days=1, base_days=2, cap=5.0) is None


def test_trend_multiple_rejects_wrong_length() -> None:
    with pytest.raises(ValueError, match="3개"):
        trend_multiple([1.0, 2.0], recent_days=1, base_days=2, cap=5.0)


def _window(base: list[float], recent: list[float]) -> list[float]:
    assert (len(base), len(recent)) == (21, 7)
    return [*base, *recent]


@pytest.mark.parametrize(
    ("base", "recent"),
    [
        ([10.0] * 21, [20.0] * 7),
        ([12.0, 8.0, 10.0] * 7, [30.0, 10.0, 25.0, 15.0, 20.0, 18.0, 22.0]),
        ([20.0] * 21, [10.0] * 7),
    ],
    ids=["doubled", "uneven_days", "halved_goes_negative"],
)
def test_search_increase_is_monthly_times_28_over_30_times_t_minus_1_over_t_plus_3(
    base: list[float], recent: list[float]
) -> None:
    volume = 30_000
    t = (sum(recent) / 7) / (sum(base) / 21)

    increase = search_increase(_window(base, recent), volume=volume, recent_days=7, base_days=21)

    assert increase == pytest.approx(volume * 28 / 30 * (t - 1) / (t + 3))


def test_search_increase_of_a_keyword_new_in_the_last_week_is_the_whole_window() -> None:
    increase = search_increase(_window([0.0] * 21, [5.0] * 7), volume=3000, recent_days=7, base_days=21)

    assert increase == pytest.approx(3000 * 28 / 30)


def test_search_increase_without_any_search_is_none() -> None:
    assert search_increase([0.0] * 28, volume=3000, recent_days=7, base_days=21) is None


def test_search_increase_rejects_a_negative_volume_and_a_wrong_window() -> None:
    with pytest.raises(ValueError, match="음수"):
        search_increase([1.0] * 28, volume=-1, recent_days=7, base_days=21)
    with pytest.raises(ValueError, match="28개"):
        search_increase([1.0] * 27, volume=10, recent_days=7, base_days=21)


@pytest.mark.parametrize(
    ("increase", "trend", "expected"),
    [
        (1442.0, 1.20, True),
        (939.0, 1.17, False),
        (2696.0, 1.08, False),
        (1000.0, 1.10, True),
        (999.9, 1.50, False),
        (5000.0, 1.0999, False),
    ],
    ids=[
        "jaechohwan_rising",
        "time_deposit_below_increase",
        "brazil_fx_below_growth",
        "exactly_at_both_thresholds",
        "just_below_increase",
        "just_below_growth",
    ],
)
def test_rising_needs_both_the_increase_and_the_growth_threshold(increase: float, trend: float, expected: bool) -> None:
    rising = is_rising(reviewed=True, increase=increase, trend=trend, increase_min=INCREASE_MIN, growth_min=GROWTH_MIN)

    assert rising is expected


@pytest.mark.parametrize(
    ("reviewed", "increase", "trend"),
    [(False, 5000.0, 2.0), (True, None, 2.0), (True, 5000.0, None)],
    ids=["not_passed_by_ai_review", "datalab_not_measured", "no_growth"],
)
def test_rising_needs_ai_review_and_datalab(reviewed: bool, increase: float | None, trend: float | None) -> None:
    rising = is_rising(
        reviewed=reviewed, increase=increase, trend=trend, increase_min=INCREASE_MIN, growth_min=GROWTH_MIN
    )

    assert rising is False


@pytest.mark.parametrize(
    ("keyword", "terms", "expected"),
    [
        ("종목추천리스트", ("선거", "종목 추천"), "종목 추천"),
        ("지방선거일정", ("선거",), "선거"),
        ("연말정산", ("선거", "종목 추천"), None),
        ("연말정산", ("",), None),
    ],
    ids=["spaced_term_matches_unspaced_keyword", "plain_match", "no_match", "empty_term_matches_nothing"],
)
def test_exclusion_term_ignores_spaces(keyword: str, terms: tuple[str, ...], expected: str | None) -> None:
    assert exclusion_term(keyword, terms) == expected
