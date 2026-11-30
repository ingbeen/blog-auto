from datetime import date, datetime

from blog_auto.season.datago import response_items
from blog_auto.season.events import SeasonEvent

SOURCE = "관광공사 관광정보"


def parse_festivals(text: str) -> tuple[list[SeasonEvent], list[str]]:
    events: list[SeasonEvent] = []
    problems: list[str] = []
    for item in response_items(text):
        title = str(item.get("title") or "").strip()
        start_text = str(item.get("eventstartdate") or "").strip()
        end_text = str(item.get("eventenddate") or "").strip()
        start, end = _day(start_text), _day(end_text)
        if not title or start is None or end is None or end < start:
            problems.append(f"날짜를 읽지 못한 행사: {title} ({start_text} ~ {end_text})")
            continue
        events.append(SeasonEvent("festival", title, start, end, str(item.get("addr1") or "").strip(), SOURCE))
    return events, problems


def _day(text: str) -> date | None:
    try:
        return datetime.strptime(text, "%Y%m%d").date()
    except ValueError:
        return None
