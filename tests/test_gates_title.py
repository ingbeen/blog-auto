import pytest

from blog_auto.gates.title import check_title_similarity, title_similarity

KEYWORD = "연말정산"
MINE = "연말정산 미리보기 12월 18일까지, 달라진 공제 5가지"
NEAR = "2026 귀속 연말정산 미리보기 12월 18일까지 달라진 공제 총정리"
FAR = "연말정산 환급금 조회는 홈택스에서"


def _check(title: str = MINE, *, top: tuple[str, ...] = (), recent: tuple[tuple[str, str], ...] = ()) -> list[str]:
    return check_title_similarity(title, keyword=KEYWORD, top_titles=top, recent_titles=recent, max_similarity=0.40)


def test_titles_equal_apart_from_the_keyword_are_fully_similar() -> None:
    assert title_similarity("연말정산 미리보기 일정", "미리보기 일정 연말정산", KEYWORD) == pytest.approx(1.0)


def test_a_title_that_is_only_the_keyword_has_no_similarity() -> None:
    assert title_similarity("연말정산", "연말정산", KEYWORD) == 0.0


def test_removing_the_keyword_does_not_join_the_words_around_it() -> None:
    assert title_similarity("가나연말정산다라", "가나다라", KEYWORD) < 1.0


def test_title_close_to_a_top_title_is_a_reason() -> None:
    reasons = _check(top=(FAR, NEAR))

    assert len(reasons) == 1
    assert "상위 글" in reasons[0]


def test_title_far_from_every_top_title_passes() -> None:
    assert _check(top=(FAR,)) == []


def test_reason_names_only_my_own_words_not_the_other_title() -> None:
    reason = _check(top=(NEAR,))[0]

    assert "미리보기" in reason
    assert "총정리" not in reason
    assert "2026" not in reason


def test_title_close_to_a_recent_post_of_mine_is_a_reason_naming_that_post() -> None:
    reasons = _check(recent=(("2026-11-22 「옛 제목」", NEAR),))

    assert len(reasons) == 1
    assert "2026-11-22 「옛 제목」" in reasons[0]


def test_similarity_equal_to_the_limit_passes() -> None:
    same = check_title_similarity(
        MINE, keyword=KEYWORD, top_titles=(MINE,), recent_titles=(("옛 글", MINE),), max_similarity=1.0
    )

    assert same == []
