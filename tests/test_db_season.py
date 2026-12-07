import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from blog_auto.db.connection import connect
from blog_auto.db.keywords import ensure_keyword, set_keyword_status
from blog_auto.db.season import (
    SeasonMeasure,
    SeasonSource,
    StoredEvent,
    events_starting,
    link_keyword,
    replace_events,
    save_measure,
    save_terms,
    season_measures,
    upsert_events,
    written_signatures,
)
from blog_auto.season.events import SeasonEvent

NOW = "2026-12-01T10:00:00+09:00"
LATER = "2026-12-08T10:00:00+09:00"


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _stored(source: SeasonSource, name: str, start: date) -> StoredEvent:
    return StoredEvent(source, f"{name}-{start}", SeasonEvent("festival", name, start, start, "", "test"))


def _names(connection: sqlite3.Connection) -> list[tuple[str, str]]:
    stored = events_starting(connection, start_from=date(2026, 1, 1), start_to=date(2027, 12, 31))
    return [(item.source, item.event.name) for item in stored]


def test_replacing_a_source_period_leaves_other_sources_and_other_days_alone(connection: sqlite3.Connection) -> None:
    upsert_events(
        connection,
        [
            _stored("FESTIVAL", "취소된 축제", date(2026, 12, 10)),
            _stored("FESTIVAL", "다음 달 축제", date(2027, 1, 20)),
            _stored("ANNUAL", "제야의 종", date(2026, 12, 31)),
        ],
        now=NOW,
    )

    replace_events(
        connection,
        "FESTIVAL",
        start_from=date(2026, 12, 1),
        start_to=date(2026, 12, 31),
        events=[_stored("FESTIVAL", "새 축제", date(2026, 12, 12))],
        now=LATER,
    )

    assert _names(connection) == [("FESTIVAL", "새 축제"), ("ANNUAL", "제야의 종"), ("FESTIVAL", "다음 달 축제")]


def test_replacing_refuses_an_event_outside_its_period(connection: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="밖의 일정"):
        replace_events(
            connection,
            "FESTIVAL",
            start_from=date(2026, 12, 1),
            start_to=date(2026, 12, 31),
            events=[_stored("FESTIVAL", "1월 축제", date(2027, 1, 2))],
            now=NOW,
        )


def test_the_same_key_seen_again_moves_to_its_new_date_and_keeps_when_it_was_first_seen(
    connection: sqlite3.Connection,
) -> None:
    first = StoredEvent(
        "NEWS", "정가네", SeasonEvent("release", "정가네", date(2027, 1, 13), date(2027, 1, 13), "", "a")
    )
    moved = StoredEvent(
        "NEWS", "정가네", SeasonEvent("release", "정가네", date(2027, 1, 20), date(2027, 1, 20), "", "b")
    )
    upsert_events(connection, [first], now=NOW)

    upsert_events(connection, [moved], now=LATER)

    row = connection.execute("SELECT START_ON, FIRST_SEEN_AT, UPDATED_AT FROM season_events").fetchone()
    assert tuple(row) == ("2027-01-20", NOW, LATER)


@pytest.mark.parametrize(("status", "written"), [("NEW", False), ("USED", True), ("SKIPPED", True)])
def test_a_linked_event_counts_as_written_only_after_its_keyword_was_used_or_skipped(
    connection: sqlite3.Connection, status: str, written: bool
) -> None:
    keyword_id = ensure_keyword(connection, keyword="크리스마스 연휴", topic="HOLIDAY", now=NOW)
    link_keyword(connection, keyword_id, "holiday|기독탄신일연휴|2026-12-25")
    set_keyword_status(connection, keyword_id, status=status, reason=None, now=NOW)

    assert ("holiday|기독탄신일연휴|2026-12-25" in written_signatures(connection)) is written


def test_linking_a_missing_keyword_is_an_invariant_violation(connection: sqlite3.Connection) -> None:
    with pytest.raises(RuntimeError, match="내부 불변조건 위반"):
        link_keyword(connection, 999, "holiday|x|2026-12-25")


def test_a_new_measure_keeps_the_terms_asked_before_and_a_new_answer_keeps_the_measure(
    connection: sqlite3.Connection,
) -> None:
    save_terms(connection, "sig", ("화천 산천어축제",), common_name=False, now=NOW)
    save_measure(
        connection,
        "sig",
        term="화천산천어축제",
        volume=34410,
        last_year_term="화천산천어축제",
        last_year_volume=172050,
        score=172050,
        rise_lead_days=-2,
        raw={"terms": {"화천산천어축제": 34410}},
        now=LATER,
    )
    save_terms(connection, "sig", ("산천어축제",), common_name=True, now=LATER)

    assert season_measures(connection) == {
        "sig": SeasonMeasure(
            "sig", ("산천어축제",), True, LATER, "화천산천어축제", 34410, "화천산천어축제", 172050, 172050, -2
        )
    }


def test_a_measure_without_terms_asked_reads_back_as_not_asked(connection: sqlite3.Connection) -> None:
    save_measure(
        connection,
        "sig",
        term=None,
        volume=None,
        last_year_term=None,
        last_year_volume=None,
        score=None,
        rise_lead_days=None,
        raw={},
        now=NOW,
    )

    assert (season_measures(connection)["sig"].terms, season_measures(connection)["sig"].common_name) == (None, None)
