from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta

import pytest

from blog_auto.config import REPO_ROOT, load_settings
from blog_auto.db.season import SeasonMeasure, SeasonSource, StoredEvent
from blog_auto.season.board import LineState, SeasonBoard, SeasonLine, build_board, event_signature
from blog_auto.season.events import SeasonEvent, SeasonKind

SEASON = load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", REPO_ROOT / "config" / "missing.env").season
TODAY = date(2026, 12, 1)


def _stored(
    name: str,
    start: date,
    *,
    source: SeasonSource = "FESTIVAL",
    kind: SeasonKind = "festival",
    keyword: str | None = None,
    window: tuple[date, date] | None = None,
    day_off: bool | None = None,
) -> StoredEvent:
    event = SeasonEvent(kind, name, start, start, "", "test")
    return StoredEvent(
        source,
        f"{source}-{name}-{start}",
        event,
        day_off=day_off,
        keyword=keyword,
        publish_from=None if window is None else window[0],
        publish_to=None if window is None else window[1],
    )


def _board(
    *stored: StoredEvent,
    written: Sequence[str] = (),
    recent: Sequence[str] = (),
    months: Sequence[date] = (),
    today: date = TODAY,
    measures: Sequence[SeasonMeasure] = (),
) -> SeasonBoard:
    return build_board(
        list(stored),
        today=today,
        config=SEASON,
        special_months=months,
        written=written,
        recent_keywords=recent,
        measures={measure.signature: measure for measure in measures},
    )


def _measured(stored: StoredEvent, score: int | None, rise_lead_days: int | None = None) -> SeasonMeasure:
    return SeasonMeasure(
        signature=event_signature(stored.event),
        terms=(),
        common_name=False,
        measured_at="2026-12-01T09:00:00+09:00",
        term="축제",
        volume=score,
        last_year_term=None,
        last_year_volume=None,
        score=score,
        rise_lead_days=rise_lead_days,
    )


def _line(board: SeasonBoard, name: str) -> SeasonLine:
    return next(line for line in board.lines if line.row.event.name == name)


def _in(days: int) -> date:
    return TODAY + timedelta(days=days)


@pytest.mark.parametrize(("start_in", "state"), [(17, "urgent"), (18, "window")])
def test_an_event_is_urgent_when_its_last_save_day_is_at_most_two_days_away(start_in: int, state: LineState) -> None:
    board = _board(_stored("축제", _in(start_in)))

    assert _line(board, "축제").state == state


@pytest.mark.parametrize(("start_in", "deadline_in", "state"), [(4, 2, "urgent"), (5, 3, "window"), (1, -1, "passed")])
def test_a_late_event_must_be_saved_two_days_before_it_starts(
    start_in: int, deadline_in: int, state: LineState
) -> None:
    line = _line(_board(_stored("마켓", _in(start_in))), "마켓")

    assert (line.row.late, line.deadline, line.state) == (True, _in(deadline_in), state)


def test_the_day_its_window_ends_an_event_falls_back_to_the_late_deadline_instead_of_passing() -> None:
    line = _line(_board(_stored("스케이트장", _in(14))), "스케이트장")

    assert (line.row.late, line.deadline, line.state) == (False, _in(12), "window")


@pytest.mark.parametrize(
    ("rise_lead_days", "window_in"),
    [(5, (15, 22)), (0, (20, 27)), (-2, (20, 27)), (None, (9, 16))],
    ids=["rise_before_start", "rise_on_start", "rise_after_start", "rise_unknown"],
)
def test_a_window_ends_three_days_before_last_years_rise_and_lasts_as_long_as_the_book_window(
    rise_lead_days: int | None, window_in: tuple[int, int]
) -> None:
    event = _stored("축제", _in(30))

    row = _line(_board(event, measures=[_measured(event, 50000, rise_lead_days)]), "축제").row

    assert (row.publish_from, row.publish_to) == (_in(window_in[0]), _in(window_in[1]))


def test_a_rise_measured_without_ai_terms_does_not_move_the_window() -> None:
    event = _stored("청어", _in(30))

    measure = replace(_measured(event, 19790, 5), terms=None)
    row = _line(_board(event, measures=[measure]), "청어").row

    assert (row.publish_from, row.publish_to) == (_in(9), _in(16))


def test_a_manual_window_wins_over_last_years_rise() -> None:
    manual = _stored("제야의 종", _in(30), source="MANUAL", window=(_in(23), _in(28)))

    row = _line(_board(manual, measures=[_measured(manual, 115558, 0)]), "제야의 종").row

    assert (row.publish_from, row.publish_to) == (_in(23), _in(28))


def test_an_event_whose_window_has_not_opened_is_waiting() -> None:
    assert _line(_board(_stored("해돋이", _in(30))), "해돋이").state == "waiting"


@pytest.mark.parametrize(("score", "state"), [(9999, "weak"), (10000, "urgent"), (0, "urgent"), (None, "urgent")])
def test_a_measured_event_below_the_volume_minimum_is_weak_instead_of_urgent(score: int | None, state: str) -> None:
    event = _stored("축제", _in(17))

    line = _line(_board(event, measures=[_measured(event, score)]), "축제")

    assert (line.state, line.measure is not None) == (state, True)


def test_an_event_past_its_last_save_day_is_passed_even_when_weak() -> None:
    event = _stored("마켓", _in(1))

    line = _line(_board(event, measures=[_measured(event, 100)]), "마켓")

    assert (line.deadline < TODAY, line.state) == (True, "passed")


