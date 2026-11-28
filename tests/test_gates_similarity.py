import pytest

from blog_auto.gates.similarity import char_ngrams, check_reference_overlap, check_similarity, jaccard

TEXT = "근로장려금은 정기 신청 기간에 홈택스에서 신청하고 지급일은 국세청이 안내한다."


def test_same_text_ignoring_spaces_is_fully_similar() -> None:
    assert jaccard(char_ngrams(TEXT), char_ngrams(TEXT.replace(" ", ""))) == pytest.approx(1.0)


def test_only_posts_above_the_limit_are_reported() -> None:
    others = [("어제 글", TEXT), ("다른 글", "기준금리는 한국은행 금융통화위원회가 정하며 연 8회 회의를 연다.")]

    reasons = check_similarity(TEXT, others, 0.30)

    assert len(reasons) == 1
    assert "「어제 글」" in reasons[0]
    assert "1.00" in reasons[0]


def test_similarity_equal_to_the_limit_passes() -> None:
    left, right = "가나다라마바", "나다라마바사"
    value = jaccard(char_ngrams(left), char_ngrams(right))

    assert value == pytest.approx(1 / 3)
    assert check_similarity(left, [("x", right)], 1 / 3) == []


def test_text_shorter_than_ngram_is_not_similar() -> None:
    assert jaccard(char_ngrams("가나다라"), char_ngrams("가나다라")) == 0.0


SAMPLE = "주차 걱정 스트레스 전혀 없어 좋아요\n큰 길가에서 조금 들어선 마을 초입에 있어요"


def test_copied_sentence_is_found_despite_spacing() -> None:
    text = "신청은 간단해요. 주차걱정 스트레스 전혀없어 좋아요 그다음은 서류예요."

    reasons = check_reference_overlap(text, [("casual/1", SAMPLE)], 10)

    assert len(reasons) == 1
    assert "「casual/1」" in reasons[0]
    assert "「주차걱정 스트레스 전혀없어 좋아요」" in reasons[0]


def test_overlap_at_limit_fails_and_below_passes() -> None:
    text = "가 주차 걱정 스트레스 나"

    at_limit = check_reference_overlap(text, [("s", SAMPLE)], 8)

    assert len(at_limit) == 1 and "8자" in at_limit[0]
    assert check_reference_overlap(text, [("s", SAMPLE)], 9) == []


def test_each_separate_fragment_is_reported() -> None:
    text = "첫째로 스트레스 전혀 없어 좋아요 그리고 조금 들어선 마을 초입에 있어요"

    assert len(check_reference_overlap(text, [("s", SAMPLE)], 10)) == 2
