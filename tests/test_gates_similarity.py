"""유사도 — 최근 내 글과 5-gram 자카드가 상한을 넘거나, 참고 샘플과 그대로 겹치는 조각이 있으면 실패 (D30 · D53)."""

import pytest

from blog_auto.gates.similarity import char_ngrams, check_reference_overlap, check_similarity, jaccard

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


SAMPLE = "주차 걱정 스트레스 전혀 없어 좋아요\n큰 길가에서 조금 들어선 마을 초입에 있어요"


def test_copied_sentence_is_found_despite_spacing() -> None:
    """참고 샘플 문장을 띄어쓰기만 바꿔 옮겨도 잡고, 사유에는 내 글의 원문 띄어쓰기로 보인다 (D53).

    Given: 샘플 줄 하나를 띄어쓰기만 바꿔 넣은 글
    When: 겹침 상한 10자로 검사하면
    Then: 사유 하나 — 샘플 이름과 내 글의 그 조각
    """
    text = "신청은 간단해요. 주차걱정 스트레스 전혀없어 좋아요 그다음은 서류예요."

    reasons = check_reference_overlap(text, [("smy375/1", SAMPLE)], 10)

    assert len(reasons) == 1
    assert "「smy375/1」" in reasons[0]
    assert "「주차걱정 스트레스 전혀없어 좋아요」" in reasons[0]


def test_overlap_at_limit_fails_and_below_passes() -> None:
    """경계: 공백 빼고 정확히 min_chars 자가 겹치면 걸리고, 하나 모자라면 통과.

    Given: 샘플과 공백 빼고 8자(「주차걱정스트레스」)가 겹치는 글
    When: 상한 8 · 9 로 검사하면
    Then: 8 이면 사유 하나(8자), 9 면 없음
    """
    text = "가 주차 걱정 스트레스 나"

    at_limit = check_reference_overlap(text, [("s", SAMPLE)], 8)

    assert len(at_limit) == 1 and "8자" in at_limit[0]
    assert check_reference_overlap(text, [("s", SAMPLE)], 9) == []


def test_each_separate_fragment_is_reported() -> None:
    """떨어진 두 조각은 따로 — 무엇을 고칠지 조각마다 보인다.

    Given: 샘플의 두 줄에서 10자 넘게 따로 옮긴 글
    When: 상한 10 으로 검사하면
    Then: 사유 둘
    """
    text = "첫째로 스트레스 전혀 없어 좋아요 그리고 조금 들어선 마을 초입에 있어요"

    assert len(check_reference_overlap(text, [("s", SAMPLE)], 10)) == 2
