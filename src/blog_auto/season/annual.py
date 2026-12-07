import json
import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel

from blog_auto.gates.sources import is_official
from blog_auto.season.events import DateKind, MoneyKind, SeasonEvent

STEP_SEASON_ANNUAL = "SEASON_ANNUAL"
PROMPT = "season_annual.md"
SOURCE = "연례 행사"
STEP_SEASON_MONEY = "SEASON_MONEY"
MONEY_PROMPT = "season_money.md"
MONEY_SOURCE = "재테크 · 정책 일정"
END_UNKNOWN = "끝 날짜 미확인"
KEY_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class AnnualItem(BaseModel):
    key: str
    name: str
    kind: DateKind
    start: str
    end: str
    where: str
    source: str


class AnnualPick(BaseModel):
    items: list[AnnualItem]


class MoneyItem(BaseModel):
    key: str
    name: str
    kind: MoneyKind
    start: str
    end: str
    where: str
    source: str


class MoneyPick(BaseModel):
    items: list[MoneyItem]


@dataclass(frozen=True)
class LastYearEvent:
    key: str
    event: SeasonEvent


def annual_key(key: str, start: date) -> str:
    return f"{key}-{start.year}"


def key_of(event_key: str) -> str:
    base, _, year = event_key.rpartition("-")
    if not base or not year.isdigit():
        raise RuntimeError(f"내부 불변조건 위반: 연례 행사의 키가 「키-연도」 꼴이 아님 ({event_key!r})")
    return base


def annual_variables(
    *,
    today: date,
    month_from: date,
    month_to: date,
    known: Sequence[SeasonEvent],
    last_year: Sequence[LastYearEvent],
    official_domains: Sequence[str],
    topic_policy: str,
) -> dict[str, Any]:
    if month_to < month_from:
        raise ValueError(f"찾을 기간의 끝({month_to})이 처음({month_from})보다 앞입니다")
    return {
        "today": today.isoformat(),
        "month_from": month_from.isoformat(),
        "month_to": month_to.isoformat(),
        "known_json": _json(
            [{"name": e.name, "kind": e.kind, "start": e.start.isoformat(), "end": e.end.isoformat()} for e in known]
        ),
        "last_year_json": _json(
            [
                {
                    "key": item.key,
                    "name": item.event.name,
                    "kind": item.event.kind,
                    "start": item.event.start.isoformat(),
                    "end": item.event.end.isoformat(),
                    "detail": item.event.detail,
                    "source": item.event.source,
                }
                for item in last_year
            ]
        ),
        "official_domains": ", ".join(official_domains),
        "topic_policy": topic_policy,
    }


def accept_annual(
    pick: AnnualPick | MoneyPick,
    *,
    cite_label: str,
    month_from: date,
    month_to: date,
    official_domains: Collection[str],
    url_alive: Callable[[str], bool],
) -> tuple[list[tuple[str, SeasonEvent]], list[str]]:
    accepted: list[tuple[str, SeasonEvent]] = []
    problems: list[str] = []
    seen: set[str] = set()
    items: Sequence[AnnualItem | MoneyItem] = pick.items
    for item in items:
        key, name, source = item.key.strip(), item.name.strip(), item.source.strip()
        end_text = item.end.strip()
        start, end = _iso_day(item.start), _iso_day(end_text)
        label = f"{name or '(이름 없음)'} {item.start.strip()}"
        if not KEY_PATTERN.fullmatch(key):
            problems.append(f"키 꼴이 아닌 행사 버림: {label} 「{key}」")
        elif not name:
            problems.append(f"이름이 빈 행사 버림: {key}")
        elif start is None:
            problems.append(f"시작 날짜를 읽지 못한 행사 버림: {label}")
        elif end_text and end is None:
            problems.append(f"끝 날짜를 읽지 못한 행사 버림: {label} 「{end_text}」")
        elif not month_from <= start <= month_to:
            problems.append(f"찾을 기간 밖 행사 버림: {label}")
        elif end is not None and end < start:
            problems.append(f"끝이 시작보다 앞인 행사 버림: {label} ~ {end.isoformat()}")
        elif not _official_https(source, official_domains):
            problems.append(f"공식 출처가 아닌 행사 버림: {label} {source}")
        elif annual_key(key, start) in seen:
            problems.append(f"같은 키가 두 번인 행사 버림: {label} 「{key}」")
        elif not url_alive(source):
            problems.append(f"출처가 열리지 않는 행사 버림: {label} {source}")
        else:
            seen.add(annual_key(key, start))
            detail = " · ".join(part for part in (item.where.strip(), "" if end else END_UNKNOWN) if part)
            event = SeasonEvent(item.kind, name, start, end or start, detail, f"{cite_label} {source}")
            accepted.append((annual_key(key, start), event))
    return accepted, problems


def _official_https(url: str, domains: Collection[str]) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and is_official(parts.hostname, domains)


def _iso_day(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1)
