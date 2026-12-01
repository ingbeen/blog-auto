import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any, get_args

import pytest

from blog_auto.config import REPO_ROOT, Topic, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.models import RejectedCandidate, SelectedTopic, SelectRejectReason, SelectResult
from blog_auto.writer.select import (
    SELECT_REJECT_REASONS,
    Candidate,
    accept_selection,
    candidate_pool,
    select_variables,
)

NOW = "2026-11-18T00:10:00+09:00"
TODAY = date(2026, 11, 18)
FORMATS = load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", REPO_ROOT / "config" / "missing.env").formats
ALL_FORMATS: tuple[Topic, ...] = get_args(Topic)


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _add(connection: sqlite3.Connection, keyword: str, topic: str, increase: float, day: str = "2026-11-18") -> int:
    keyword_id = save_keyword(connection, keyword=keyword, topic=topic, exclusion_reason=None, now=NOW)
    upsert_snapshot(
        connection,
        Snapshot(keyword_id, day, "SEED", 100, 200, "높음", 1.24, increase, False, {}),
    )
    return keyword_id


def test_pool_takes_top_per_topic_not_global_top(connection: sqlite3.Connection) -> None:
    for keyword, topic, increase in [
        ("엔화환율", "ECONOMY", 90),
        ("환율계산기", "ECONOMY", 80),
        ("바트환율", "ECONOMY", 70),
        ("주휴수당계산기", "POLICY", 5),
        ("퇴직금계산기", "POLICY", 4),
        ("적금계산기", "FINANCE", 3),
    ]:
        _add(connection, keyword, topic, increase)

    pool = candidate_pool(connection, topics=("policy", "economy", "finance"), per_topic=2, today=TODAY, days=7)

    assert [(c.id, c.keyword, c.topic) for c in pool] == [
        ("c1", "주휴수당계산기", "policy"),
        ("c2", "퇴직금계산기", "policy"),
        ("c3", "엔화환율", "economy"),
        ("c4", "환율계산기", "economy"),
        ("c5", "적금계산기", "finance"),
    ]
    assert pool[0].monthly_volume == 300


def test_pool_ignores_collections_older_than_the_window(connection: sqlite3.Connection) -> None:
    _add(connection, "근로장려금", "POLICY", 5, day="2026-11-12")
    _add(connection, "연말정산", "POLICY", 9, day="2026-11-11")

    pool = candidate_pool(connection, topics=("policy",), per_topic=5, today=TODAY, days=7)

    assert [c.keyword for c in pool] == ["근로장려금"]


def test_candidates_for_the_ai_show_a_tiny_decline_as_zero_not_minus_zero() -> None:
    candidate = Candidate("c1", 1, "근로장려금", "policy", 100, 0.997, -0.3, False)

    variables = select_variables(
        [candidate],
        count=1,
        today=TODAY,
        recent=[],
        topic_policy="정책",
        formats=FORMATS,
        fixed_format=None,
        choosable=ALL_FORMATS,
    )

    assert '"growth": "+0%"' in variables["candidates_json"]
    assert '"search_increase": 0' in variables["candidates_json"]


def test_only_choosable_formats_are_offered_to_the_ai() -> None:
    candidate = Candidate("c1", 1, "근로장려금", "policy", 100, 1.2, 30.0, True)

    variables = select_variables(
        [candidate],
        count=1,
        today=TODAY,
        recent=[],
        topic_policy="정책",
        formats=FORMATS,
        fixed_format=None,
        choosable=("policy", "economy"),
    )

    assert variables["formats"].splitlines() == [
        f"- policy: {FORMATS['policy'].description}",
        f"- economy: {FORMATS['economy'].description}",
    ]


CANDIDATES = [
    Candidate("c1", 1, "엔화환율", "economy", 1, 1.0, 9.0, False),
    Candidate("c2", 2, "환율", "economy", 1, 1.0, 8.0, False),
    Candidate("c3", 3, "주휴수당계산기", "policy", 1, 1.0, 7.0, False),
    Candidate("c4", 4, "적금계산기", "finance", 1, 1.0, 6.0, False),
]


def _selected(candidate_id: str, fmt: Topic = "economy") -> SelectedTopic:
    return SelectedTopic(id=candidate_id, format=fmt, search_intent=f" {candidate_id} 의도 ", reason="r")


def _accept(*selected: SelectedTopic, rejected: list[str] | None = None, **options: Any) -> tuple[list[str], list[str]]:
    result = SelectResult(
        selected=list(selected),
        rejected=[RejectedCandidate(id=item, reason="policy", note="n") for item in rejected or []],
    )
    picks, problems = accept_selection(
        result,
        CANDIDATES,
        count=options.get("count", 3),
        fixed_format=options.get("fmt"),
        choosable=options.get("choosable", ALL_FORMATS),
    )
    return [pick.candidate.id for pick in picks], problems


def test_unknown_and_duplicate_ids_are_dropped() -> None:
    picks, problems = _accept(_selected("c9"), _selected("c3"), _selected("c3"))

    assert picks == ["c3"]
    assert len(problems) == 2


def test_id_in_both_lists_is_not_written() -> None:
    picks, problems = _accept(_selected("c3"), rejected=["c3"])

    assert picks == []
    assert "제외" in problems[0]


def test_similar_keyword_is_dropped_after_the_first() -> None:
    picks, problems = _accept(_selected("c1"), _selected("c2"), _selected("c3"))

    assert picks == ["c1", "c3"]
    assert "비슷한 키워드" in problems[0]


def test_extra_picks_beyond_count_are_dropped() -> None:
    picks, problems = _accept(_selected("c1"), _selected("c3"), _selected("c4"), count=2)

    assert picks == ["c1", "c3"]
    assert len(problems) == 1


def test_fixed_format_overrides_and_intent_is_trimmed() -> None:
    result = SelectResult(selected=[_selected("c4", "economy")], rejected=[])

    picks, problems = accept_selection(result, CANDIDATES, count=1, fixed_format="finance", choosable=ALL_FORMATS)

    assert (picks[0].format, picks[0].search_intent) == ("finance", "c4 의도")
    assert len(problems) == 1


def test_a_format_outside_the_choosable_ones_falls_back_to_the_candidate_topic() -> None:
    result = SelectResult(selected=[_selected("c3", "finance")], rejected=[])

    picks, problems = accept_selection(result, CANDIDATES, count=1, fixed_format=None, choosable=("policy", "economy"))

    assert picks[0].format == "policy"
    assert len(problems) == 1
    assert "finance" in problems[0] and "policy" in problems[0]


def test_reason_table_matches_the_response_codes() -> None:
    assert set(SELECT_REJECT_REASONS) == set(get_args(SelectRejectReason))
