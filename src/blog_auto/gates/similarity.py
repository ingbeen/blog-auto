from collections.abc import Iterable

NGRAM_SIZE = 5


def char_ngrams(text: str, size: int = NGRAM_SIZE) -> frozenset[str]:
    compact = "".join(text.split())
    return frozenset(compact[start : start + size] for start in range(len(compact) - size + 1))


def jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def check_reference_overlap(text: str, references: Iterable[tuple[str, str]], min_chars: int) -> list[str]:
    positions = [index for index, char in enumerate(text) if not char.isspace()]
    compact = "".join(text[index] for index in positions)
    reasons = []
    for label, other in references:
        grams = char_ngrams(other, min_chars)
        starts = [start for start in range(len(compact) - min_chars + 1) if compact[start : start + min_chars] in grams]
        for begin, end in _runs(starts, min_chars):
            fragment = text[positions[begin] : positions[end - 1] + 1]
            reasons.append(
                f"참고 샘플 「{label}」과 공백 빼고 {end - begin}자가 그대로 겹칩니다: 「{fragment}」"
                " — 남의 글 문장을 쓰지 말고 다른 말로 새로 쓰세요"
            )
    return reasons


def _runs(starts: list[int], size: int) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    for start in starts:
        if runs and start < runs[-1][1]:
            runs[-1] = (runs[-1][0], start + size)
        else:
            runs.append((start, start + size))
    return runs


def check_similarity(text: str, others: Iterable[tuple[str, str]], max_similarity: float) -> list[str]:
    grams = char_ngrams(text)
    reasons = []
    for label, other in others:
        value = jaccard(grams, char_ngrams(other))
        if value > max_similarity:
            reasons.append(f"「{label}」와 유사도 {value:.2f} (상한 {max_similarity:.2f}) — 문장과 구성을 새로 쓰세요")
    return reasons
