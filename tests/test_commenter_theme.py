import json
from typing import Any

import pytest

from blog_auto.commenter.theme import ThemePost, parse_theme_list, theme_candidates


def _raw(blog_id: str, log_no: int, **fields: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "domainIdOrBlogId": blog_id,
        "logNo": log_no,
        "postUrl": f"https://blog.naver.com/{blog_id}/{log_no}",
        "commentCnt": 3,
        "commentEnable": True,
        "sympathyEnable": True,
    }
    return raw | fields


def _list(*posts: dict[str, Any]) -> str:
    return ")]}',\n" + json.dumps({"result": {"totalCount": 1000, "postList": list(posts)}})


def _post(blog_id: str, *, count: int = 3, comments_open: bool = True, likes_open: bool = True) -> ThemePost:
    return ThemePost(blog_id, "1", count, comments_open, likes_open)


def test_theme_list_after_the_json_guard_line_gives_the_blog_and_post_of_each_address() -> None:
    text = _list(_raw("a_blog", 224500027579, commentCnt=13), _raw("b_blog", 224500826084, sympathyEnable=False))

    posts = parse_theme_list(text)

    assert posts == [
        ThemePost("a_blog", "224500027579", 13, True, True),
        ThemePost("b_blog", "224500826084", 3, True, False),
    ]


def test_theme_list_without_posts_is_an_empty_page() -> None:
    assert parse_theme_list(_list()) == []


@pytest.mark.parametrize(
    "text",
    ["<html>로그인</html>", ")]}',\n" + json.dumps({"result": {"totalCount": 0}}), json.dumps([1, 2])],
    ids=["not_json", "no_post_list", "not_an_object"],
)
def test_theme_list_of_another_shape_is_refused_as_a_changed_screen(text: str) -> None:
    with pytest.raises(RuntimeError, match="화면이 바뀌었을 수 있습니다"):
        parse_theme_list(text)


@pytest.mark.parametrize(
    "fields",
    [
        {"logNo": 999},
        {"postUrl": "https://example.com/a_blog/1"},
        {"commentCnt": None},
        {"commentCnt": True},
        {"commentCnt": -1},
        {"commentEnable": "Y"},
        {"sympathyEnable": None},
    ],
    ids=[
        "post_number_differs_from_address",
        "not_a_blog_address",
        "no_comment_count",
        "comment_count_is_a_flag",
        "negative_comment_count",
        "comment_switch_not_a_flag",
        "like_switch_missing",
    ],
)
def test_theme_post_that_cannot_be_read_is_refused_as_a_changed_screen(fields: dict[str, Any]) -> None:
    with pytest.raises(RuntimeError, match="목록의 글을 읽지 못했습니다"):
        parse_theme_list(_list(_raw("a_blog", 1, **fields)))


def test_candidates_leave_out_my_blog_closed_comments_or_likes_and_crowded_posts() -> None:
    posts = [
        _post("me_blog"),
        _post("closed_comments", comments_open=False),
        _post("closed_likes", likes_open=False),
        _post("crowded", count=50),
        _post("just_below", count=49),
        _post("quiet", count=0),
    ]

    picked = theme_candidates(posts, owner="me_blog", comments_below=50)

    assert [post.blog_id for post in picked] == ["just_below", "quiet"]
