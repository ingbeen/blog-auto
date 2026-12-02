from dataclasses import dataclass
from typing import Literal

BLOG_URL = "https://blog.naver.com/{blog_id}"
POST_URL = "https://blog.naver.com/{blog_id}/{log_no}"
Source = Literal["REPLY", "THEME"]


@dataclass(frozen=True)
class Target:
    address: str
    blog_id: str
    log_no: str | None
    source: Source


def reply_target(blog_id: str) -> Target:
    return Target(address=BLOG_URL.format(blog_id=blog_id), blog_id=blog_id, log_no=None, source="REPLY")


def theme_target(blog_id: str, log_no: str) -> Target:
    return Target(
        address=POST_URL.format(blog_id=blog_id, log_no=log_no), blog_id=blog_id, log_no=log_no, source="THEME"
    )
