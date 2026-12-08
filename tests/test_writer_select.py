import json
import sqlite3
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any, get_args

import pytest

from blog_auto.agent.prompts import render_prompt
from blog_auto.config import REPO_ROOT, Topic, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.db.season import SeasonMeasure
from blog_auto.models import RejectedCandidate, SelectedTopic, SelectRejectReason, SelectResult
from blog_auto.season.board import LineState, SeasonBoard, SeasonLine
from blog_auto.season.events import SeasonEvent, SeasonKind
from blog_auto.season.table import SeasonRow
from blog_auto.writer.select import (
    SELECT_REJECT_REASONS,
    Candidate,
    SeasonInfo,
    accept_selection,
    candidate_pool,
    season_pool,
    select_variables,
)

NOW = "2026-11-18T00:10:00+09:00"
TODAY = date(2026, 11, 18)
SETTINGS = load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", REPO_ROOT / "config" / "missing.env")
FORMATS = SETTINGS.formats
THEMES = SETTINGS.blog.themes
ALL_FORMATS: tuple[Topic, ...] = get_args(Topic)


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _add(
    connection: sqlite3.Connection,
    keyword: str,
    topic: str,
    increase: float | None,
    day: str = "2026-11-18",
    *,
    volume: int = 300,
    rising: bool | None = False,
    excluded: str | None = None,
) -> int:
    keyword_id = save_keyword(connection, keyword=keyword, topic=topic, exclusion_reason=excluded, now=NOW)
    upsert_snapshot(
        connection,
        Snapshot(keyword_id, day, "SEED", 100, volume - 100, "높음", 1.24, increase, bool(rising), {}),
    )
    if rising is None:
        connection.execute("UPDATE keyword_snapshots SET RISING = NULL WHERE KEYWORD_ID = ?", (keyword_id,))
    return keyword_id


def _pool(
    connection: sqlite3.Connection,
    topics: tuple[Topic, ...],
    per_topic: int,
    *,
    evergreen_topics: tuple[Topic, ...] = ("policy",),
    skip_terms: tuple[str, ...] = (),
) -> list[tuple[str, str, bool]]:
    pool = candidate_pool(
        connection,
        topics=topics,
        per_topic=per_topic,
        today=TODAY,
        days=7,
        evergreen_topics=evergreen_topics,
        skip_terms=skip_terms,
    )
    return [(c.id, c.keyword, c.evergreen) for c in pool]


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

    pool = candidate_pool(
        connection,
        topics=("policy", "economy", "finance"),
        per_topic=2,
        today=TODAY,
        days=7,
        evergreen_topics=(),
        skip_terms=(),
    )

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

    pool = candidate_pool(
        connection, topics=("policy",), per_topic=5, today=TODAY, days=7, evergreen_topics=(), skip_terms=()
    )

    assert [c.keyword for c in pool] == ["근로장려금"]


def test_evergreen_candidates_are_the_largest_monthly_volumes_after_the_trend_pool(
    connection: sqlite3.Connection,
) -> None:
    _add(connection, "근로장려금", "POLICY", 3000, rising=True)
    _add(connection, "연말정산", "POLICY", 500)
    _add(connection, "에너지바우처", "POLICY", -50, volume=78_700)
    _add(connection, "고용보험", "POLICY", 10, volume=81_700)
    _add(connection, "문화누리카드", "POLICY", None, volume=148_900, rising=None)

    pool = _pool(connection, ("policy",), 2)

    assert pool == [
        ("c1", "근로장려금", False),
        ("c2", "연말정산", False),
        ("c3", "문화누리카드", True),
        ("c4", "고용보험", True),
    ]


def test_evergreen_candidates_leave_out_keywords_already_in_the_trend_pool(connection: sqlite3.Connection) -> None:
    _add(connection, "연말정산", "POLICY", 800, volume=900_000)
    _add(connection, "고용보험", "POLICY", None, volume=81_700)

    pool = _pool(connection, ("policy",), 1)

    assert pool == [("c1", "연말정산", False), ("c2", "고용보험", True)]


def test_evergreen_candidates_leave_out_rising_not_new_and_old_keywords(connection: sqlite3.Connection) -> None:
    _add(connection, "근로장려금", "POLICY", 5000, rising=True)
    _add(connection, "국가장학금", "POLICY", 4000, volume=800_000, rising=True)
    _add(connection, "청년도약계좌", "POLICY", None, volume=700_000, excluded="제외 키워드: 선거")
    _add(connection, "자녀장려금", "POLICY", None, day="2026-11-11", volume=600_000)
    _add(connection, "고용보험", "POLICY", None, volume=81_700)

    pool = _pool(connection, ("policy",), 1)

    assert pool == [("c1", "근로장려금", False), ("c2", "고용보험", True)]


