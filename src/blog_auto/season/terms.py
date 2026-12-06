import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, NamedTuple

from pydantic import BaseModel

from blog_auto.season.events import SeasonKind
from blog_auto.season.volume import TERM_CHARS_MIN
from blog_auto.text import compact

STEP_SEASON_TERMS = "SEASON_TERMS"
PROMPT = "season_terms.md"
TERMS_MAX = 3
TERM_CHARS_MAX = 30
NOT_TERM_CHARS = re.compile(r"[^0-9A-Za-z가-힣]+")


class TermsItem(BaseModel):
    id: str
    terms: list[str]
    common_name: bool


class TermsPick(BaseModel):
    items: list[TermsItem]


@dataclass(frozen=True)
class TermInput:
    id: str
    name: str
    kind: SeasonKind
    start: date
    detail: str


class SuggestedTerms(NamedTuple):
    terms: tuple[str, ...]
    common_name: bool


def terms_variables(inputs: Sequence[TermInput], *, today: date) -> dict[str, Any]:
    events = [
        {"id": item.id, "name": item.name, "kind": item.kind, "start": item.start.isoformat(), "detail": item.detail}
        for item in inputs
    ]
    return {
        "today": today.isoformat(),
        "terms_max": TERMS_MAX,
        "chars_max": TERM_CHARS_MAX,
        "events_json": json.dumps(events, ensure_ascii=False, indent=1),
    }


def accept_terms(pick: TermsPick, inputs: Sequence[TermInput]) -> tuple[dict[str, SuggestedTerms], list[str]]:
    by_id = {item.id: item for item in inputs}
    accepted: dict[str, SuggestedTerms] = {}
    answered: set[str] = set()
    problems: list[str] = []
    for item in pick.items:
        event = by_id.get(item.id)
        if event is None:
            problems.append(f"모르는 id 버림: {item.id}")
            continue
        if item.id in answered:
            problems.append(f"같은 일정의 답이 두 번이라 뒤는 버림: {event.name}")
            continue
        answered.add(item.id)
        terms: list[str] = []
        for given in item.terms:
            term = " ".join(NOT_TERM_CHARS.sub(" ", given).split())
            if len(compact(term)) < TERM_CHARS_MIN or len(term) > TERM_CHARS_MAX:
                problems.append(f"검색어 꼴이 아니라 뺌: {event.name} 「{given}」")
            elif len(terms) >= TERMS_MAX:
                problems.append(f"검색어가 {TERMS_MAX}개를 넘어 뺌: {event.name} 「{term}」")
            elif term not in terms:
                terms.append(term)
        if not terms and (item.common_name or item.terms):
            reason = "이름이 일반 낱말인데 검색어가 없어" if item.common_name else "낸 검색어가 모두 빠져"
            problems.append(f"{reason} 다음에 다시 묻습니다: {event.name}")
            continue
        accepted[item.id] = SuggestedTerms(tuple(terms), item.common_name)
    problems += [f"검색어가 오지 않은 일정: {item.name}" for item in inputs if item.id not in answered]
    return accepted, problems
