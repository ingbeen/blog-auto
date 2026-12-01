import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from blog_auto.collector.naver_search import clean_title
from blog_auto.season.events import SeasonEvent
from blog_auto.text import compact

STEP_SEASON_SCHEDULE = "SEASON_SCHEDULE"
PROMPT = "season_schedule.md"
SOURCE = "뉴스"
WRITTEN_DATE = re.compile(r"(?<!\d)(\d{1,2})월\s*(\d{1,2})일")
ScheduleKind = Literal["movie", "ott", "broadcast", "sports"]
KIND_LABELS: Mapping[str, str] = {"movie": "영화 개봉", "ott": "OTT 공개", "broadcast": "방송", "sports": "스포츠 중계"}
MONTHS_IN_YEAR = 12


class ScheduleItem(BaseModel):
    news_id: str
    name: str
    day: str
    date_text: str
    where: str
    kind: ScheduleKind


class SchedulePick(BaseModel):
    items: list[ScheduleItem]


@dataclass(frozen=True)
class NewsInput:
    id: str
    title: str
    description: str
    pub_date: str


def month_queries(words: Sequence[str], *, today: date, last_day: date) -> list[str]:
    if last_day < today:
        raise ValueError(f"마지막 날({last_day})이 오늘({today})보다 앞입니다")
    queries: list[str] = []
    year, month = today.year, today.month
    while (year, month) <= (last_day.year, last_day.month):
        queries += [f"{month}월 {word}" for word in words]
        year, month = (year + 1, 1) if month == MONTHS_IN_YEAR else (year, month + 1)
    return queries


def title_key(title: str) -> str:
    return compact(title)


def news_inputs(
    raw_items: Sequence[Mapping[str, Any]], *, today: date, last_day: date, seen: Collection[str] = ()
) -> list[NewsInput]:
    if last_day < today:
        raise ValueError(f"마지막 날({last_day})이 오늘({today})보다 앞입니다")
    inputs: list[NewsInput] = []
    taken: set[str] = set(seen)
    for raw in raw_items:
        title = clean_title(str(raw.get("title") or ""))
        description = clean_title(str(raw.get("description") or ""))
        key = title_key(title)
        written = _article_days(title, description)
        if not key or key in taken or not any(_within(day, today=today, last_day=last_day) for day in written):
            continue
        taken.add(key)
        inputs.append(NewsInput(f"n{len(inputs) + 1}", title, description, str(raw.get("pubDate") or "")))
    return inputs


def schedule_variables(
    inputs: Sequence[NewsInput], *, today: date, last_day: date, topic_policy: str
) -> dict[str, Any]:
    return {
        "today": today.isoformat(),
        "last_day": last_day.isoformat(),
        "news_json": json.dumps([asdict(item) for item in inputs], ensure_ascii=False, indent=1),
        "topic_policy": topic_policy,
    }


def accept_schedules(
    pick: SchedulePick, inputs: Sequence[NewsInput], *, today: date, last_day: date
) -> tuple[list[SeasonEvent], list[str]]:
    by_id = {item.id: item for item in inputs}
    events: list[SeasonEvent] = []
    problems: list[str] = []
    seen: set[tuple[str, date]] = set()
    for item in pick.items:
        name = item.name.strip()
        article = by_id.get(item.news_id)
        if article is None:
            problems.append(f"없는 기사를 가리킨 일정 버림: {name}")
            continue
        parts = (article.title, article.description)
        cited = f"— 「{article.title}」"
        written = WRITTEN_DATE.search(item.date_text)
        written_day = None if written is None else (int(written.group(1)), int(written.group(2)))
        day = _iso_day(item.day)
        if not _in_article(name, *parts):
            problems.append(f"기사에 없는 이름 버림: {name} {cited}")
        elif written_day is None:
            problems.append(f"날짜 꼴이 아닌 날짜 글자 버림: {name} 「{item.date_text}」 {cited}")
        elif written_day not in _article_days(*parts):
            problems.append(f"기사에 없는 날짜 버림: {name} 「{item.date_text}」 {cited}")
        elif day is None:
            problems.append(f"날짜 값을 읽지 못함 버림: {name} {item.day!r} {cited}")
        elif written_day != (day.month, day.day):
            problems.append(f"날짜 값이 날짜 글자와 다름 버림: {name} {day.isoformat()} 「{item.date_text}」 {cited}")
        elif not today <= day <= last_day:
            problems.append(f"볼 기간 밖 버림: {name} {day.isoformat()}")
        elif (compact(name), day) in seen:
            problems.append(f"겹친 일정 버림: {name} {day.isoformat()}")
        else:
            seen.add((compact(name), day))
            where = item.where.strip()
            if where and not _in_article(where, *parts):
                problems.append(f"기사에 없는 「어디서」 뺌: {name} 「{where}」 {cited}")
                where = ""
            detail = " · ".join(part for part in (KIND_LABELS[item.kind], where) if part)
            events.append(SeasonEvent("release", name, day, day, detail, f"{SOURCE} 「{article.title}」"))
    return events, problems


def _written_days(text: str) -> set[tuple[int, int]]:
    return {(int(month), int(day)) for month, day in WRITTEN_DATE.findall(text)}


def _article_days(*parts: str) -> set[tuple[int, int]]:
    return {written for part in parts for written in _written_days(part)}


def _in_article(text: str, *parts: str) -> bool:
    key = compact(text)
    return bool(key) and any(key in compact(part) for part in parts)


def _within(written: tuple[int, int], *, today: date, last_day: date) -> bool:
    month, day = written
    for year in range(today.year, last_day.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if today <= candidate <= last_day:
            return True
    return False


def _iso_day(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None
