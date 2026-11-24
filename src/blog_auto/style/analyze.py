"""스타일 분석 — 샘플에서 말투 · 가독성 · 스티커 수치를 잰다 (DESIGN §7.7).

profile.json 은 커밋된다 — 숫자 · 어미 형태 · 스티커 식별자만 담고 원문 문장은 넣지 않는다 (D53).
스티커 앞뒤 줄 같은 원문은 sticker_contexts 로 따로 돌려주고, 부르는 쪽이 samples/(git 제외)에 쓴다.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import mean, median
from typing import Any, Protocol

from kiwipiepy import Kiwi, Sentence

from blog_auto.style.sample import Sample, SampleComponent
from blog_auto.text import one_line

# 스티커 위치 — 글의 컴포넌트 순서에서 앞 20% 는 도입, 뒤 20% 는 마무리
INTRO_END = 0.2
OUTRO_START = 0.8
TOP_FORMS = 20
TOP_ITEMS = 20
PER_CHARS = 1000
# kiwi 는 문장 끝 「~음 · ~함」을 종결어미 「음」 · 「ㅁ」으로 준다 — 개조식 끝말
NOMINAL_ENDINGS = frozenset({"음", "ㅁ"})

MARKERS = {
    "ㅋㅋ": re.compile("ㅋ{2,}"),
    "ㅎㅎ": re.compile("ㅎ{2,}"),
    "ㅠㅠ": re.compile("[ㅠㅜ]{2,}"),
    "~": re.compile("~+"),
    "!": re.compile("!+"),
}

DEFINITIONS = {
    "body": "글 블록(se-text)의 글자 줄 — 인용 · 표 · 사진 설명 · 소제목은 빼고, 글자 수는 공백 포함",
    "line": "p.se-text-paragraph 하나 (빈 줄 제외). visual_lines 는 390px 모바일 화면에서 접힌 줄 수",
    "block": "글 블록 안에서 빈 줄 사이의 줄 묶음 — 우리 글의 paragraph 블록 하나에 해당 (D100)",
    "sentence": "블록마다 kiwi 로 나눈 문장. 끝말은 끝 기호 · 이모지를 뺀 마지막 형태소가 종결어미(EF)일 때 그 형태",
    "per_1000_chars": "본문 글자 1,000자당 횟수 — ㅋㅋ · ㅎㅎ · ㅠㅠ 는 2글자 이상 이어진 덩어리 하나를 1회로",
    "sticker_position": (
        f"글의 컴포넌트 순서에서 앞 {INTRO_END:.0%} 는 intro, 뒤 {1 - OUTRO_START:.0%} 는 outro, 나머지 middle"
    ),
}


class Token(Protocol):
    @property
    def form(self) -> str: ...

    @property
    def tag(self) -> str: ...


class Morphology(Protocol):
    """kiwi 의 문장 나누기 — 테스트도 실제 kiwi 를 쓴다(네트워크 없음)."""

    def sentences(self, text: str) -> list[tuple[str, list[Token]]]: ...


class KiwiMorphology:
    def __init__(self) -> None:
        self._kiwi = Kiwi()

    def sentences(self, text: str) -> list[tuple[str, list[Token]]]:
        # compatible_jamo — 받침 어미를 사람이 읽는 호환 자모로(「ᆸ니다」 → 「ㅂ니다」)
        result: list[tuple[str, list[Token]]] = []
        for sentence in self._kiwi.split_into_sents(text, return_tokens=True, compatible_jamo=True):
            if not isinstance(sentence, Sentence):
                raise RuntimeError(f"내부 불변조건 위반: 글 하나를 나눈 결과가 Sentence 가 아님 ({type(sentence)})")
            result.append((sentence.text, list(sentence.tokens or [])))
        return result


@dataclass(frozen=True)
class _Block:
    lines: tuple[str, ...]
    visual_lines: tuple[int, ...]


def body_blocks(sample: Sample) -> list[_Block]:
    blocks: list[_Block] = []
    for component in sample.components:
        if component.type != "text":
            continue
        current: list[tuple[str, int]] = []
        for line in component.lines:
            if line.text:
                current.append((line.text, line.visual_lines))
            elif current:
                blocks.append(_Block(tuple(text for text, _ in current), tuple(v for _, v in current)))
                current = []
        if current:
            blocks.append(_Block(tuple(text for text, _ in current), tuple(v for _, v in current)))
    return blocks


def blank_runs(sample: Sample) -> list[int]:
    """글 블록 안에서 글자 줄 사이에 놓인 빈 줄 수 — 맨 앞 · 맨 뒤 빈 줄은 블록 사이가 아니라 세지 않는다."""
    runs: list[int] = []
    for component in sample.components:
        if component.type != "text":
            continue
        seen_text, blanks = False, 0
        for line in component.lines:
            if line.text:
                if seen_text and blanks:
                    runs.append(blanks)
                seen_text, blanks = True, 0
            elif seen_text:
                blanks += 1
    return runs


def _last_word(tokens: Sequence[Token]) -> Token | None:
    # 끝의 기호(마침표 · ㅋㅋ · ~ 등 S*) · 이모지(W_*)는 문장의 끝말이 아니다
    words = [token for token in tokens if not (token.tag.startswith("S") or token.tag.startswith("W_"))]
    return words[-1] if words else None


def ending_of(tokens: Sequence[Token]) -> str | None:
    """끝 기호 · 이모지를 뺀 마지막 형태소가 종결어미면 그 형태, 아니면 None."""
    last = _last_word(tokens)
    return None if last is None or last.tag != "EF" else last.form


def ending_class(form: str | None, tokens: Sequence[Token]) -> str:
    if form is None:
        word = _last_word(tokens)
        last = "" if word is None else word.tag
        if last.startswith("N"):
            return "명사로 끝남"
        if last == "EC":
            return "연결어미로 끝남"
        return "기타"
    if form.endswith("요") or form == "죠":
        return "해요체"
    if form.endswith("니다") or form.endswith("니까"):
        return "합쇼체"
    if form in NOMINAL_ENDINGS:
        return "명사형(~음 · ~함)"
    if form.endswith("다"):
        return "해라체"
    return "그 밖의 종결어미"


def summary(values: Sequence[float]) -> dict[str, float | int]:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    # p90 은 가장 가까운 순위 — 표본이 작아도 실제 값 하나를 가리킨다
    p90 = ordered[math.ceil(0.9 * len(ordered)) - 1]
    return {
        "n": len(ordered),
        "mean": round(mean(ordered), 2),
        "median": median(ordered),
        "p90": p90,
        "max": ordered[-1],
    }


def distribution(values: Iterable[Any]) -> dict[str, int]:
    counts = Counter(values)
    return {str(key): counts[key] for key in sorted(counts, key=lambda key: (key is None, key))}


def _shares(counts: Counter[str]) -> dict[str, dict[str, float | int]]:
    total = sum(counts.values())
    return {
        name: {"count": count, "share": round(count / total, 4) if total else 0.0}
        for name, count in counts.most_common()
    }


def analyze(samples: Sequence[Sample], morphology: Morphology, *, pack: str, generated_at: str) -> dict[str, Any]:
    if not samples:
        raise ValueError(f"「{pack}」 샘플이 없습니다 → blog style extract 로 먼저 추출하세요")
    blocks_by_post = [body_blocks(sample) for sample in samples]
    blocks = [block for post in blocks_by_post for block in post]
    lines = [line for block in blocks for line in block.lines]
    body_chars = [sum(len(line) for block in post for line in block.lines) for post in blocks_by_post]
    total_chars = sum(body_chars)

    sentence_lengths: list[int] = []
    classes: Counter[str] = Counter()
    forms: Counter[str] = Counter()
    emoji = 0
    for block in blocks:
        for text, tokens in morphology.sentences("\n".join(block.lines)):
            sentence_lengths.append(len(one_line(text)))
            form = ending_of(tokens)
            classes[ending_class(form, tokens)] += 1
            if form is not None:
                forms[form] += 1
            emoji += sum(1 for token in tokens if token.tag == "W_EMOJI")

    joined = "\n".join(lines)
    markers = {name: len(pattern.findall(joined)) for name, pattern in MARKERS.items()} | {"emoji": emoji}
    all_lines = [line for sample in samples for c in sample.components if c.type == "text" for line in c.lines]
    blank_count = sum(1 for line in all_lines if not line.text)

    return {
        "pack": pack,
        "generated_at": generated_at,
        "definitions": DEFINITIONS,
        "posts": {
            "count": len(samples),
            "log_nos": [sample.log_no for sample in samples],
            "body_chars": summary(body_chars),
        },
        "sentences": {"count": len(sentence_lengths), "length_chars": summary(sentence_lengths)},
        "endings": {
            "classes": _shares(classes),
            "top_forms": [{"form": form, "count": count} for form, count in forms.most_common(TOP_FORMS)],
        },
        "lines": {
            "count": len(lines),
            "length_chars": summary([len(line) for line in lines]),
            "visual_lines": distribution(v for block in blocks for v in block.visual_lines),
            "align": distribution(line.align for line in all_lines if line.text),
        },
        "blocks": {
            "count": len(blocks),
            "lines": distribution(len(block.lines) for block in blocks),
            "lines_summary": summary([len(block.lines) for block in blocks]),
            "chars": summary([sum(len(line) for line in block.lines) for block in blocks]),
            "visual_lines": summary([sum(block.visual_lines) for block in blocks]),
            "blank_lines_between": distribution(run for sample in samples for run in blank_runs(sample)),
        },
        "per_1000_chars": {
            **{name: _per_chars(count, total_chars) for name, count in markers.items()},
            "lines": _per_chars(len(lines), total_chars),
            "blank_lines": _per_chars(blank_count, total_chars),
        },
        "stickers": _stickers(samples),
        "components_per_post": {
            kind: round(count / len(samples), 2)
            for kind, count in Counter(c.type for sample in samples for c in sample.components).most_common()
        },
    }


def _per_chars(count: int, total_chars: int) -> float:
    return round(count * PER_CHARS / total_chars, 2) if total_chars else 0.0


def _position(index: int, total: int) -> str:
    place = index / (total - 1) if total > 1 else 0.0
    if place < INTRO_END:
        return "intro"
    if place > OUTRO_START:
        return "outro"
    return "middle"


def _stickers(samples: Sequence[Sample]) -> dict[str, Any]:
    per_post: list[int] = []
    positions: Counter[str] = Counter()
    items: Counter[str] = Counter()
    packs: Counter[str] = Counter()
    unidentified = 0
    for sample in samples:
        total = len(sample.components)
        found = [(index, c) for index, c in enumerate(sample.components) if c.type == "sticker"]
        per_post.append(len(found))
        for index, component in found:
            positions[_position(index, total)] += 1
            if component.sticker is None:
                unidentified += 1
            else:
                items[component.sticker.item] += 1
                packs[component.sticker.pack] += 1
    return {
        "count": sum(per_post),
        "per_post": summary(per_post),
        "posts_with_stickers": sum(1 for count in per_post if count),
        "position": _shares(positions),
        "packs": dict(packs.most_common()),
        "top_items": [{"item": item, "count": count} for item, count in items.most_common(TOP_ITEMS)],
        "unidentified": unidentified,
    }


def sticker_contexts(samples: Sequence[Sample]) -> list[dict[str, Any]]:
    """스티커마다 바로 앞 · 뒤 글자 줄 — 원문이라 samples/(git 제외)에만 쓴다. 감정 분류(09 C)의 근거."""
    contexts: list[dict[str, Any]] = []
    for sample in samples:
        total = len(sample.components)
        for index, component in enumerate(sample.components):
            if component.type != "sticker":
                continue
            contexts.append(
                {
                    "log_no": sample.log_no,
                    "component": index,
                    "position": _position(index, total),
                    "item": None if component.sticker is None else component.sticker.item,
                    "before": _nearest_line(reversed(sample.components[:index]), last=True),
                    "after": _nearest_line(sample.components[index + 1 :], last=False),
                }
            )
    return contexts


def _nearest_line(components: Iterable[SampleComponent], *, last: bool) -> str | None:
    for component in components:
        if component.type != "text":
            continue
        texts = [line.text for line in component.lines if line.text]
        if texts:
            return texts[-1] if last else texts[0]
    return None
