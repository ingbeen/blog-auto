"""뉴스 제목에서 뉴스 키워드 후보를 뽑는다 (kiwipiepy, DESIGN §7.1).

kiwi 는 붙어 쓴 복합명사를 쪼갠다(기준금리 → 기준 + 금리) → 붙어 있는 명사 토큰은 한 낱말로 합치고,
공백으로만 이어진 낱말들을 한 구로 본다. 조사 · 문장부호 · 동사가 끼면 구가 끊긴다.
"""

from collections import Counter
from collections.abc import Iterable, Sequence

from kiwipiepy import Kiwi, Token

# 일반 · 고유 명사, 외국어(ISA 등)
NOUN_TAGS = frozenset({"NNG", "NNP", "SL"})
# 비과세의 「비」 — 뒤 명사에 붙을 때만 낱말이 됨
PREFIX_TAGS = frozenset({"XPN"})
MAX_WORDS_PER_PHRASE = 3
# 「정부」 · 「지원」 같은 두 글자 낱말 하나는 후보로 너무 넓음 — 두 낱말 이상 구로는 남음
MIN_SINGLE_WORD_CHARS = 3


class PhraseExtractor:
    def __init__(self) -> None:
        # 모델 로드에 약 1초 — 실행마다 한 번만 만든다
        self._kiwi = Kiwi()

    def noun_runs(self, text: str) -> list[list[str]]:
        runs: list[list[str]] = []
        run: list[str] = []
        word = ""
        word_has_noun = False
        word_end = -1

        def close_word() -> None:
            nonlocal word, word_has_noun
            if word and word_has_noun:
                run.append(word)
            word, word_has_noun = "", False

        def close_run() -> None:
            close_word()
            if run:
                runs.append(run.copy())
                run.clear()

        for token in self._kiwi.tokenize(text):
            # tokenize 는 입력 꼴에 따라 반환 꼴이 다르게 선언됨 — 문자열 하나면 Token 목록
            if not isinstance(token, Token):
                raise RuntimeError(f"내부 불변조건 위반: kiwi.tokenize 가 Token 이 아닌 {type(token).__name__} 를 줌")
            if token.tag not in NOUN_TAGS and token.tag not in PREFIX_TAGS:
                close_run()
                word_end = -1
                continue
            if word and token.start == word_end:
                word += token.form
            else:
                if word and text[word_end : token.start].isspace():
                    close_word()
                else:
                    close_run()
                word = token.form
            word_has_noun = word_has_noun or token.tag in NOUN_TAGS
            word_end = token.start + token.len
        close_run()
        return runs

    def phrases(self, text: str, excluded_words: frozenset[str]) -> set[str]:
        """한 문장의 후보 구 — 낱말 1 ~ 3개. 모든 낱말이 `excluded_words`(뉴스 질의어)인 구는 뺀다."""
        found: set[str] = set()
        for run in self.noun_runs(text):
            for size in range(1, MAX_WORDS_PER_PHRASE + 1):
                for index in range(len(run) - size + 1):
                    gram = run[index : index + size]
                    if all(word in excluded_words for word in gram):
                        continue
                    if size == 1 and len(gram[0]) < MIN_SINGLE_WORD_CHARS:
                        continue
                    found.add(" ".join(gram))
        return found

    def top_phrases(self, titles: Iterable[str], queries: Sequence[str], top_n: int) -> list[str]:
        """제목마다 한 번씩 센 빈도순 상위 `top_n` 개. 공백만 다른 구는 하나로 친다."""
        if top_n < 1:
            raise ValueError(f"top_n 은 1 이상이어야 합니다 (받은 {top_n})")
        # 질의어는 거의 모든 제목에 들어 있어 빈도 상위를 차지함
        excluded = frozenset(word for query in queries for run in self.noun_runs(query) for word in run)
        counts: Counter[str] = Counter()
        for title in titles:
            counts.update(self.phrases(title, excluded))
        # 같은 빈도면 낱말이 많은(구체적인) 구 먼저, 그다음 가나다순 — 실행마다 같은 순서
        ranked = sorted(counts.items(), key=lambda item: (-item[1], -len(item[0].split()), item[0]))
        picked: list[str] = []
        seen_compact: set[str] = set()
        for phrase, _ in ranked:
            compact = "".join(phrase.split())
            if compact in seen_compact:
                continue
            seen_compact.add(compact)
            picked.append(phrase)
            if len(picked) == top_n:
                break
        return picked