def test_a_measure_without_ai_terms_is_not_judged_weak() -> None:
    event = _stored("축제", _in(17))

    line = _line(_board(event, measures=[replace(_measured(event, 100), terms=None)]), "축제")

    assert line.state == "urgent"


def test_a_weak_event_that_was_written_stays_written() -> None:
    event = _stored("축제", _in(17))

    board = _board(event, written=[event_signature(event.event)], measures=[_measured(event, 100)])

    assert _line(board, "축제").state == "written"


def test_an_event_without_a_measure_keeps_its_date_state() -> None:
    line = _line(_board(_stored("축제", _in(17))), "축제")

    assert (line.state, line.measure) == ("urgent", None)


def test_an_event_linked_to_a_written_keyword_is_written_even_when_urgent() -> None:
    event = _stored("축제", _in(17))

    board = _board(event, written=[event_signature(event.event)])

    assert _line(board, "축제").state == "written"


def test_a_recent_post_keyword_containing_the_event_name_marks_it_written() -> None:
    board = _board(_stored("듄: 파트 3", _in(15), source="NEWS", kind="release"), recent=["듄 파트 3 개봉일"])

    assert _line(board, "듄: 파트 3").state == "written"


def test_a_recent_post_with_the_manual_keyword_marks_it_written() -> None:
    stored = _stored("크리스마스 마켓(광화문 마켓)", _in(10), source="MANUAL", keyword="크리스마스 마켓")

    board = _board(stored, recent=["크리스마스 마켓"])

    assert _line(board, "크리스마스 마켓(광화문 마켓)").state == "written"


def test_a_one_character_name_is_not_matched_inside_other_keywords() -> None:
    board = _board(_stored("설", _in(17), source="SPECIAL_DAY", kind="holiday"), recent=["설계 비용"])

    assert _line(board, "설").state == "urgent"


def test_a_manual_row_wins_over_the_same_event_from_news_and_keeps_its_window() -> None:
    manual = _stored(
        "듄: 파트 3",
        date(2026, 12, 16),
        source="MANUAL",
        kind="release",
        keyword="듄 파트 3 개봉일",
        window=(date(2026, 12, 1), date(2026, 12, 9)),
    )
    news = _stored("듄: 파트 3", date(2026, 12, 16), source="NEWS", kind="release")

    board = _board(news, manual)

    assert [(line.origin, line.keyword, line.deadline) for line in board.lines] == [
        ("MANUAL", "듄 파트 3 개봉일", date(2026, 12, 8))
    ]


def test_a_money_schedule_wins_over_the_same_event_from_the_annual_research() -> None:
    annual = _stored("자동차세 연납 신청", _in(20), source="ANNUAL", kind="seasonal")
    money = _stored("자동차세 연납 신청", _in(20), source="MONEY", kind="policy")

    board = _board(annual, money)

    assert [(line.origin, line.row.event.kind) for line in board.lines] == [("MONEY", "policy")]


def test_only_events_starting_from_today_to_the_last_day_of_the_horizon_are_lines() -> None:
    events = [_stored(name, _in(days)) for name, days in (("어제", -1), ("오늘", 0), ("마지막 날", 41), ("밖", 42))]

    board = _board(*events)

    assert sorted(line.row.event.name for line in board.lines) == ["마지막 날", "오늘"]


def _christmas() -> StoredEvent:
    return _stored("기독탄신일", date(2026, 12, 25), source="SPECIAL_DAY", kind="holiday", day_off=True)


def test_days_off_fold_into_a_long_holiday_when_their_months_were_fetched() -> None:
    board = _board(_christmas(), months=[date(2026, 12, 1), date(2027, 1, 1)])

    assert [line.row.event.name for line in board.lines] == ["기독탄신일 연휴"]


def test_days_off_stay_single_days_when_this_month_was_never_fetched() -> None:
    board = _board(_christmas(), months=[date(2027, 1, 1)])

    assert [line.row.event.name for line in board.lines] == ["기독탄신일"]


def test_lines_are_ordered_by_their_last_save_day() -> None:
    board = _board(_stored("늦게", _in(30)), _stored("먼저", _in(17)), _stored("중간", _in(20)))

    assert [line.row.event.name for line in board.lines] == ["먼저", "중간", "늦게"]


def _seollal(day: date, name: str = "설날") -> StoredEvent:
    return _stored(name, day, source="SPECIAL_DAY", kind="holiday", day_off=True)


def test_days_off_left_in_a_long_holiday_that_already_began_are_under_way_not_offered() -> None:
    days = [
        _seollal(date(2027, 2, 6)),
        _seollal(date(2027, 2, 7)),
        _seollal(date(2027, 2, 8)),
        _seollal(date(2027, 2, 9), "대체공휴일"),
    ]

    board = _board(*days, months=[date(2027, 2, 1)], today=date(2027, 2, 7))

    assert {(line.row.event.start, line.state) for line in board.lines} == {
        (date(2027, 2, 7), "underway"),
        (date(2027, 2, 8), "underway"),
        (date(2027, 2, 9), "underway"),
    }


def test_a_holiday_after_an_ordinary_day_is_not_under_way() -> None:
    board = _board(_seollal(date(2027, 3, 3), "3ㆍ1절 대체공휴일"), today=date(2027, 3, 2))

    assert board.lines[0].state == "passed"
