import math

import pytest

from blog_auto.collector.scoring import doc_count_priority, exclusion_term, score, trend_multiple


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


def test_score_is_log_volume_times_capped_ratio_times_floored_trend() -> None:
    assert score(1000, 99, 2.0, volume_per_doc_cap=5.0) == pytest.approx(math.log1p(1000) * 5 * 2)


@pytest.mark.parametrize("trend", [None, 0.5])
def test_score_does_not_penalize_missing_or_falling_trend(trend: float | None) -> None:
    assert score(100, 0, trend, volume_per_doc_cap=5.0) == pytest.approx(math.log1p(100) * 5)


def test_doc_count_priority_lets_rising_mid_volume_overtake() -> None:
    assert doc_count_priority(600, 2.0) > doc_count_priority(1000, None)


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
