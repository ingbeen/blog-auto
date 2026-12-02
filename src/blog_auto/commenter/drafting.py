import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from blog_auto.agent.calls import StepCaller
from blog_auto.agent.prompts import render_prompt
from blog_auto.config import REPO_ROOT, Settings
from blog_auto.gates.banned import Rule, banned_md, check_banned, load_banned_rules
from blog_auto.gates.similarity import check_reference_overlap
from blog_auto.models import CommentDraft, CommentSkipReason, ThemeCommentDraft

STEP_COMMENT = "COMMENT"
COMMENT_PROMPT = "comment.md"
COMMENT_RULES_FILE = REPO_ROOT / "agent" / "rules" / "comment_banned.toml"
NO_RECENT = "없음"
DRAFT_ATTEMPTS = 2
DECORATION_CATEGORIES = frozenset({"So", "Me", "Mn"})
UNIT_SYMBOLS = frozenset({0x00B0, 0x2103, 0x2109, *range(0x3380, 0x3400)})
EMPTY_ANSWER = "comment 와 skip_reason 이 둘 다 null 입니다 — 댓글을 쓰거나, 쓰지 않을 사유 코드를 주세요"
EMPTY_BUDDY_MESSAGE = "buddy_message 가 null 입니다 — 댓글을 쓰면 서로이웃 신청 메시지도 쓰세요"
BUDDY_PROBLEM_PREFIX = "서로이웃 메시지 — "
BUDDY_RULES_LEFT_OUT = frozenset({"promotion"})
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
    buddy_message: str | None = None


def load_comment_rules(path: Path = COMMENT_RULES_FILE) -> tuple[Rule, ...]:
    return load_banned_rules(path)


def load_buddy_message_rules(path: Path = COMMENT_RULES_FILE) -> tuple[Rule, ...]:
    return load_banned_rules(path, skip=BUDDY_RULES_LEFT_OUT)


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
    buddy_chars: tuple[int, int] | None = None,
) -> dict[str, object]:
    buddy_min, buddy_max = buddy_chars or (0, 0)
    return {
        "title": post.title,
        "body": post.body,
        "recent_comments": "\n".join(f"- {comment}" for comment in recent) or NO_RECENT,
        "chars_min": chars_min,
        "chars_max": chars_max,
        "banned_md": banned,
        "retry_feedback": list(retry_feedback),
        "buddy": buddy_chars is not None,
        "buddy_chars_min": buddy_min,
        "buddy_chars_max": buddy_max,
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
    buddy_rules: tuple[Rule, ...] | None = None,
) -> Drafted:
    limits = settings.comment
    banned = banned_md(rules)
    buddy_chars = None if buddy_rules is None else (limits.buddy_chars_min, limits.buddy_chars_max)
    output_model = CommentDraft if buddy_rules is None else ThemeCommentDraft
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
            buddy_chars=buddy_chars,
        )
        draft, _ = caller.call(
            STEP_COMMENT,
            settings.agent.steps.comment,
            render_prompt(COMMENT_PROMPT, **variables),
            output_model,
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
        message: str | None = None
        if buddy_rules is not None:
            raw_message = draft.buddy_message if isinstance(draft, ThemeCommentDraft) else None
            message = None if raw_message is None else normalize_comment(raw_message)
            feedback += _buddy_problems(message, post, settings, buddy_rules)
        if not feedback:
            return Drafted(comment=text, skip_reason=None, problems=(), attempts=attempt, buddy_message=message)
    return Drafted(comment=None, skip_reason=None, problems=tuple(feedback), attempts=DRAFT_ATTEMPTS)


def _buddy_problems(message: str | None, post: PostText, settings: Settings, rules: tuple[Rule, ...]) -> list[str]:
    if message is None:
        return [EMPTY_BUDDY_MESSAGE]
    limits = settings.comment
    problems = check_comment(
        message,
        post,
        rules=rules,
        chars_min=limits.buddy_chars_min,
        chars_max=limits.buddy_chars_max,
        overlap_min_chars=settings.gates.reference_overlap_min_chars,
    )
    return [f"{BUDDY_PROBLEM_PREFIX}{problem}" for problem in problems]
