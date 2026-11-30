import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from blog_auto.gates.structure import CARD_NAMES
from blog_auto.models import ImageBlock, PostDraft, Research

MULTIPLIERS = {"조": 10**12, "억": 10**8, "천만": 10**7, "백만": 10**6, "십만": 10**5, "만": 10**4, "천": 10**3}
COMPOUND_HEADS = frozenset({"조", "억", "만"})
COUNTER_MAX = 10
NUMBER_IDIOMS = ("13월의 월급",)

_IDIOMS = [re.compile(r"\s*".join(re.escape(part) for part in "".join(idiom.split()))) for idiom in NUMBER_IDIOMS]
_DOTTED_DATE = re.compile(r"(?<![\d.])(\d{4})\.\s?(\d{1,2})\.\s?(\d{1,2})(?!\d)")
_NUMBER = re.compile(
    r"(?<![\d.,])(?P<int>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<frac>\d+))?(?P<unit>조|억|천만|백만|십만|만|천)?"
)
_COUNTER_AFTER = re.compile(r"\s?(?:가지|단계|번째|개(?!월)|번|곳|군데)")
_PERCENT_AFTER = re.compile(r"\s?%")
CONTEXT_CHARS = 60


@dataclass(frozen=True)
class NumberMention:
    text: str
    readings: tuple[frozenset[Decimal], ...]

    def values(self) -> frozenset[Decimal]:
        return frozenset(value for reading in self.readings for value in reading)


@dataclass(frozen=True)
class _Run:
    start: int
    end: int
    unit: str | None
    parts: tuple[Decimal, ...]

    def mention(self, text: str) -> NumberMention:
        if len(self.parts) == 1:
            raise RuntimeError(f"내부 불변조건 위반: 부분이 하나인 금액을 합친 숫자로 만듦 (parts={self.parts})")
        return NumberMention(
            text[self.start : self.end], (frozenset({sum(self.parts, Decimal(0))}), frozenset(self.parts))
        )


def find_numbers(text: str) -> list[NumberMention]:
    mentions: list[NumberMention] = []
    masked = text
    for idiom in _IDIOMS:
        masked = idiom.sub(lambda match: " " * len(match.group(0)), masked)
    for match in _DOTTED_DATE.finditer(masked):
        mentions.append(NumberMention(match.group(0), (frozenset(Decimal(part) for part in match.groups()),)))
        masked = masked[: match.start()] + " " * len(match.group(0)) + masked[match.end() :]
    run: _Run | None = None
    for match in _NUMBER.finditer(masked):
        value = _value(match)
        after = masked[match.end() :]
        is_plain = match.group("unit") is None and match.group("frac") is None
        if is_plain and value <= COUNTER_MAX and _COUNTER_AFTER.match(after):
            run = None
            continue
        if run is not None and _continues(run, match, value, masked):
            run = _Run(run.start, match.end(), match.group("unit"), (*run.parts, value))
            mentions[-1] = run.mention(masked)
            continue
        readings = [frozenset({value})]
        if _is_month_day(match) and not _PERCENT_AFTER.match(after):
            readings.append(frozenset({Decimal(match.group("int")), Decimal(match.group("frac"))}))
        mentions.append(NumberMention(match.group(0), tuple(readings)))
        run = _Run(match.start(), match.end(), match.group("unit"), (value,))
    return mentions


def known_values(texts: Iterable[str]) -> frozenset[Decimal]:
    return frozenset(value for text in texts for mention in find_numbers(text) for value in mention.values())


def research_values(research: Research) -> frozenset[Decimal]:
    facts = (part for fact in research.facts for part in (fact.claim, fact.value, fact.unit, fact.as_of) if part)
    return known_values([*facts, *research.conflicts])


def allowed_values(today: date, texts: Iterable[str]) -> frozenset[Decimal]:
    return frozenset({Decimal(today.year), Decimal(today.month)}) | known_values(texts)


def unsupported(text: str, known: frozenset[Decimal]) -> list[NumberMention]:
    return [mention for mention in find_numbers(text) if not any(reading <= known for reading in mention.readings)]


def labeled_texts(draft: PostDraft) -> Iterator[tuple[str, str]]:
    yield "제목", draft.title
    for line in draft.thumbnail_lines:
        yield "썸네일 문구", line
    for number, candidate in enumerate(draft.title_candidates, start=1):
        yield f"제목 후보 {number}", candidate
    yield "요약", draft.summary
    for tag in draft.tags:
        yield "태그", tag
    for index, block in enumerate(draft.blocks):
        for line in block.text_lines():
            yield f"블록 {index}({block.type})", line
        if isinstance(block, ImageBlock):
            for line in block.card_lines():
                yield f"블록 {index}({CARD_NAMES[block.kind]})", line


def card_numbers_outside_body(draft: PostDraft, allowed: frozenset[Decimal]) -> list[str]:
    body = allowed | known_values(line for block in draft.blocks for line in block.text_lines())
    return [
        f"블록 {index}({CARD_NAMES[block.kind]})의 숫자 「{mention.text}」가 본문 글에 없습니다 — 「{line}」."
        " 이미지 속 글자는 검색이 읽지 못하니 본문에도 쓰거나 카드에서 빼세요"
        for index, block in enumerate(draft.blocks)
        if isinstance(block, ImageBlock)
        for line in block.card_lines()
        for mention in unsupported(line, body)
    ]


@dataclass(frozen=True)
class NumberFlag:
    where: str
    text: str
    context: str

    def reason(self) -> str:
        return (
            f"리서치(facts · conflicts)에 없는 숫자 「{self.text}」 — {self.where}: 「{self.context}」"
            " → 리서치에 있는 값으로 고치거나 그 숫자를 빼세요"
        )


def flag_numbers(draft: PostDraft, research: Research, allowed: frozenset[Decimal]) -> list[NumberFlag]:
    known = research_values(research) | allowed
    return [
        NumberFlag(where, mention.text, _context(text, mention.text))
        for where, text in labeled_texts(draft)
        for mention in unsupported(text, known)
    ]


def _value(match: re.Match[str]) -> Decimal:
    digits = match.group("int").replace(",", "")
    frac = match.group("frac")
    value = Decimal(f"{digits}.{frac}" if frac else digits)
    unit = match.group("unit")
    return value * MULTIPLIERS[unit] if unit else value


def _is_month_day(match: re.Match[str]) -> bool:
    frac = match.group("frac")
    if frac is None or match.group("unit") is not None or "," in match.group("int"):
        return False
    return 1 <= int(match.group("int")) <= 12 and 1 <= int(frac) <= 31


def _continues(run: _Run, match: re.Match[str], value: Decimal, text: str) -> bool:
    if run.unit is None or run.unit not in COMPOUND_HEADS:
        return False
    gap = text[run.end : match.start()]
    return gap.strip() == "" and len(gap) <= 1 and value < MULTIPLIERS[run.unit]


def _context(text: str, needle: str) -> str:
    if len(text) <= CONTEXT_CHARS:
        return text
    start = max(text.find(needle) - CONTEXT_CHARS // 2, 0)
    return ("…" if start else "") + text[start : start + CONTEXT_CHARS] + "…"
