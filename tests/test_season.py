import json
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, get_args

import httpx
import pytest
from pydantic import SecretStr

from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.collector.http import Api, ApiCaller, ApiResponse, CallLimit
from blog_auto.config import Topic
from blog_auto.season.annual import AnnualItem, AnnualPick, accept_annual
from blog_auto.season.datago import DataGoClient, classify_datago
from blog_auto.season.events import SeasonEvent, SeasonKind, SeasonSourceError
from blog_auto.season.festivals import parse_festivals
from blog_auto.season.schedules import (
    NewsInput,
    ScheduleItem,
    SchedulePick,
    accept_schedules,
    month_queries,
    news_inputs,
)
from blog_auto.season.special_days import fold_long_holidays, merge_special_days, parse_days_off, parse_special_days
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


def test_days_off_are_the_special_days_marked_as_holidays() -> None:
    assert parse_days_off(_fixture("spcde-rest-202612.json")) == {(date(2026, 12, 25), "기독탄신일")}
    assert parse_days_off(_fixture("spcde-24divisions-202612.json")) == set()


def _holiday(name: str, day: date) -> SeasonEvent:
    return SeasonEvent("holiday", name, day, day, "국경일 · 공휴일 · 쉬는 날", "test")


def _fold(
    days_off: set[tuple[date, str]], known_from: date, known_to: date, today: date | None = None
) -> tuple[list[SeasonEvent], list[str]]:
    events = [_holiday(name, day) for day, name in sorted(days_off)]
    return fold_long_holidays(
        events, days_off, today=today or known_from, known_from=known_from, known_to=known_to, min_days=3
    )


def _spans(events: list[SeasonEvent]) -> list[tuple[str, date, date, str]]:
    return sorted((e.name, e.start, e.end, e.detail) for e in events)


def test_recorded_holidays_on_fridays_become_three_day_long_holidays() -> None:
    texts = [_fixture(name) for name in ("spcde-rest-202612.json", "spcde-rest-202701.json")]
    texts.append(_fixture("spcde-24divisions-202612.json"))
    events = merge_special_days([parse_special_days(text) for text in texts])
    days_off = {pair for text in texts for pair in parse_days_off(text)}

    folded, problems = fold_long_holidays(
        events, days_off, today=TODAY, known_from=date(2026, 12, 1), known_to=date(2027, 1, 31), min_days=3
    )

    assert sorted((e.name, e.start, e.end) for e in folded) == [
        ("1월1일 연휴", date(2027, 1, 1), date(2027, 1, 3)),
        ("기독탄신일 연휴", date(2026, 12, 25), date(2026, 12, 27)),
        ("대설", date(2026, 12, 7), date(2026, 12, 7)),
        ("동지", date(2026, 12, 22), date(2026, 12, 22)),
    ]
    assert problems == []


def test_seollal_with_its_substitute_holiday_is_one_four_day_long_holiday() -> None:
    days_off = {
        (date(2027, 2, 6), "설날"),
        (date(2027, 2, 7), "설날"),
        (date(2027, 2, 8), "설날"),
        (date(2027, 2, 9), "대체공휴일"),
    }

    folded, _ = _fold(days_off, date(2027, 2, 1), date(2027, 3, 31))

    assert _spans(folded) == [("설날 연휴", date(2027, 2, 6), date(2027, 2, 9), "쉬는 날 4일")]


def test_three_weekday_holidays_are_a_long_holiday_without_a_weekend() -> None:
    days_off = {(date(2027, 9, 14), "추석"), (date(2027, 9, 15), "추석"), (date(2027, 9, 16), "추석")}

    folded, _ = _fold(days_off, date(2027, 9, 1), date(2027, 10, 31))

    assert _spans(folded) == [("추석 연휴", date(2027, 9, 14), date(2027, 9, 16), "쉬는 날 3일")]


def test_a_single_midweek_holiday_stays_a_single_day() -> None:
    folded, _ = _fold({(date(2027, 5, 5), "어린이날")}, date(2027, 5, 1), date(2027, 6, 30))

    assert [(e.name, e.start, e.end) for e in folded] == [("어린이날", date(2027, 5, 5), date(2027, 5, 5))]


