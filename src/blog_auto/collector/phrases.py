from collections import Counter
from collections.abc import Iterable, Sequence

from kiwipiepy import Kiwi, Token

NOUN_TAGS = frozenset({"NNG", "NNP", "SL"})
PREFIX_TAGS = frozenset({"XPN"})
MAX_WORDS_PER_PHRASE = 3
MIN_SINGLE_WORD_CHARS = 3


class PhraseExtractor:
    def __init__(self) -> None:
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
        if top_n < 1:
            raise ValueError(f"top_n 은 1 이상이어야 합니다 (받은 {top_n})")
        excluded = frozenset(word for query in queries for run in self.noun_runs(query) for word in run)
        counts: Counter[str] = Counter()
        for title in titles:
            counts.update(self.phrases(title, excluded))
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
