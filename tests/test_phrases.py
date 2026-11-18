"""뉴스 키워드 후보 — 붙은 명사는 한 낱말, 공백으로만 이어진 낱말은 한 구, 질의어 · 짧은 낱말 하나는 뺀다.

실제 kiwi 모델로 돈다 (2026-11-18 에 본 토큰화 결과를 기준으로 고정).
"""

import pytest

from blog_auto.collector.phrases import PhraseExtractor


@pytest.fixture(scope="module")
def extractor() -> PhraseExtractor:
    return PhraseExtractor()


def test_contiguous_nouns_merge_and_spaces_join_runs(extractor: PhraseExtractor) -> None:
    """붙어 쓴 복합명사는 한 낱말(근로+장려금), 공백만 낀 명사는 한 구, 문장부호는 구를 끊는다.

    Given: 「정부, 내년 월세 지원 신청 시행…"근로장려금 지급"」
    When: 명사 구를 나누면
    Then: [정부] · [내년 월세 지원 신청 시행] · [근로장려금 지급]
    """
    runs = extractor.noun_runs('정부, 내년 월세 지원 신청 시행…"근로장려금 지급"')

    assert runs == [["정부"], ["내년", "월세", "지원", "신청", "시행"], ["근로장려금", "지급"]]


def test_particles_and_verbs_break_runs(extractor: PhraseExtractor) -> None:
    """조사 · 접미사 · 동사가 끼면 구가 끊긴다 (청년들이 → 청년).

    Given: 「청년들이 체감하는 물가」
    When: 명사 구를 나누면
    Then: [청년] · [체감] · [물가]
    """
    assert extractor.noun_runs("청년들이 체감하는 물가") == [["청년"], ["체감"], ["물가"]]


def test_prefix_and_foreign_word_join(extractor: PhraseExtractor) -> None:
    """접두사는 뒤 명사에 붙고(비 + 과세), 외국어(ISA)도 명사로 친다.

    Given: 「청년도약계좌 납입한도 확대·ISA 비과세 혜택 늘린다」
    When: 명사 구를 나누면
    Then: [ISA 비과세 혜택] 구가 있다
    """
    runs = extractor.noun_runs("청년도약계좌 납입한도 확대·ISA 비과세 혜택 늘린다")

    assert ["ISA", "비과세", "혜택"] in runs


def test_phrases_drop_query_words_and_short_single_words(extractor: PhraseExtractor) -> None:
    """모든 낱말이 질의어인 구와, 두 글자 이하 낱말 하나짜리 구는 뺀다.

    Given: 「내년 월세 지원」, 질의어 {지원}
    When: 후보 구를 만들면
    Then: 두 낱말 이상 구만 — 내년 월세 · 월세 지원 · 내년 월세 지원
    """
    phrases = extractor.phrases("내년 월세 지원", frozenset({"지원"}))

    assert phrases == {"내년 월세", "월세 지원", "내년 월세 지원"}


def test_top_phrases_rank_by_title_count(extractor: PhraseExtractor) -> None:
    """빈도는 제목마다 한 번씩 세고, 질의어 낱말만으로 된 구는 순위에 들지 않는다.

    Given: 세 제목 모두에 「월세 지원」, 질의 「정부 지원 신청」
    When: 상위 1개를 고르면
    Then: [월세 지원]
    """
    titles = ["월세 지원 확대", "월세 지원 신청 시작", "청년 월세 지원 늘린다"]

    assert extractor.top_phrases(titles, ["정부 지원 신청"], 1) == ["월세 지원"]


def test_top_phrases_rejects_non_positive_count(extractor: PhraseExtractor) -> None:
    """경계: 고를 개수가 0 이면 거부한다.

    Given: top_n = 0
    When: 고르면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="top_n"):
        extractor.top_phrases(["월세 지원"], [], 0)