def test_two_holidays_on_one_day_are_both_named() -> None:
    days_off = {(date(2025, 5, 5), "어린이날"), (date(2025, 5, 5), "부처님오신날"), (date(2025, 5, 6), "대체공휴일")}

    folded, _ = _fold(days_off, date(2025, 5, 1), date(2025, 6, 30))

    assert _spans(folded) == [("부처님오신날 · 어린이날 연휴", date(2025, 5, 3), date(2025, 5, 6), "쉬는 날 4일")]


def test_a_long_holiday_reaching_the_last_known_day_is_marked_as_unfinished() -> None:
    folded, _ = _fold({(date(2027, 1, 1), "1월1일")}, date(2026, 12, 1), date(2027, 1, 3))

    assert _spans(folded) == [
        ("1월1일 연휴", date(2027, 1, 1), date(2027, 1, 3), "쉬는 날 3일 이상 — 다음 달 특일을 받으면 확정")
    ]


def test_a_short_run_reaching_the_last_known_day_is_left_for_the_next_month() -> None:
    folded, _ = _fold({(date(2027, 1, 1), "1월1일")}, date(2026, 12, 1), date(2027, 1, 2))

    assert [(e.name, e.start, e.end) for e in folded] == [("1월1일", date(2027, 1, 1), date(2027, 1, 1))]


@pytest.mark.parametrize(
    ("days_off", "known_from", "span"),
    [
        ({(date(2027, 1, 1), "1월1일")}, date(2027, 1, 1), "01-01 ~ 01-03"),
        ({(date(2027, 3, 1), "3ㆍ1절")}, date(2027, 3, 1), "03-01 ~ 03-01"),
    ],
)
def test_days_off_starting_on_the_first_known_day_are_reported_not_made(
    days_off: set[tuple[date, str]], known_from: date, span: str
) -> None:
    folded, problems = _fold(days_off, known_from, known_from + timedelta(days=60))

    assert [e.name for e in folded] == [name for _, name in days_off]
    assert problems == [f"받아 둔 특일의 첫날 앞을 몰라 연휴인지 알 수 없음: {span}"]


def test_days_off_on_the_first_known_day_that_already_started_are_not_reported() -> None:
    folded, problems = _fold(
        {(date(2027, 1, 1), "1월1일")}, date(2027, 1, 1), date(2027, 1, 31), today=date(2027, 1, 2)
    )

    assert [e.name for e in folded] == ["1월1일"]
    assert problems == []


@pytest.mark.parametrize(
    ("today", "names"), [(date(2028, 12, 22), ["기독탄신일 연휴"]), (date(2028, 12, 24), ["기독탄신일"])]
)
def test_a_long_holiday_already_under_way_keeps_its_holidays_as_they_are(today: date, names: list[str]) -> None:
    folded, _ = _fold({(date(2028, 12, 25), "기독탄신일")}, date(2028, 12, 1), date(2029, 1, 31), today=today)

    rows = build_table(folded, today=today, horizon_days=42, lead_min=14, lead_max=21)

    assert [row.event.name for row in rows] == names


