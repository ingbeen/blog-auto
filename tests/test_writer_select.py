"""선정 — 후보 풀은 주제마다 점수 상위, 응답은 id 로 다시 검사 (DESIGN §7.2, D95)."""

import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any, get_args

import pytest

from blog_auto.config import Topic
from blog_auto.db.connection import connect
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.models import RejectedCandidate, SelectedTopic, SelectRejectReason, SelectResult
from blog_auto.writer.select import SELECT_REJECT_REASONS, Candidate, accept_selection, candidate_pool

NOW = "2026-11-18T00:10:00+09:00"
TODAY = date(2026, 11, 18)


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _add(connection: sqlite3.Connection, keyword: str, topic: str, score: float, day: str = "2026-11-18") -> int:
    keyword_id = save_keyword(connection, keyword=keyword, topic=topic, exclusion_reason=None, now=NOW)
    upsert_snapshot(
        connection,
        Snapshot(keyword_id, day, "SEED", 100, 200, "높음", 10, 1.24, score, {}),
    )
    return keyword_id


def test_pool_takes_top_per_topic_not_global_top(connection: sqlite3.Connection) -> None:
    """후보 풀은 주제마다 점수 상위다 — 전체 점수순이면 환율 계열이 풀을 독차지한다 ([실측] 2026-11-18).

    Given: 경제 3개(점수 90 · 80 · 70), 정책 2개(점수 5 · 4), 재테크 1개(점수 3)
    When: 주제마다 2개씩 풀을 만들면
    Then: 경제 2 · 정책 2 · 재테크 1, id 는 c1 부터 차례로, 경제 70 은 빠짐
    """
    for keyword, topic, score in [
        ("엔화환율", "ECONOMY", 90),
        ("환율계산기", "ECONOMY", 80),
        ("바트환율", "ECONOMY", 70),
        ("주휴수당계산기", "POLICY", 5),
        ("퇴직금계산기", "POLICY", 4),
        ("적금계산기", "FINANCE", 3),
    ]:
        _add(connection, keyword, topic, score)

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
    """경계: 볼 일수 밖의 수집은 후보가 아니다 — 오늘 포함 7일이면 7일 전 것은 빠짐.

    Given: 6일 전 수집 키워드와 7일 전 수집 키워드
    When: 7일로 풀을 만들면
    Then: 6일 전 것만
    """
    _add(connection, "근로장려금", "POLICY", 5, day="2026-11-12")
    _add(connection, "연말정산", "POLICY", 9, day="2026-11-11")

    pool = candidate_pool(connection, topics=("policy",), per_topic=5, today=TODAY, days=7)

    assert [c.keyword for c in pool] == ["근로장려금"]


CANDIDATES = [
    Candidate("c1", 1, "엔화환율", "economy", 1, 1, 1.0, 9.0),
    Candidate("c2", 2, "환율", "economy", 1, 1, 1.0, 8.0),
    Candidate("c3", 3, "주휴수당계산기", "policy", 1, 1, 1.0, 7.0),
    Candidate("c4", 4, "적금계산기", "finance", 1, 1, 1.0, 6.0),
]


def _selected(candidate_id: str, fmt: Topic = "economy") -> SelectedTopic:
    return SelectedTopic(id=candidate_id, format=fmt, search_intent=f" {candidate_id} 의도 ", reason="r")


def _accept(*selected: SelectedTopic, rejected: list[str] | None = None, **options: Any) -> tuple[list[str], list[str]]:
    result = SelectResult(
        selected=list(selected),
        rejected=[RejectedCandidate(id=item, reason="policy", note="n") for item in rejected or []],
    )
    picks, problems = accept_selection(
        result, CANDIDATES, count=options.get("count", 3), fixed_format=options.get("fmt")
    )
    return [pick.candidate.id for pick in picks], problems


def test_unknown_and_duplicate_ids_are_dropped() -> None:
    """입력에 없는 id 와 같은 후보를 두 번 고른 것은 버린다.

    Given: c9(없는 id) · c3 · c3
    When: 받아들이면
    Then: c3 하나, 문제 2개
    """
    picks, problems = _accept(_selected("c9"), _selected("c3"), _selected("c3"))

    assert picks == ["c3"]
    assert len(problems) == 2


def test_id_in_both_lists_is_not_written() -> None:
    """선정 · 제외에 같이 있으면 쓰지 않는 쪽이다 (주제 정책 「애매하면 쓰지 않는 쪽」).

    Given: c3 를 고르면서 제외에도 넣은 응답
    When: 받아들이면
    Then: 고른 것 없음
    """
    picks, problems = _accept(_selected("c3"), rejected=["c3"])

    assert picks == []
    assert "제외" in problems[0]


def test_similar_keyword_is_dropped_after_the_first() -> None:
    """띄어쓰기를 빼고 한쪽이 다른 쪽을 품는 키워드(엔화환율 · 환율)는 하나만 쓴다 — 같은 지표 글 두 편 방지.

    Given: c1 엔화환율 · c2 환율 · c3 주휴수당계산기
    When: 받아들이면
    Then: c1 · c3
    """
    picks, problems = _accept(_selected("c1"), _selected("c2"), _selected("c3"))

    assert picks == ["c1", "c3"]
    assert "비슷한 키워드" in problems[0]


def test_extra_picks_beyond_count_are_dropped() -> None:
    """경계: 고를 수를 넘는 것은 앞에서부터 개수만큼만.

    Given: count 2 인데 c1 · c3 · c4 를 고른 응답
    When: 받아들이면
    Then: c1 · c3
    """
    picks, problems = _accept(_selected("c1"), _selected("c3"), _selected("c4"), count=2)

    assert picks == ["c1", "c3"]
    assert len(problems) == 1


def test_fixed_format_overrides_and_intent_is_trimmed() -> None:
    """--format 으로 정한 형식이 응답과 다르면 정한 형식으로 바꾸고 알린다. 검색 의도의 앞뒤 공백은 뗀다.

    Given: finance 로 고정했는데 c4 를 economy 로 고른 응답
    When: 받아들이면
    Then: 형식 finance, 검색 의도 「c4 의도」, 문제 1개
    """
    result = SelectResult(selected=[_selected("c4", "economy")], rejected=[])

    picks, problems = accept_selection(result, CANDIDATES, count=1, fixed_format="finance")

    assert (picks[0].format, picks[0].search_intent) == ("finance", "c4 의도")
    assert len(problems) == 1


def test_reason_table_matches_the_response_codes() -> None:
    """프롬프트의 사유 표와 응답 모델의 사유 코드가 같다 — 한쪽만 늘리면 모델이 모르는 코드를 낸다.

    Given: 사유 표 · 응답 모델의 Literal
    When: 비교하면
    Then: 같은 집합
    """
    assert set(SELECT_REJECT_REASONS) == set(get_args(SelectRejectReason))
