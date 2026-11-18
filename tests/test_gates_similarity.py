"""유사도 — 최근 내 글과 문자 5-gram 자카드 유사도가 상한을 넘으면 실패 (DESIGN §7.3, D30)."""

import pytest

from blog_auto.gates.similarity import char_ngrams, check_similarity, jaccard

TEXT = "근로장려금은 정기 신청 기간에 홈택스에서 신청하고 지급일은 국세청이 안내한다."


def test_same_text_ignoring_spaces_is_fully_similar() -> None:
    """공백만 다른 같은 글은 유사도 1 — 띄어쓰기를 바꿔 피하지 못한다.

    Given: 같은 글의 공백을 모두 뺀 것
    When: 유사도를 재면
    Then: 1.0
    """
    assert jaccard(char_ngrams(TEXT), char_ngrams(TEXT.replace(" ", ""))) == pytest.approx(1.0)


def test_only_posts_above_the_limit_are_reported() -> None:
    """상한을 넘는 글만 사유가 된다 — 이름과 값이 보인다.

    Given: 같은 글 · 다른 글 두 편
    When: 상한 0.30 으로 검사하면
    Then: 같은 글 하나만, 유사도 1.00
    """
    others = [("어제 글", TEXT), ("다른 글", "기준금리는 한국은행 금융통화위원회가 정하며 연 8회 회의를 연다.")]

    reasons = check_similarity(TEXT, others, 0.30)

    assert len(reasons) == 1
    assert "「어제 글」" in reasons[0]
    assert "1.00" in reasons[0]


def test_limit_itself_passes() -> None:
    """경계: 유사도가 상한과 같으면 통과 — 넘을 때만 실패.

    Given: 5-gram 이 2개씩이고 공통이 1개인 두 글 (유사도 1/3)
    When: 상한 1/3 로 검사하면
    Then: 사유 없음
    """
    left, right = "가나다라마바", "나다라마바사"
    value = jaccard(char_ngrams(left), char_ngrams(right))

    assert value == pytest.approx(1 / 3)
    assert check_similarity(left, [("x", right)], 1 / 3) == []


def test_text_shorter_than_ngram_is_not_similar() -> None:
    """경계: 5자보다 짧으면 5-gram 이 없어 유사도 0 — 나눗셈 오류 없이.

    Given: 4자 글 두 개 (같은 글)
    When: 유사도를 재면
    Then: 0.0
    """
    assert jaccard(char_ngrams("가나다라"), char_ngrams("가나다라")) == 0.0
