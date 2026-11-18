"""검색량 증가율 · 점수 · 제외 키워드 (DESIGN §7.1 초기식, D77 · D79)."""

import math

import pytest

from blog_auto.collector.scoring import doc_count_priority, exclusion_term, score, trend_multiple


@pytest.mark.parametrize(
    ("daily", "expected"),
    [
        ([2.0, 2.0, 4.0], 2.0),  # 앞 평균 2 → 최근 4
        ([4.0, 4.0, 2.0], 0.5),  # 줄어드는 검색량도 그대로 잼 (가산에서만 1 로 바닥)
        ([1.0, 1.0, 100.0], 5.0),  # 상한
        ([0.0, 0.0, 3.0], 5.0),  # 앞 기간이 0 이고 최근만 있음 = 막 생긴 키워드 → 상한
    ],
)
def test_trend_multiple_is_recent_over_base_capped(daily: list[float], expected: float) -> None:
    """검색량 증가율(배수) = 최근 평균 / 앞 기간 평균, 상한으로 자르고, 앞이 0 인 신규 키워드는 상한이다.

    Given: 앞 2일 · 최근 1일, 상한 5
    When: 계산하면
    Then: 기대값
    """
    assert trend_multiple(daily, recent_days=1, base_days=2, cap=5.0) == pytest.approx(expected)


def test_trend_multiple_without_any_search_is_none() -> None:
    """경계: 앞 · 최근 모두 0 이면 잴 수 없다.

    Given: 모두 0
    When: 계산하면
    Then: None
    """
    assert trend_multiple([0.0, 0.0, 0.0], recent_days=1, base_days=2, cap=5.0) is None


def test_trend_multiple_rejects_wrong_length() -> None:
    """일별 값 개수가 기간 합과 다르면 거부한다 — 창이 어긋난 채 계산하지 않게.

    Given: 기간 합 3, 값 2개
    When: 계산하면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="3개"):
        trend_multiple([1.0, 2.0], recent_days=1, base_days=2, cap=5.0)


def test_score_follows_initial_formula() -> None:
    """점수 = log1p(월간 검색수) × min(월간 검색수 / (블로그 문서 수 + 1), 상한) × max(증가율 배수, 1).

    Given: 월간 검색수 1000, 블로그 문서 수 99(비율 10 → 상한 5), 증가율 배수 2
    When: 점수를 내면
    Then: log1p(1000) × 5 × 2
    """
    assert score(1000, 99, 2.0, volume_per_doc_cap=5.0) == pytest.approx(math.log1p(1000) * 5 * 2)


@pytest.mark.parametrize("trend", [None, 0.5])
def test_score_does_not_penalize_missing_or_falling_trend(trend: float | None) -> None:
    """증가율이 없거나 검색량이 줄어도 점수를 깎지 않는다 (가산만).

    Given: 월간 검색수 100, 블로그 문서 수 0 (경계: 비율 100 → 상한 5), 증가율 배수 없음 · 0.5
    When: 점수를 내면
    Then: log1p(100) × 5 × 1
    """
    assert score(100, 0, trend, volume_per_doc_cap=5.0) == pytest.approx(math.log1p(100) * 5)


def test_doc_count_priority_lets_rising_mid_volume_overtake() -> None:
    """블로그 문서 수 조회 순서는 월간 검색수 × 증가율 배수 — 크기가 중간이어도 빠르게 오르면 앞선다 (D79).

    Given: A 월간 검색수 1000 · 증가율 없음, B 월간 검색수 600 · 증가율 배수 2
    When: 순서 값을 비교하면
    Then: B 가 A 보다 크다
    """
    assert doc_count_priority(600, 2.0) > doc_count_priority(1000, None)


@pytest.mark.parametrize(
    ("keyword", "terms", "expected"),
    [
        ("종목추천리스트", ("선거", "종목 추천"), "종목 추천"),  # 공백 있는 제외 키워드도 공백 없는 키워드에 걸림
        ("지방선거일정", ("선거",), "선거"),
        ("연말정산", ("선거", "종목 추천"), None),
        ("연말정산", ("",), None),  # 경계: 빈 제외 키워드는 모든 키워드에 걸리면 안 됨
    ],
)
def test_exclusion_term_ignores_spaces(keyword: str, terms: tuple[str, ...], expected: str | None) -> None:
    """제외 키워드는 양쪽 공백을 빼고 포함 여부로 판정하고, 걸린 원래 표기를 돌려준다.

    Given: 키워드와 제외 키워드 목록
    When: 판정하면
    Then: 걸린 제외 키워드 또는 None
    """
    assert exclusion_term(keyword, terms) == expected
