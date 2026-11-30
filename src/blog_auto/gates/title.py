import re
from collections.abc import Sequence

from blog_auto.text import compact

GRAM = 2
_WORD_SPLIT = re.compile(r"[^0-9A-Za-z가-힣]+")


def title_similarity(left: str, right: str, keyword: str) -> float:
    left_grams, right_grams = _grams(left, keyword), _grams(right, keyword)
    if not left_grams or not right_grams:
        return 0.0
    return len(left_grams & right_grams) / len(left_grams | right_grams)


def check_title_similarity(
    title: str,
    *,
    keyword: str,
    top_titles: Sequence[str],
    recent_titles: Sequence[tuple[str, str]],
    max_similarity: float,
) -> list[str]:
    reasons = []
    scored = [(title_similarity(title, other, keyword), other) for other in top_titles]
    if scored:
        value, other = max(scored, key=lambda pair: pair[0])
        if value > max_similarity:
            reasons.append(
                f"제목(title)이 같은 키워드의 검색 상위 글 제목과 너무 비슷합니다 — 유사율 {value:.2f}"
                f"(상한 {max_similarity:.2f}), 겹친 말 {_shared_words(title, other, keyword)}."
                " 키워드는 두고 다른 질문 · 상황 · 해결 포인트로 제목 문장을 새로 쓰세요"
            )
    for label, other in recent_titles:
        value = title_similarity(title, other, keyword)
        if value > max_similarity:
            reasons.append(
                f"제목(title)이 최근 내 글 {label} 의 제목과 너무 비슷합니다 — 유사율 {value:.2f}"
                f"(상한 {max_similarity:.2f}). 같은 틀을 되풀이하지 말고 다른 질문 · 상황 · 해결 포인트로 새로 쓰세요"
            )
    return reasons


def _segments(text: str, keyword: str) -> list[str]:
    target = compact(keyword)
    whole = compact(text)
    return whole.split(target) if target else [whole]


def _grams(text: str, keyword: str) -> frozenset[str]:
    return frozenset(
        segment[start : start + GRAM]
        for segment in _segments(text, keyword)
        for start in range(len(segment) - GRAM + 1)
    )


def _shared_words(title: str, other: str, keyword: str) -> str:
    other_text = "".join(_segments(other, keyword))
    words = []
    for word in _WORD_SPLIT.split(title):
        rest = "".join(_segments(word, keyword))
        if len(rest) >= GRAM and rest in other_text and word not in words:
            words.append(word)
    return "「" + " · ".join(words) + "」" if words else "(낱말 단위로는 없음)"
