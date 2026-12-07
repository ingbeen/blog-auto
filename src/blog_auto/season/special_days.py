from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from blog_auto.season.datago import response_items
from blog_auto.season.events import SeasonEvent, SeasonSourceError

SOURCE = "천문연 특일 정보"
LONG_HOLIDAY_SOURCE = "천문연 특일 정보로 계산"
DATE_KINDS: Mapping[str, str] = {"01": "국경일 · 공휴일", "02": "기념일", "03": "24절기", "04": "잡절"}
KST_TIME_DIGITS = 4
SATURDAY = 5
WEEKEND_DAYS = 2
SUBSTITUTE_HOLIDAY = "대체공휴일"
TEMPORARY_HOLIDAY = "임시공휴일"
LONG_HOLIDAY_SUFFIX = " 연휴"
NAME_JOINER = " · "


def parse_special_days(text: str) -> list[SeasonEvent]:
    return [_event(item) for item in response_items(text)]


def parse_days_off(text: str) -> set[tuple[date, str]]:
    return {(_day(item), _name(item)) for item in response_items(text) if item.get("isHoliday") == "Y"}


def fold_long_holidays(
    events: Sequence[SeasonEvent],
    days_off: Iterable[tuple[date, str]],
    *,
    today: date,
    known_from: date,
    known_to: date,
    min_days: int,
) -> tuple[list[SeasonEvent], list[str]]:
    if known_to < known_from:
        raise ValueError(f"특일을 아는 마지막 날({known_to})이 첫날({known_from})보다 앞입니다")
    if min_days <= WEEKEND_DAYS:
        raise ValueError(f"연휴 최소 일수({min_days})는 주말({WEEKEND_DAYS}일)보다 길어야 합니다")
    off = set(days_off)
    names: dict[date, list[str]] = {}
    for day, name in sorted(off):
        names.setdefault(day, []).append(name)
    folded: list[SeasonEvent] = []
    problems: list[str] = []
    for start, end in _off_runs(names, known_from, known_to):
        if start < today:
            continue
        if start == known_from:
            problems.append(f"받아 둔 특일의 첫날 앞을 몰라 연휴인지 알 수 없음: {start:%m-%d} ~ {end:%m-%d}")
            continue
        length = (end - start).days + 1
        if length < min_days:
            continue
        detail = f"쉬는 날 {length}일"
        if end == known_to:
            detail += " 이상 — 다음 달 특일을 받으면 확정"
        label = _run_label([name for day in sorted(names) if start <= day <= end for name in names[day]])
        folded.append(SeasonEvent("holiday", f"{label}{LONG_HOLIDAY_SUFFIX}", start, end, detail, LONG_HOLIDAY_SOURCE))
    covered = [(event.start, event.end) for event in folded]
    kept = [
        event
        for event in events
        if not ((event.start, event.name) in off and any(start <= event.start <= end for start, end in covered))
    ]
    return [*kept, *folded], problems


def holiday_names(name: str) -> list[str]:
    return name.removesuffix(LONG_HOLIDAY_SUFFIX).split(NAME_JOINER)


def names_a_day(name: str) -> bool:
    return SUBSTITUTE_HOLIDAY not in name and TEMPORARY_HOLIDAY not in name


def merge_special_days(groups: Iterable[Sequence[SeasonEvent]]) -> list[SeasonEvent]:
    seen: set[tuple[date, str]] = set()
    merged: list[SeasonEvent] = []
    for events in groups:
        for event in events:
            if (event.start, event.name) not in seen:
                seen.add((event.start, event.name))
                merged.append(event)
    return merged


def _off_runs(holidays: Mapping[date, Sequence[str]], known_from: date, known_to: date) -> list[tuple[date, date]]:
    runs: list[tuple[date, date]] = []
    run_start: date | None = None
    day = known_from
    while day <= known_to:
        if day.weekday() >= SATURDAY or day in holidays:
            run_start = run_start or day
        elif run_start is not None:
            runs.append((run_start, day - timedelta(days=1)))
            run_start = None
        day += timedelta(days=1)
    if run_start is not None:
        runs.append((run_start, known_to))
    return runs


def _run_label(names: Sequence[str]) -> str:
    unique = list(dict.fromkeys(names))
    named = [name for name in unique if not name.startswith(SUBSTITUTE_HOLIDAY)]
    return NAME_JOINER.join(named or unique)


def _name(item: Mapping[str, Any]) -> str:
    return str(item.get("dateName") or "").strip()


def _day(item: Mapping[str, Any]) -> date:
    try:
        return datetime.strptime(str(item.get("locdate")), "%Y%m%d").date()
    except ValueError as exc:
        raise SeasonSourceError(f"특일 정보의 날짜를 읽지 못했습니다 — {_name(item)} {item.get('locdate')!r}") from exc


def _event(item: Mapping[str, Any]) -> SeasonEvent:
    name = _name(item)
    day = _day(item)
    kind = str(item.get("dateKind") or "")
    parts = [DATE_KINDS.get(kind, f"기타({kind})")]
    if item.get("isHoliday") == "Y":
        parts.append("쉬는 날")
    kst = str(item.get("kst") or "").strip()
    if len(kst) == KST_TIME_DIGITS and kst.isdigit():
        parts.append(f"{kst[:2]}:{kst[2:]}")
    return SeasonEvent("holiday", name, day, day, " · ".join(parts), SOURCE)