def test_evergreen_candidates_skip_terms_ignoring_spaces_but_not_other_words(connection: sqlite3.Connection) -> None:
    _add(connection, "근로장려금", "POLICY", 3000, rising=True)
    _add(connection, "퇴직금계산기", "POLICY", None, volume=400_000)
    _add(connection, "건강보험료조회", "POLICY", None, volume=300_000)
    _add(connection, "주휴수당 계산 기", "POLICY", None, volume=200_000)
    _add(connection, "소득세계산법", "POLICY", None, volume=10_000)

    pool = _pool(connection, ("policy",), 1, skip_terms=("계산기", "조회"))

    assert [keyword for _, keyword, evergreen in pool if evergreen] == ["소득세계산법"]


def test_evergreen_candidates_come_only_from_evergreen_topics(connection: sqlite3.Connection) -> None:
    _add(connection, "근로장려금", "POLICY", 3000, rising=True)
    _add(connection, "고용보험", "POLICY", None, volume=81_700)
    _add(connection, "주담대금리", "REALESTATE", 3000, rising=True)
    _add(connection, "부동산경매", "REALESTATE", None, volume=500_000)

    pool = _pool(connection, ("policy", "realestate"), 1)

    assert [keyword for _, keyword, evergreen in pool if evergreen] == ["고용보험"]


