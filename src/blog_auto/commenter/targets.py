from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlparse

from blog_auto.fileio import write_text_atomic
from blog_auto.style.extract import BLOG_ID, LOG_NO, POST_HOSTS, POST_VIEW_PATHS, parse_post_url

COMMENT_LINE = "#"
BLOG_URL = "https://blog.naver.com/{blog_id}"
Source = Literal["LIST", "REPLY"]


@dataclass(frozen=True)
class Target:
    line: str
    blog_id: str
    log_no: str | None
    source: Source = "LIST"


def reply_target(blog_id: str) -> Target:
    return Target(line=BLOG_URL.format(blog_id=blog_id), blog_id=blog_id, log_no=None, source="REPLY")


@dataclass
class TargetList:
    exists: bool
    targets: list[Target] = field(default_factory=list)
    invalid: list[tuple[str, str]] = field(default_factory=list)


def parse_target(line: str) -> Target:
    parsed = urlparse(line.strip())
    segments = [segment for segment in parsed.path.split("/") if segment]
    if parsed.hostname in POST_HOSTS and parsed.path not in POST_VIEW_PATHS and len(segments) == 1:
        if BLOG_ID.match(segments[0]):
            log_nos = parse_qs(parsed.query).get("logNo")
            if log_nos is None:
                return Target(line=line, blog_id=segments[0], log_no=None)
            if LOG_NO.match(log_nos[0]):
                return Target(line=line, blog_id=segments[0], log_no=log_nos[0])
    try:
        ref = parse_post_url(line)
    except ValueError as exc:
        raise ValueError(
            f"댓글 대상 주소가 아닙니다: {line.strip()} → blog.naver.com/<블로그 ID>/<글번호> 또는"
            " blog.naver.com/<블로그 ID> 꼴로 적으세요"
        ) from exc
    return Target(line=line, blog_id=ref.blog_id, log_no=ref.log_no)


def read_targets(path: Path) -> TargetList:
    if not path.exists():
        return TargetList(exists=False)
    listed = TargetList(exists=True)
    for line in _lines(path):
        if not _is_entry(line):
            continue
        try:
            listed.targets.append(parse_target(line))
        except ValueError as exc:
            listed.invalid.append((line, str(exc)))
    return listed


def drop_line(path: Path, line: str) -> list[str]:
    return _drop(path, lambda candidate: candidate == line)


def drop_blog(path: Path, blog_id: str) -> list[str]:
    def same_blog(candidate: str) -> bool:
        try:
            return parse_target(candidate).blog_id == blog_id
        except ValueError:
            return False

    return _drop(path, same_blog)


def _drop(path: Path, should_drop: Callable[[str], bool]) -> list[str]:
    if not path.exists():
        return []
    text = _read(path)
    kept: list[str] = []
    dropped: list[str] = []
    for line in text.splitlines():
        (dropped if _is_entry(line) and should_drop(line) else kept).append(line)
    if dropped:
        ending = "\n" if text.endswith("\n") and kept else ""
        try:
            write_text_atomic(path, "\n".join(kept) + ending)
        except OSError as exc:
            raise ValueError(f"댓글 대상 목록을 고쳐 쓰지 못했습니다: {path} ({exc})") from exc
    return dropped


def _lines(path: Path) -> list[str]:
    return _read(path).splitlines()


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"댓글 대상 목록을 읽지 못했습니다: {path} — UTF-8 글자 파일인지 확인하세요 ({exc})") from exc


def _is_entry(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith(COMMENT_LINE)
