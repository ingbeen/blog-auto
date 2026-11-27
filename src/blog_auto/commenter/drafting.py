import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from blog_auto.agent.calls import StepCaller
from blog_auto.agent.prompts import render_prompt
from blog_auto.config import REPO_ROOT, Settings
from blog_auto.gates.banned import Rule, banned_md, check_banned, load_banned_rules
from blog_auto.gates.similarity import check_reference_overlap
from blog_auto.models import CommentDraft, CommentSkipReason

STEP_COMMENT = "COMMENT"
COMMENT_PROMPT = "comment.md"
COMMENT_RULES_FILE = REPO_ROOT / "agent" / "rules" / "comment_banned.toml"
NO_RECENT = "없음"
DRAFT_ATTEMPTS = 2
DECORATION_CATEGORIES = frozenset({"So", "Me", "Mn"})
UNIT_SYMBOLS = frozenset({0x00B0, 0x2103, 0x2109, *range(0x3380, 0x3400)})
EMPTY_ANSWER = "comment 와 skip_reason 이 둘 다 null 입니다 — 댓글을 쓰거나, 쓰지 않을 사유 코드를 주세요"
CUT_MARK = "(중간 생략)"
HASHTAG = "#"


@dataclass(frozen=True)
class PostText:
    title: str
    body: str


@dataclass(frozen=True)
class Drafted:
    comment: str | None
    skip_reason: CommentSkipReason | None
    problems: tuple[str, ...]
    attempts: int


def load_comment_rules(path: Path = COMMENT_RULES_FILE) -> tuple[Rule, ...]:
    return load_banned_rules(path)


def body_chars(body: str) -> int:
    return sum(_visible(line) for line in _text_lines(body))


def prompt_body(body: str, *, chars_max: int, tail_chars: int) -> str:
    lines = _text_lines(body)
    if sum(_visible(line) for line in lines) <= chars_max:
        return "\n".join(lines)
    head, rest = _take(lines, chars_max - tail_chars)
    tail, _ = _take([line[::-1] for line in reversed(rest)], tail_chars)
    return "\n".join([*head, CUT_MARK, *(line[::-1] for line in reversed(tail))])


def _text_lines(body: str) -> list[str]:
    return [line for line in body.splitlines() if not _hashtags_only(line)]


def _hashtags_only(line: str) -> bool:
    words = line.split()
    return bool(words) and all(word.startswith(HASHTAG) for word in words)


def _visible(text: str) -> int:
    return len("".join(text.split()))


def _take(lines: list[str], budget: int) -> tuple[list[str], list[str]]:
    kept: list[str] = []
    used = 0
    for index, line in enumerate(lines):
        size = _visible(line)
        if used + size <= budget:
            kept.append(line)
            used += size
            continue
        if used * 2 < budget:
            cut = _cut_after(line, budget - used)
            return [*kept, line[:cut]], [line[cut:], *lines[index + 1 :]]
        return kept, lines[index:]
    return kept, []


def _cut_after(line: str, chars: int) -> int:
    seen = 0
    for index, char in enumerate(line):
        if not char.isspace():
            seen += 1
            if seen == chars:
                return index + 1
    raise RuntimeError(f"내부 불변조건 위반: 자를 줄이 {chars}자보다 짧습니다 (줄 {_visible(line)}자)")


def comment_variables(
    post: PostText,
    *,
    recent: Sequence[str],
    chars_min: int,
    chars_max: int,
    banned: str,
    retry_feedback: Sequence[str],
) -> dict[str, object]:
    return {
        "title": post.title,
        "body": post.body,
        "recent_comments": "\n".join(f"- {comment}" for comment in recent) or NO_RECENT,
        "chars_min": chars_min,
        "chars_max": chars_max,
        "banned_md": banned,
        "retry_feedback": list(retry_feedback),
    }


def normalize_comment(text: str) -> str:
    return " ".join(text.split())


def check_comment(
    text: str, post: PostText, *, rules: tuple[Rule, ...], chars_min: int, chars_max: int, overlap_min_chars: int
) -> list[str]:
    reasons = []
    if not chars_min <= len(text) <= chars_max:
        reasons.append(f"길이 {len(text)}자 — {chars_min} ~ {chars_max}자로 쓰세요")
    symbols = [char for char in text if _is_decoration(char)]
    if symbols:
        found = " · ".join(f"「{symbol}」" for symbol in dict.fromkeys(symbols))
        reasons.append(f"이모지 · 꾸밈 기호 {len(symbols)}개: {found} → 빼세요")
    reasons += check_banned(text, rules)
    reasons += check_reference_overlap(text, [(post.title, post.body)], overlap_min_chars)
    return reasons


def _is_decoration(char: str) -> bool:
    return ord(char) not in UNIT_SYMBOLS and unicodedata.category(char) in DECORATION_CATEGORIES


def draft_comment(
    caller: StepCaller,
    settings: Settings,
    post: PostText,
    *,
    recent: Sequence[str],
    rules: tuple[Rule, ...],
    raw_dir: Path,
) -> Drafted:
    limits = settings.comment
    banned = banned_md(rules)
    shown = replace(
        post, body=prompt_body(post.body, chars_max=limits.body_chars_max, tail_chars=limits.body_tail_chars)
    )
    feedback: list[str] = []
    for attempt in range(1, DRAFT_ATTEMPTS + 1):
        variables = comment_variables(
            shown,
            recent=recent,
            chars_min=limits.chars_min,
            chars_max=limits.chars_max,
            banned=banned,
            retry_feedback=feedback,
        )
        draft, _ = caller.call(
            STEP_COMMENT,
            settings.agent.steps.comment,
            render_prompt(COMMENT_PROMPT, **variables),
            CommentDraft,
            raw_dir=raw_dir,
        )
        if draft.skip_reason is not None:
            return Drafted(comment=None, skip_reason=draft.skip_reason, problems=(), attempts=attempt)
        if draft.comment is None:
            feedback = [EMPTY_ANSWER]
            continue
        text = normalize_comment(draft.comment)
        feedback = check_comment(
            text,
            post,
            rules=rules,
            chars_min=limits.chars_min,
            chars_max=limits.chars_max,
            overlap_min_chars=settings.gates.reference_overlap_min_chars,
        )
        if not feedback:
            return Drafted(comment=text, skip_reason=None, problems=(), attempts=attempt)
    return Drafted(comment=None, skip_reason=None, problems=tuple(feedback), attempts=DRAFT_ATTEMPTS)