@pytest.mark.parametrize(
    ("known_to", "min_days", "message"),
    [(date(2027, 1, 31), 2, "주말"), (date(2026, 11, 30), 3, "첫날")],
)
def test_fold_rejects_a_short_minimum_or_a_reversed_range(known_to: date, min_days: int, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        fold_long_holidays([], set(), today=TODAY, known_from=date(2026, 12, 1), known_to=known_to, min_days=min_days)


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
    assert problems == ["기사에 없는 날짜 버림: 정가네 「1월 14일」 — 「류승룡·박해준 '정가네' 1월 13일 개봉 확정」"]


def test_a_schedule_whose_name_is_not_in_the_article_is_dropped() -> None:
    events, problems = _accept(_item(name="정가네 2"))

    assert events == []
    assert problems == ["기사에 없는 이름 버림: 정가네 2 — 「류승룡·박해준 '정가네' 1월 13일 개봉 확정」"]


def test_a_schedule_whose_date_disagrees_with_its_date_text_is_dropped() -> None:
    events, problems = _accept(_item(day="2027-01-03"))

    assert events == []
    assert problems == [
        "날짜 값이 날짜 글자와 다름 버림: 정가네 2027-01-03 「1월 13일」 "
        "— 「류승룡·박해준 '정가네' 1월 13일 개봉 확정」"
    ]


@pytest.mark.parametrize(("last_day", "kept"), [(date(2027, 1, 13), True), (date(2027, 1, 12), False)])
def test_a_schedule_after_the_last_day_is_dropped(last_day: date, kept: bool) -> None:
    events, _ = _accept(_item(), last_day=last_day)

    assert bool(events) is kept


def test_a_date_text_inside_a_longer_written_date_is_not_in_the_article() -> None:
    article = NewsInput("n1", "드라마 기프트 11월 5일 첫 방송", "", "p")
    item = _item(name="기프트", day="2027-01-05", date_text="1월 5일", where="", kind="broadcast")

    events, problems = accept_schedules(SchedulePick(items=[item]), [article], today=TODAY, last_day=LAST_DAY)

    assert events == []
    assert problems == ["기사에 없는 날짜 버림: 기프트 「1월 5일」 — 「드라마 기프트 11월 5일 첫 방송」"]


SPLIT_ARTICLE = NewsInput("n1", "영화 정가네 개봉은 12월", "5일 시사회 뒤 정한다", "p")


def test_a_month_ending_the_title_and_a_day_starting_the_summary_are_not_a_date_for_the_ai() -> None:
    raw = [{"title": SPLIT_ARTICLE.title, "description": SPLIT_ARTICLE.description, "pubDate": "p"}]

    assert news_inputs(raw, today=TODAY, last_day=LAST_DAY) == []


def test_a_month_ending_the_title_and_a_day_starting_the_summary_are_not_a_date_in_the_article() -> None:
    item = _item(day="2026-12-05", date_text="12월 5일", where="")

    events, problems = accept_schedules(SchedulePick(items=[item]), [SPLIT_ARTICLE], today=TODAY, last_day=LAST_DAY)

    assert events == []
    assert problems == [f"기사에 없는 날짜 버림: 정가네 「12월 5일」 — 「{SPLIT_ARTICLE.title}」"]


def test_a_name_split_between_the_title_and_the_summary_is_not_in_the_article() -> None:
    article = NewsInput("n1", "새 영화 정가", "네 12월 5일 개봉", "p")
    item = _item(day="2026-12-05", date_text="12월 5일", where="")

    events, problems = accept_schedules(SchedulePick(items=[item]), [article], today=TODAY, last_day=LAST_DAY)

    assert events == []
    assert problems == ["기사에 없는 이름 버림: 정가네 — 「새 영화 정가」"]


def test_a_where_split_between_the_title_and_the_summary_is_left_out() -> None:
    article = NewsInput("n1", "정가네 12월 5일 넷플", "릭스 단독 공개", "p")
    item = _item(day="2026-12-05", date_text="12월 5일", where="넷플릭스", kind="ott")

    events, problems = accept_schedules(SchedulePick(items=[item]), [article], today=TODAY, last_day=LAST_DAY)

    assert [(e.name, e.detail) for e in events] == [("정가네", "OTT 공개")]
    assert problems == ["기사에 없는 「어디서」 뺌: 정가네 「넷플릭스」 — 「정가네 12월 5일 넷플」"]


def test_an_unreadable_day_drops_only_that_schedule() -> None:
    events, problems = _accept(_item(day="2026-11-31"), _item(name="정가네", day="2027-01-13"))

    assert [(e.name, e.start) for e in events] == [("정가네", date(2027, 1, 13))]
    assert problems == ["날짜 값을 읽지 못함 버림: 정가네 '2026-11-31' — 「류승룡·박해준 '정가네' 1월 13일 개봉 확정」"]


def test_a_where_not_in_the_article_is_left_out_but_the_schedule_is_kept() -> None:
    events, problems = _accept(_item(where="넷플릭스", kind="ott"))

    assert [(e.name, e.detail) for e in events] == [("정가네", "OTT 공개")]
    assert problems == [
        "기사에 없는 「어디서」 뺌: 정가네 「넷플릭스」 — 「류승룡·박해준 '정가네' 1월 13일 개봉 확정」"
    ]


@pytest.mark.parametrize("where", ["-", "—", "·"])
def test_a_where_with_no_word_characters_is_left_out(where: str) -> None:
    events, problems = _accept(_item(where=where))

    assert [(e.name, e.detail) for e in events] == [("정가네", "영화 개봉")]
    assert problems == [
        f"기사에 없는 「어디서」 뺌: 정가네 「{where}」 — 「류승룡·박해준 '정가네' 1월 13일 개봉 확정」"
    ]


def test_an_unknown_article_id_is_dropped() -> None:
    events, problems = _accept(_item(news_id="n9"))

    assert events == []
    assert problems == ["없는 기사를 가리킨 일정 버림: 정가네"]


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

    inputs = news_inputs(raw, today=TODAY, last_day=date(2027, 1, 31))

    assert [(i.id, i.title) for i in inputs] == [("n1", "정가네 1월 13일 개봉"), ("n2", "새 드라마 첫 방송")]


def _raw(title: str) -> dict[str, str]:
    return {"title": title, "description": "", "pubDate": "p"}


def test_articles_whose_dates_all_fall_outside_the_horizon_do_not_go_to_the_ai() -> None:
    raw = [_raw("지난 11월 5일 개봉"), _raw("1월 20일 공개"), _raw("11월 5일 시사회 뒤 12월 5일 개봉")]

    inputs = news_inputs(raw, today=TODAY, last_day=LAST_DAY)

    assert [i.title for i in inputs] == ["11월 5일 시사회 뒤 12월 5일 개봉"]


@pytest.mark.parametrize("title", ["11월 30일 개봉", "1월 10일 공개"])
def test_the_first_and_last_day_of_the_horizon_are_inside_it(title: str) -> None:
    assert [i.title for i in news_inputs([_raw(title)], today=TODAY, last_day=LAST_DAY)] == [title]


def test_a_written_day_is_inside_the_horizon_only_in_a_year_where_it_exists() -> None:
    raw = [_raw("2월 29일 개봉"), _raw("2월 30일 개봉")]

    inputs = news_inputs(raw, today=date(2027, 12, 20), last_day=date(2028, 3, 5))

    assert [i.title for i in inputs] == ["2월 29일 개봉"]


def test_a_last_day_before_today_is_rejected() -> None:
    with pytest.raises(ValueError, match="마지막 날"):
        news_inputs([_raw("12월 5일 개봉")], today=TODAY, last_day=date(2026, 11, 29))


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


def _gateway(code: str) -> str:
    return json.dumps({"OpenAPI_ServiceResponse": {"cmmMsgHeader": {"errMsg": "E", "returnReasonCode": code}}})


def _normal(code: str, total: int = 0) -> str:
    header = {"resultCode": code, "resultMsg": "NORMAL SERVICE."}
    return json.dumps({"response": {"header": header, "body": {"items": "", "totalCount": total}}})


@pytest.mark.parametrize(
    ("status", "text", "kind"),
    [
        (403, _gateway("30"), FailureKind.AUTH),
        (200, _gateway("22"), FailureKind.LIMIT),
        (429, _gateway("23"), FailureKind.OTHER),
        (200, _normal("00"), None),
        (200, _normal("0000"), None),
        (200, _normal("03"), FailureKind.OTHER),
        (500, "<html>오류</html>", FailureKind.OTHER),
        (403, "Forbidden", FailureKind.AUTH),
    ],
)
def test_data_go_results_split_into_limit_auth_and_other(status: int, text: str, kind: FailureKind | None) -> None:
    assert classify_datago(ApiResponse(status=status, text=text, error=None, failure=None)) == kind


def _data_go(handler: Callable[[httpx.Request], httpx.Response]) -> DataGoClient:
    caller = ApiCaller(
        httpx.Client(transport=httpx.MockTransport(handler)),
        _NoCallLog(),
        {Api.DATA_GO_KR: CallLimit(per_day=100, per_month=None)},
        now=lambda: TODAY_AT,
        known_secrets=(),
        sleep=lambda _: None,
    )
    return DataGoClient(caller, SecretStr("service-key-0001"))


class _NoCallLog:
    def count(self, api: Api, since: Any) -> int:
        return 0

    def record(self, api: Api, **fields: Any) -> None:
        pass


TODAY_AT = datetime(2026, 12, 1, 10, 0, tzinfo=KST)


def test_data_go_pages_are_requested_until_the_total_count_is_covered() -> None:
    pages: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        pages.append(request.url.params["pageNo"])
        return httpx.Response(200, text=_normal("0000", total=150))

    texts = _data_go(handle).festivals(date(2026, 12, 1), date(2027, 1, 11))

    assert (pages, len(texts)) == (["1", "2"], 2)


def test_a_festival_query_sends_its_period_and_the_key() -> None:
    sent: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, text=_normal("0000", total=0))

    _data_go(handle).festivals(date(2026, 12, 1), date(2027, 1, 11))

    params = sent[0].url.params
    assert (params["eventStartDate"], params["eventEndDate"], params["serviceKey"]) == (
        "20261201",
        "20270111",
        "service-key-0001",
    )


