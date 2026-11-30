from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

from blog_auto.season.datago import response_items
from blog_auto.season.events import SeasonEvent, SeasonSourceError

SOURCE = "천문연 특일 정보"
DATE_KINDS: Mapping[str, str] = {"01": "국경일 · 공휴일", "02": "기념일", "03": "24절기", "04": "잡절"}
KST_TIME_DIGITS = 4


def parse_special_days(text: str) -> list[SeasonEvent]:
    return [_event(item) for item in response_items(text)]


def merge_special_days(groups: Iterable[Sequence[SeasonEvent]]) -> list[SeasonEvent]:
    seen: set[tuple[date, str]] = set()
    merged: list[SeasonEvent] = []
    for events in groups:
        for event in events:
            if (event.start, event.name) not in seen:
                seen.add((event.start, event.name))
                merged.append(event)
    return merged


def _event(item: Mapping[str, Any]) -> SeasonEvent:
    name = str(item.get("dateName") or "").strip()
    try:
        day = datetime.strptime(str(item.get("locdate")), "%Y%m%d").date()
    except ValueError as exc:
        raise SeasonSourceError(f"특일 정보의 날짜를 읽지 못했습니다 — {name} {item.get('locdate')!r}") from exc
    kind = str(item.get("dateKind") or "")
    parts = [DATE_KINDS.get(kind, f"기타({kind})")]
    if item.get("isHoliday") == "Y":
        parts.append("쉬는 날")
    kst = str(item.get("kst") or "").strip()
    if len(kst) == KST_TIME_DIGITS and kst.isdigit():
        parts.append(f"{kst[:2]}:{kst[2:]}")
    return SeasonEvent("holiday", name, day, day, " · ".join(parts), SOURCE)
