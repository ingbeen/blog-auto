import pytest

from blog_auto.collector.phrases import PhraseExtractor


@pytest.fixture(scope="module")
def extractor() -> PhraseExtractor:
    return PhraseExtractor()


def test_contiguous_nouns_merge_and_spaces_join_runs(extractor: PhraseExtractor) -> None:
    runs = extractor.noun_runs('정부, 내년 월세 지원 신청 시행…"근로장려금 지급"')

    assert runs == [["정부"], ["내년", "월세", "지원", "신청", "시행"], ["근로장려금", "지급"]]


def test_particles_and_verbs_break_runs(extractor: PhraseExtractor) -> None:
    assert extractor.noun_runs("청년들이 체감하는 물가") == [["청년"], ["체감"], ["물가"]]


def test_prefix_and_foreign_word_join(extractor: PhraseExtractor) -> None:
    runs = extractor.noun_runs("청년도약계좌 납입한도 확대·ISA 비과세 혜택 늘린다")

    assert ["ISA", "비과세", "혜택"] in runs


def test_phrases_drop_query_words_and_short_single_words(extractor: PhraseExtractor) -> None:
    phrases = extractor.phrases("내년 월세 지원", frozenset({"지원"}))

    assert phrases == {"내년 월세", "월세 지원", "내년 월세 지원"}


def test_top_phrases_rank_by_title_count(extractor: PhraseExtractor) -> None:
    titles = ["월세 지원 확대", "월세 지원 신청 시작", "청년 월세 지원 늘린다"]

    assert extractor.top_phrases(titles, ["정부 지원 신청"], 1) == ["월세 지원"]


def test_top_phrases_rejects_non_positive_count(extractor: PhraseExtractor) -> None:
    with pytest.raises(ValueError, match="top_n"):
        extractor.top_phrases(["월세 지원"], [], 0)