def _annual_item(**fields: str) -> AnnualItem:
    values = {
        "key": "bosingak-bell",
        "name": "제야의 종 타종행사",
        "kind": "festival",
        "start": "2027-01-31",
        "end": "2027-02-01",
        "where": "보신각",
        "source": "https://festival.seoul.go.kr/x",
    }
    return AnnualItem.model_validate({**values, **fields})


def _accept_annual(
    *items: AnnualItem, dead: frozenset[str] = frozenset()
) -> tuple[list[tuple[str, SeasonEvent]], list[str]]:
    return accept_annual(
        AnnualPick(items=list(items)),
        cite_label="연례 행사",
        month_from=date(2027, 1, 1),
        month_to=date(2027, 2, 28),
        official_domains=(".go.kr", "kasi.re.kr"),
        url_alive=lambda url: url not in dead,
    )


def test_an_annual_event_from_an_official_page_is_kept_under_its_key_and_year() -> None:
    accepted, problems = _accept_annual(_annual_item())

    [(key, event)] = accepted
    assert (key, event.start, event.end, event.detail, event.source) == (
        "bosingak-bell-2027",
        date(2027, 1, 31),
        date(2027, 2, 1),
        "보신각",
        "연례 행사 https://festival.seoul.go.kr/x",
    )
    assert problems == []


