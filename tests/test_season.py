import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from blog_auto.season.events import SeasonEvent, SeasonSourceError
from blog_auto.season.festivals import parse_festivals
from blog_auto.season.schedules import (
    NewsInput,
    ScheduleItem,
    SchedulePick,
    accept_schedules,
    month_queries,
    news_inputs,
)
from blog_auto.season.special_days import merge_special_days, parse_special_days
from blog_auto.season.table import build_table, horizon_last_day

FIXTURES = Path(__file__).parent / "fixtures" / "season"
TODAY = date(2026, 11, 30)
LAST_DAY = date(2027, 1, 10)


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_special_days_accept_a_single_item_object() -> None:
    events = parse_special_days(_fixture("spcde-rest-202612.json"))

    assert [(e.name, e.start, e.end, e.kind) for e in events] == [
        ("기독탄신일", date(2026, 12, 25), date(2026, 12, 25), "holiday")
    ]


def test_special_days_accept_an_item_list() -> None:
    events = parse_special_days(_fixture("spcde-anniversary-202612.json"))

    assert [(e.name, e.start) for e in events] == [
        ("소비자의 날", date(2026, 12, 3)),
        ("무역의 날", date(2026, 12, 5)),
        ("자원봉사자의 날", date(2026, 12, 5)),
        ("원자력 안전 및 진흥의 날", date(2026, 12, 27)),
    ]


def test_special_days_with_an_empty_items_string_are_none() -> None:
    assert parse_special_days(_fixture("spcde-anniversary-202701-empty.json")) == []


def test_solar_terms_keep_their_time() -> None:
    events = parse_special_days(_fixture("spcde-24divisions-202612.json"))

    winter_solstice = next(e for e in events if e.name == "동지")
    assert "05:50" in winter_solstice.detail


def test_the_same_day_from_two_operations_is_listed_once() -> None:
    rest = parse_special_days(_fixture("spcde-rest-202701.json"))
    holidays = parse_special_days(_fixture("spcde-holide-202701.json"))

    merged = merge_special_days([rest, holidays])

    assert [(e.name, e.start) for e in merged] == [("1월1일", date(2027, 1, 1))]


def test_a_failed_result_code_is_a_source_error() -> None:
    body = json.dumps({"response": {"header": {"resultCode": "22", "resultMsg": "LIMITED NUMBER OF SERVICE"}}})

    with pytest.raises(SeasonSourceError, match="LIMITED NUMBER OF SERVICE"):
        parse_special_days(body)


@pytest.mark.parametrize(
    "body",
    [
        {"response": {"header": None}},
        {"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."}, "body": None}},
        {"response": None},
        [],
    ],
)
def test_an_unexpected_response_shape_is_a_source_error(body: Any) -> None:
    with pytest.raises(SeasonSourceError, match="응답 모양"):
        parse_special_days(json.dumps(body))


def test_festivals_take_title_dates_and_address() -> None:
    events, problems = parse_festivals(_fixture("tour-searchfestival2-20261201.json"))

    hwacheon = next(e for e in events if e.name == "얼음나라화천 산천어축제")
    assert (hwacheon.start, hwacheon.end, hwacheon.kind) == (date(2027, 1, 9), date(2027, 1, 31), "festival")
    assert hwacheon.detail.startswith("강원특별자치도 화천군")
    assert len(events) == 52
    assert problems == []


def test_a_festival_with_an_unreadable_date_is_reported_not_kept() -> None:
    item = {"title": "날짜 없는 축제", "eventstartdate": "", "eventenddate": "20261231", "addr1": "서울"}
    body = json.dumps(
        {"response": {"header": {"resultCode": "0000", "resultMsg": "OK"}, "body": {"items": {"item": [item]}}}}
    )

    events, problems = parse_festivals(body)

    assert events == []
    assert problems == ["날짜를 읽지 못한 행사: 날짜 없는 축제 ( ~ 20261231)"]


