import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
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
    feedback: list[str] = []
    for attempt in range(1, DRAFT_ATTEMPTS + 1):
        variables = comment_variables(
            post,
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