def test_an_annual_event_without_an_end_is_marked_end_unknown() -> None:
    [(_, event)] = _accept_annual(_annual_item(end=""))[0]

    assert (event.end, event.detail) == (date(2027, 1, 31), "보신각 · 끝 날짜 미확인")


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"key": "Bosingak Bell"}, "키 꼴"),
        ({"name": "  "}, "이름이 빈"),
        ({"start": "2027-02-30"}, "시작 날짜를 읽지 못한"),
        ({"end": "곧"}, "끝 날짜를 읽지 못한"),
        ({"start": "2027-03-01", "end": ""}, "찾을 기간 밖"),
        ({"start": "2026-12-31"}, "찾을 기간 밖"),
        ({"end": "2027-01-30"}, "끝이 시작보다 앞"),
        ({"source": "http://festival.seoul.go.kr/x"}, "공식 출처가 아닌"),
        ({"source": "https://news.example.com/x"}, "공식 출처가 아닌"),
    ],
)
def test_an_annual_event_breaking_a_rule_is_dropped_with_its_reason(fields: dict[str, str], problem: str) -> None:
    accepted, problems = _accept_annual(_annual_item(**fields))

    assert accepted == []
    assert len(problems) == 1 and problem in problems[0]


def test_an_annual_event_whose_source_does_not_open_is_dropped() -> None:
    accepted, problems = _accept_annual(_annual_item(), dead=frozenset({"https://festival.seoul.go.kr/x"}))

    assert (accepted, len(problems)) == ([], 1)
    assert "열리지 않는" in problems[0]


def test_the_same_annual_key_twice_in_one_year_is_kept_once() -> None:
    accepted, problems = _accept_annual(_annual_item(), _annual_item(start="2027-02-01", end=""))

    assert [key for key, _ in accepted] == ["bosingak-bell-2027"]
    assert "같은 키" in problems[0]


def test_every_format_is_a_season_kind_so_a_new_format_must_join_the_date_or_money_kinds() -> None:
    assert set(get_args(SeasonKind)) == set(get_args(Topic))
