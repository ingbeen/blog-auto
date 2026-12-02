import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from blog_auto.style.extract import parse_post_url

JSON_GUARD = ")]}'"
SCREEN_CHANGED = "화면이 바뀌었을 수 있습니다"


@dataclass(frozen=True)
class ThemePost:
    blog_id: str
    log_no: str
    comment_count: int
    comments_open: bool
    likes_open: bool


def parse_theme_list(text: str) -> list[ThemePost]:
    first, newline, rest = text.partition("\n")
    body = rest if newline and first.startswith(JSON_GUARD) else text
    try:
        data: Any = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"주제별 보기 목록이 JSON 이 아닙니다 — {SCREEN_CHANGED} ({exc})") from exc
    result = data.get("result") if isinstance(data, dict) else None
    posts = result.get("postList") if isinstance(result, dict) else None
    if not isinstance(posts, list):
        raise RuntimeError(f"주제별 보기 목록에 글 목록(result.postList)이 없습니다 — {SCREEN_CHANGED}")
    return [_post(raw) for raw in posts]


def theme_candidates(posts: Iterable[ThemePost], *, owner: str, comments_below: int) -> list[ThemePost]:
    return [
        post
        for post in posts
        if post.blog_id != owner and post.comments_open and post.likes_open and post.comment_count < comments_below
    ]


def _post(raw: Any) -> ThemePost:
    fields: dict[str, Any] = raw if isinstance(raw, dict) else {}
    url, log_no, count = fields.get("postUrl"), fields.get("logNo"), fields.get("commentCnt")
    comments_open, likes_open = fields.get("commentEnable"), fields.get("sympathyEnable")
    try:
        ref = parse_post_url(url) if isinstance(url, str) else None
    except ValueError:
        ref = None
    if (
        ref is None
        or str(log_no) != ref.log_no
        or type(count) is not int
        or count < 0
        or not isinstance(comments_open, bool)
        or not isinstance(likes_open, bool)
    ):
        raise RuntimeError(
            f"주제별 보기 목록의 글을 읽지 못했습니다 (postUrl {url!r} · logNo {log_no!r} · commentCnt {count!r}"
            f" · commentEnable {comments_open!r} · sympathyEnable {likes_open!r}) — {SCREEN_CHANGED}"
        )
    return ThemePost(ref.blog_id, ref.log_no, count, comments_open, likes_open)