ARTICLE = NewsInput(
    id="n1",
    title="류승룡·박해준 '정가네' 1월 13일 개봉 확정",
    description="영화 정가네가 2027년 1월 13일 극장에서 관객을 만난다.",
    pub_date="Mon, 30 Nov 2026 09:00:00 +0900",
)


def _item(**fields: Any) -> ScheduleItem:
    values: dict[str, Any] = {
        "news_id": "n1",
        "name": "정가네",
        "day": "2027-01-13",
        "date_text": "1월 13일",
        "where": "극장",
        "kind": "movie",
    }
    values.update(fields)
    return ScheduleItem.model_validate(values)


def _accept(*items: ScheduleItem, last_day: date = date(2027, 1, 31)) -> tuple[list[SeasonEvent], list[str]]:
    return accept_schedules(SchedulePick(items=list(items)), [ARTICLE], today=TODAY, last_day=last_day)


def test_a_schedule_found_in_its_article_is_kept() -> None:
    events, problems = _accept(_item())

    assert [(e.name, e.start, e.kind) for e in events] == [("정가네", date(2027, 1, 13), "release")]
    assert problems == []


def test_a_schedule_whose_date_text_is_not_in_the_article_is_dropped() -> None:
    events, problems = _accept(_item(day="2027-01-14", date_text="1월 14일"))

    assert events == []
    assert problems == ["기사에 없는 날짜 버림: 정가네 「1월 14일」 (n1)"]


def test_a_schedule_whose_name_is_not_in_the_article_is_dropped() -> None:
    events, problems = _accept(_item(name="정가네 2"))

    assert events == []
    assert problems == ["기사에 없는 이름 버림: 정가네 2 (n1)"]


def test_a_schedule_whose_date_disagrees_with_its_date_text_is_dropped() -> None:
    events, problems = _accept(_item(day="2027-01-03"))

    assert events == []
    assert problems == ["날짜 값이 날짜 글자와 다름 버림: 정가네 2027-01-03 「1월 13일」 (n1)"]


@pytest.mark.parametrize(("last_day", "kept"), [(date(2027, 1, 13), True), (date(2027, 1, 12), False)])
def test_a_schedule_after_the_last_day_is_dropped(last_day: date, kept: bool) -> None:
    events, _ = _accept(_item(), last_day=last_day)

    assert bool(events) is kept


def test_a_date_text_inside_a_longer_written_date_is_not_in_the_article() -> None:
    article = NewsInput("n1", "드라마 기프트 11월 5일 첫 방송", "", "p")
    item = _item(name="기프트", day="2027-01-05", date_text="1월 5일", where="", kind="broadcast")

    events, problems = accept_schedules(SchedulePick(items=[item]), [article], today=TODAY, last_day=LAST_DAY)

    assert events == []
    assert problems == ["기사에 없는 날짜 버림: 기프트 「1월 5일」 (n1)"]


def test_an_unreadable_day_drops_only_that_schedule() -> None:
    events, problems = _accept(_item(day="2026-11-31"), _item(name="정가네", day="2027-01-13"))

    assert [(e.name, e.start) for e in events] == [("정가네", date(2027, 1, 13))]
    assert problems == ["날짜 값을 읽지 못함 버림: 정가네 '2026-11-31' (n1)"]


def test_a_where_not_in_the_article_is_left_out_but_the_schedule_is_kept() -> None:
    events, problems = _accept(_item(where="넷플릭스", kind="ott"))

    assert [(e.name, e.detail) for e in events] == [("정가네", "OTT 공개")]
    assert problems == ["기사에 없는 「어디서」 뺌: 정가네 「넷플릭스」 (n1)"]


@pytest.mark.parametrize("where", ["-", "—", "·"])
def test_a_where_with_no_word_characters_is_left_out(where: str) -> None:
    events, problems = _accept(_item(where=where))

    assert [(e.name, e.detail) for e in events] == [("정가네", "영화 개봉")]
    assert problems == [f"기사에 없는 「어디서」 뺌: 정가네 「{where}」 (n1)"]