def test_candidates_for_the_ai_show_a_tiny_decline_as_zero_not_minus_zero() -> None:
    candidate = Candidate("c1", 1, "근로장려금", "policy", 100, 0.997, -0.3, False)

    variables = select_variables(
        [candidate],
        count=1,
        today=TODAY,
        recent=[],
        topic_policy="정책",
        formats=FORMATS,
        themes=THEMES,
        fixed_format=None,
        choosable=ALL_FORMATS,
        season_max=0,
        money_max=0,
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
        themes=THEMES,
        fixed_format=None,
        choosable=("policy", "economy"),
        season_max=0,
        money_max=0,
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
    return SelectedTopic(id=candidate_id, format=fmt, search_intent=f" {candidate_id} 의도 ", reason="r", theme=None)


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
        season_max=options.get("season_max", 0),
        money_max=options.get("money_max", 0),
        themes=THEMES,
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

    picks, problems = accept_selection(
        result,
        CANDIDATES,
        count=1,
        fixed_format="finance",
        choosable=ALL_FORMATS,
        season_max=0,
        money_max=0,
        themes=THEMES,
    )

    assert (picks[0].format, picks[0].search_intent) == ("finance", "c4 의도")
    assert len(problems) == 1


def test_a_format_outside_the_choosable_ones_falls_back_to_the_candidate_topic() -> None:
    result = SelectResult(selected=[_selected("c3", "finance")], rejected=[])

    picks, problems = accept_selection(
        result,
        CANDIDATES,
        count=1,
        fixed_format=None,
        choosable=("policy", "economy"),
        season_max=0,
        money_max=0,
        themes=THEMES,
    )

    assert picks[0].format == "policy"
    assert len(problems) == 1
    assert "finance" in problems[0] and "policy" in problems[0]


def test_reason_table_matches_the_response_codes() -> None:
    assert set(SELECT_REJECT_REASONS) == set(get_args(SelectRejectReason))


def _season(candidate_id: str, name: str, *, kind: SeasonKind = "festival", keyword: str | None = None) -> Candidate:
    info = SeasonInfo(
        signature=f"{kind}|{name}|2026-12-16",
        kind=kind,
        start=date(2026, 12, 16),
        end=date(2026, 12, 16),
        deadline=date(2026, 11, 20),
        urgent=True,
        late=False,
        detail="",
        origin="뉴스",
        keyword=keyword,
        search_term=None,
        volume=None,
    )
    return Candidate(candidate_id, None, name, kind, None, None, None, False, season=info)


def _season_pick(
    candidates: list[Candidate], *selected: SelectedTopic, season_max: int = 1, money_max: int = 1
) -> tuple[list[tuple[str, str, str]], list[str]]:
    result = SelectResult(selected=list(selected), rejected=[])
    picks, problems = accept_selection(
        result,
        candidates,
        count=3,
        fixed_format=None,
        choosable=("policy",),
        season_max=season_max,
        money_max=money_max,
        themes=THEMES,
    )
    return [(pick.candidate.id, pick.candidate.keyword, pick.format) for pick in picks], problems


def _chosen(candidate_id: str, keyword: str | None, fmt: Topic = "festival", theme: str | None = None) -> SelectedTopic:
    return SelectedTopic(id=candidate_id, format=fmt, search_intent="의도", reason="r", keyword=keyword, theme=theme)


def test_season_picks_beyond_the_season_limit_are_dropped() -> None:
    candidates = [_season("s1", "서울빛초롱축제"), _season("s2", "화천 산천어축제")]

    picks, problems = _season_pick(
        candidates, _chosen("s1", "서울빛초롱축제", theme="국내여행"), _chosen("s2", "산천어축제", theme="국내여행")
    )

    assert [pick[0] for pick in picks] == ["s1"]
    assert "시즌 글 상한 1편" in problems[0]


def test_a_season_pick_takes_its_event_kind_as_its_format() -> None:
    picks, problems = _season_pick([_season("s1", "서울빛초롱축제")], _chosen("s1", "서울빛초롱축제", "policy"))

    assert picks == [("s1", "서울빛초롱축제", "festival")]
    assert "policy → festival" in problems[0]


def test_a_season_pick_uses_the_search_keyword_the_ai_gave() -> None:
    picks, problems = _season_pick(
        [_season("s1", "듄: 파트 3", kind="release")], _chosen("s1", "듄 파트3 개봉일", "release", "영화")
    )

    assert (picks, problems) == ([("s1", "듄 파트3 개봉일", "release")], [])


@pytest.mark.parametrize("given", [None, "듄: 파트3", "개봉일" * 11])
def test_a_missing_or_malformed_season_keyword_falls_back_to_the_name_without_punctuation(given: str | None) -> None:
    picks, problems = _season_pick([_season("s1", "듄: 파트 3", kind="release")], _chosen("s1", given, "release"))

    assert picks == [("s1", "듄 파트 3", "release")]
    assert "일정 이름으로" in problems[0]


def test_a_manual_keyword_is_used_whatever_the_ai_gave() -> None:
    candidate = _season("s1", "크리스마스 마켓(광화문 마켓)", keyword="크리스마스 마켓")

    picks, problems = _season_pick([candidate], _chosen("s1", "광화문 마켓"))

    assert picks == [("s1", "크리스마스 마켓", "festival")]
    assert "손 표 키워드로" in problems[0]


def test_a_season_pick_is_compared_with_other_picks_by_its_chosen_keyword() -> None:
    candidates = [Candidate("c1", 1, "크리스마스", "policy", 1, 1.0, 9.0, True), _season("s1", "기독탄신일 연휴")]

    picks, problems = _season_pick(
        candidates, _chosen("c1", None, "policy"), _chosen("s1", "크리스마스 연휴", "holiday")
    )

    assert [pick[0] for pick in picks] == ["c1"]
    assert "비슷한 키워드" in problems[0]


def _line(
    name: str,
    state: LineState,
    deadline_in: int,
    measure: SeasonMeasure | None = None,
    *,
    kind: SeasonKind = "festival",
) -> SeasonLine:
    start = TODAY + timedelta(days=20)
    event = SeasonEvent(kind, name, start, start, "", "test")
    row = SeasonRow(event, TODAY, start - timedelta(days=14), False)
    signature = f"{kind}|{name}|{start}"
    return SeasonLine(row, "FESTIVAL", None, TODAY + timedelta(days=deadline_in), state, signature, measure)


def test_a_season_candidate_shows_the_ai_its_measured_term_and_volume() -> None:
    measure = SeasonMeasure("sig", ("화천 산천어축제",), False, "t", "화천산천어축제", 34410, None, None, 172050, None)
    board = SeasonBoard(
        TODAY, (_line("얼음나라화천 산천어축제", "urgent", 1, measure), _line("약한 축제", "weak", 1)), ()
    )

    [candidate] = season_pool(board, window_max=5, season_max=1, money_max=1)
    variables = select_variables(
        [candidate],
        count=1,
        today=TODAY,
        recent=[],
        topic_policy="정책",
        formats=FORMATS,
        themes=THEMES,
        fixed_format=None,
        choosable=("policy",),
        season_max=1,
        money_max=1,
    )

    [view] = json.loads(variables["candidates_json"])
    assert (view["season"]["search_term"], view["season"]["volume"]) == ("화천산천어축제", 172050)


@pytest.mark.parametrize(("terms", "score"), [(("검색어",), 9), (None, 172050), (("검색어",), None)])
def test_a_season_candidate_hides_a_volume_that_cannot_judge(terms: tuple[str, ...] | None, score: int | None) -> None:
    measure = SeasonMeasure("sig", terms, False, "t", "검색어", score, None, None, score, None)

    [candidate] = season_pool(
        SeasonBoard(TODAY, (_line("축제", "urgent", 1, measure),), ()), window_max=5, season_max=1, money_max=1
    )

    assert candidate.season is not None
    assert (candidate.season.volume, candidate.season.search_term) == (None, None)


def test_the_season_pool_takes_urgent_lines_then_a_limited_number_of_window_lines() -> None:
    board = SeasonBoard(
        TODAY,
        (
            _line("기간 안 1", "window", 1),
            _line("급함", "urgent", 2),
            _line("기간 안 2", "window", 3),
            _line("작성됨", "written", 1),
            _line("늦어도 지남", "passed", -1),
            _line("기다림", "waiting", 9),
        ),
        (),
    )

    pool = season_pool(board, window_max=1, season_max=1, money_max=1)

    assert [(c.id, c.keyword, c.season is not None and c.season.urgent) for c in pool] == [
        ("s1", "급함", True),
        ("s2", "기간 안 1", False),
    ]


def test_the_season_pool_counts_window_lines_separately_for_money_schedules() -> None:
    board = SeasonBoard(
        TODAY,
        (
            _line("기간 안 축제 1", "window", 1),
            _line("기간 안 축제 2", "window", 2),
            _line("연말정산 간소화", "window", 3, kind="policy"),
        ),
        (),
    )

    pool = season_pool(board, window_max=1, season_max=1, money_max=1)

    assert [c.keyword for c in pool] == ["기간 안 축제 1", "연말정산 간소화"]


@pytest.mark.parametrize(("season_max", "money_max", "names"), [(0, 1, ["자동차세 연납"]), (1, 0, ["축제"])])
def test_the_season_pool_leaves_out_the_group_whose_limit_is_zero(
    season_max: int, money_max: int, names: list[str]
) -> None:
    board = SeasonBoard(TODAY, (_line("축제", "urgent", 1), _line("자동차세 연납", "urgent", 1, kind="policy")), ())

    pool = season_pool(board, window_max=5, season_max=season_max, money_max=money_max)

    assert [c.keyword for c in pool] == names


@pytest.mark.parametrize(
    ("season_max", "picked", "dropped"),
    [
        (1, ["s1", "s2"], ["재테크 · 정책 일정 글 상한 1편 초과 버림: s3 부가세 확정신고"]),
        (
            0,
            ["s2"],
            [
                "시즌 글 상한 0편 초과 버림: s1 서울빛초롱축제",
                "재테크 · 정책 일정 글 상한 1편 초과 버림: s3 부가세 확정신고",
            ],
        ),
    ],
)
def test_money_schedules_and_other_season_picks_have_separate_limits(
    season_max: int, picked: list[str], dropped: list[str]
) -> None:
    candidates = [
        _season("s1", "서울빛초롱축제"),
        _season("s2", "자동차세 연납", kind="policy"),
        _season("s3", "부가세 확정신고", kind="policy"),
    ]

    picks, problems = _season_pick(
        candidates,
        _chosen("s1", "서울빛초롱축제", theme="국내여행"),
        _chosen("s2", "자동차세 연납", "policy"),
        _chosen("s3", "부가세 확정신고", "policy"),
        season_max=season_max,
        money_max=1,
    )

    assert [pick[0] for pick in picks] == picked
    assert problems == dropped


@pytest.mark.parametrize(("kind", "limits"), [("festival", (1, 0)), ("policy", (0, 1))])
def test_each_season_limit_is_offered_only_when_its_kind_of_candidate_exists(
    kind: SeasonKind, limits: tuple[int, int]
) -> None:
    variables = select_variables(
        [_season("s1", "일정", kind=kind)],
        count=2,
        today=TODAY,
        recent=[],
        topic_policy="정책",
        formats=FORMATS,
        themes=THEMES,
        fixed_format=None,
        choosable=("policy",),
        season_max=1,
        money_max=1,
    )

    assert (variables["season_max"], variables["money_max"]) == limits
    assert "7. **시즌 후보**" in render_prompt("select.md", **variables)


@pytest.mark.parametrize(("with_season", "season_max"), [(False, 0), (True, 1)])
def test_the_season_rule_is_offered_only_when_season_candidates_exist(with_season: bool, season_max: int) -> None:
    candidates = [Candidate("c1", 1, "근로장려금", "policy", 100, 1.2, 30.0, True)]
    if with_season:
        candidates.append(_season("s1", "서울빛초롱축제"))

    variables = select_variables(
        candidates,
        count=1,
        today=TODAY,
        recent=[],
        topic_policy="정책",
        formats=FORMATS,
        themes=THEMES,
        fixed_format=None,
        choosable=("policy",),
        season_max=1,
        money_max=1,
    )

    assert variables["season_max"] == season_max
    assert ("- festival:" in variables["formats"]) is with_season


def test_a_fallback_keyword_longer_than_the_limit_drops_the_season_pick() -> None:
    name = "2026 대한민국 대표 겨울 빛 축제 「서울 크리스마스 마켓 in 광화문」 개막 행사"

    picks, problems = _season_pick([_season("s1", name)], _chosen("s1", "듄: 파트3!"))

    assert picks == []
    assert "시즌 키워드를 만들 수 없어 버림" in problems[0]


def _themes_of(
    candidates: list[Candidate], *selected: SelectedTopic, fixed_format: Topic | None = None
) -> tuple[list[tuple[Topic, str | None]], list[str]]:
    result = SelectResult(selected=list(selected), rejected=[])
    picks, problems = accept_selection(
        result,
        candidates,
        count=3,
        fixed_format=fixed_format,
        choosable=ALL_FORMATS,
        season_max=1,
        money_max=1,
        themes=THEMES,
    )
    return [(pick.format, pick.theme) for pick in picks], problems


def test_a_theme_from_the_format_list_is_kept() -> None:
    candidate = _season("s1", "신의 구슬", kind="release")

    picked, problems = _themes_of([candidate], _chosen("s1", "신의 구슬 방송", "release", " 드라마 "))

    assert (picked, problems) == ([("release", "드라마")], [])


def test_a_theme_with_spaces_around_the_middle_dot_matches_the_list() -> None:
    candidate = _season("s1", "문구전 2026 겨울", kind="festival")

    picked, problems = _themes_of([candidate], _chosen("s1", "문구전", "festival", "공연 · 전시"))

    assert (picked, problems) == ([("festival", "공연·전시")], [])


@pytest.mark.parametrize("given", ["스타·연예인", None])
def test_a_theme_outside_the_list_or_missing_falls_back_to_the_first_one(given: str | None) -> None:
    candidate = _season("s1", "청어", kind="release")

    picked, problems = _themes_of([candidate], _chosen("s1", "청어 개봉일", "release", given))

    assert picked == [("release", THEMES["release"][0])]
    assert "글 주제" in problems[0]


def test_a_theme_is_judged_against_the_format_the_pick_ends_up_with() -> None:
    candidate = _season("s1", "광화문 마켓", kind="festival")

    picked, problems = _themes_of([candidate], _chosen("s1", "광화문 마켓", "release", "영화"))

    assert picked == [("festival", THEMES["festival"][0])]
    assert any("「영화」" in problem for problem in problems)


@pytest.mark.parametrize(("given", "problem_count"), [(None, 0), ("비즈니스·경제", 1)])
def test_a_format_without_a_theme_list_keeps_the_category_default(given: str | None, problem_count: int) -> None:
    picked, problems = _themes_of(
        [Candidate("c3", 3, "주휴수당계산기", "policy", 1, 1.0, 7.0, False)],
        SelectedTopic(id="c3", format="policy", search_intent="의도", reason="r", theme=given),
    )

    assert (picked, len(problems)) == ([("policy", None)], problem_count)


@pytest.mark.parametrize(
    ("with_season", "lines"), [(False, []), (True, ['- festival: ["국내여행", "공연·전시", "음악"]'])]
)
def test_theme_lists_are_offered_only_for_formats_that_have_one(with_season: bool, lines: list[str]) -> None:
    candidates = [Candidate("c1", 1, "근로장려금", "policy", 100, 1.2, 30.0, True)]
    if with_season:
        candidates.append(_season("s1", "서울빛초롱축제"))

    variables = select_variables(
        candidates,
        count=1,
        today=TODAY,
        recent=[],
        topic_policy="정책",
        formats=FORMATS,
        themes=THEMES,
        fixed_format=None,
        choosable=("policy",),
        season_max=1,
        money_max=1,
    )

    assert variables["themes"].splitlines() == lines
