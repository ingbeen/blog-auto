"""유사도 — 최근 내 글과 문자 5-gram 자카드 유사도 (DESIGN §7.3, D30). 공백은 빼고 비교한다."""

from collections.abc import Iterable

NGRAM_SIZE = 5


def char_ngrams(text: str, size: int = NGRAM_SIZE) -> frozenset[str]:
    compact = "".join(text.split())
    return frozenset(compact[start : start + size] for start in range(len(compact) - size + 1))


def jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def check_similarity(text: str, others: Iterable[tuple[str, str]], max_similarity: float) -> list[str]:
    """others: (이름, 본문). 상한을 넘는 글마다 사유 하나."""
    grams = char_ngrams(text)
    reasons = []
    for label, other in others:
        value = jaccard(grams, char_ngrams(other))
        if value > max_similarity:
            reasons.append(f"「{label}」와 유사도 {value:.2f} (상한 {max_similarity:.2f}) — 문장과 구성을 새로 쓰세요")
    return reasons