def test_an_unknown_article_id_is_dropped() -> None:
    events, problems = _accept(_item(news_id="n9"))

    assert events == []
    assert problems == ["모르는 기사 id 버림: n9 (정가네)"]


def test_the_same_schedule_twice_is_kept_once() -> None:
    events, problems = _accept(_item(), _item(name=" 정가네 "))

    assert len(events) == 1
    assert problems == ["겹친 일정 버림: 정가네 2027-01-13"]


def test_only_articles_with_a_written_date_go_to_the_ai() -> None:
    raw = [
        {"title": "<b>정가네</b> 1월 13일 개봉", "description": "", "pubDate": "p1"},
        {"title": "금시세 전망", "description": "오늘 금값은", "pubDate": "p2"},
        {"title": "새 드라마 첫 방송", "description": "오는 12월 5일 첫 방송된다", "pubDate": "p3"},
        {"title": "<b>정가네</b> 1월 13일 개봉", "description": "같은 제목", "pubDate": "p4"},
    ]

    inputs = news_inputs(raw)

    assert [(i.id, i.title) for i in inputs] == [("n1", "정가네 1월 13일 개봉"), ("n2", "새 드라마 첫 방송")]


def test_month_queries_cover_every_month_from_today_to_the_last_day() -> None:
    assert month_queries(("개봉", "공개"), today=TODAY, last_day=LAST_DAY) == [
        "11월 개봉",
        "11월 공개",
        "12월 개봉",
        "12월 공개",
        "1월 개봉",
        "1월 공개",
    ]


def _event(name: str, start: date, end: date | None = None) -> SeasonEvent:
    return SeasonEvent("festival", name, start, end or start, "", "test")


def test_horizon_counts_today_as_its_first_day() -> None:
    assert horizon_last_day(TODAY, 42) == date(2027, 1, 10)


def test_only_events_starting_within_the_horizon_are_candidates() -> None:
    events = [
        _event("어제 시작", date(2026, 11, 29), date(2026, 12, 31)),
        _event("오늘 시작", TODAY),
        _event("마지막 날 시작", LAST_DAY),
        _event("다음 날 시작", date(2027, 1, 11)),
    ]

    rows = build_table(events, today=TODAY, horizon_days=42, lead_min=14, lead_max=21)

    assert sorted(row.event.name for row in rows) == ["마지막 날 시작", "오늘 시작"]


def test_publish_window_is_the_lead_days_before_the_start() -> None:
    rows = build_table([_event("화천", date(2027, 1, 9))], today=TODAY, horizon_days=42, lead_min=14, lead_max=21)

    assert (rows[0].publish_from, rows[0].publish_to, rows[0].late) == (date(2026, 12, 19), date(2026, 12, 26), False)


def test_a_window_already_open_starts_today() -> None:
    rows = build_table([_event("동지", date(2026, 12, 18))], today=TODAY, horizon_days=42, lead_min=14, lead_max=21)

    assert (rows[0].publish_from, rows[0].publish_to, rows[0].late) == (TODAY, date(2026, 12, 4), False)


def test_a_passed_window_is_late_until_the_day_before_the_start() -> None:
    rows = build_table([_event("마켓", date(2026, 12, 11))], today=TODAY, horizon_days=42, lead_min=14, lead_max=21)

    assert (rows[0].publish_from, rows[0].publish_to, rows[0].late) == (TODAY, date(2026, 12, 10), True)


def test_an_event_starting_today_is_late_for_today_only() -> None:
    rows = build_table([_event("오늘", TODAY)], today=TODAY, horizon_days=42, lead_min=14, lead_max=21)

    assert (rows[0].publish_from, rows[0].publish_to, rows[0].late) == (TODAY, TODAY, True)


def test_rows_are_ordered_by_publish_start_then_event_start_then_name() -> None:
    events = [_event("나", date(2027, 1, 9)), _event("가", date(2027, 1, 9)), _event("다", date(2026, 12, 11))]

    rows = build_table(events, today=TODAY, horizon_days=42, lead_min=14, lead_max=21)

    assert [row.event.name for row in rows] == ["다", "가", "나"]
