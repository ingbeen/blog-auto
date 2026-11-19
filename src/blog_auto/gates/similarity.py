"""유사도 — 최근 내 글과 문자 5-gram 자카드 유사도, 참고 샘플과 그대로 겹치는 조각 (DESIGN §7.3, D30 · D53).

공백은 빼고 비교한다.
"""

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
    """참고 샘플(남의 글)과 공백을 뺀 min_chars 자 이상이 그대로 겹치는 조각마다 사유 하나 (D53).

    글 전체 자카드는 정보성 글과 맛집 글 사이에서 늘 낮아, 문장 하나를 옮겨 써도 잡지 못한다.
    """
    # 공백을 뺀 글자마다 원문 위치 — 사유에는 원문 띄어쓰기 그대로 보인다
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
    # 겹치는 n-gram 시작점을 한 조각 [begin, end) 으로 — 맞닿기만 한 것은 샘플의 다른 곳일 수 있어 따로
    runs: list[tuple[int, int]] = []
    for start in starts:
        if runs and start < runs[-1][1]:
            runs[-1] = (runs[-1][0], start + size)
        else:
            runs.append((start, start + size))
    return runs


def check_similarity(text: str, others: Iterable[tuple[str, str]], max_similarity: float) -> list[str]:
    """others: (이름, 본문). 상한을 넘는 글마다 사유 하나."""
    grams = char_ngrams(text)
    reasons = []
    for label, other in others:
        value = jaccard(grams, char_ngrams(other))
        if value > max_similarity:
            reasons.append(f"「{label}」와 유사도 {value:.2f} (상한 {max_similarity:.2f}) — 문장과 구성을 새로 쓰세요")
    return reasons
