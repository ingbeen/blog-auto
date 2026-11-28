from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from blog_auto.db.posts import RecentPost
from blog_auto.models import HeadingBlock, ParagraphBlock, PostPackage

FIRST_SENTENCE_CHARS = 80


@dataclass(frozen=True)
class RecentText:
    label: str
    title: str
    headings: tuple[str, ...]
    first_sentence: str
    body: str
    title_card_background: str


def load_recent(runs_dir: Path, posts: Sequence[RecentPost]) -> tuple[list[RecentText], list[str]]:
    texts: list[RecentText] = []
    problems: list[str] = []
    for post in posts:
        path = runs_dir / post.post_dir / "post.json"
        try:
            package = PostPackage.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValidationError) as exc:
            problems.append(f"최근 글을 읽지 못함: {path} ({type(exc).__name__})")
            continue
        lines = [line for block in package.blocks for line in block.text_lines()]
        first = next((block.text_lines() for block in package.blocks if isinstance(block, ParagraphBlock)), [])
        texts.append(
            RecentText(
                label=f"{post.created_at[:10]} 「{package.title}」",
                title=package.title,
                headings=tuple(block.text for block in package.blocks if isinstance(block, HeadingBlock)),
                first_sentence=first[0][:FIRST_SENTENCE_CHARS] if first else "",
                body="\n".join(lines),
                title_card_background=package.title_card_palette.background,
            )
        )
    return texts, problems


def patterns_md(texts: Sequence[RecentText]) -> str:
    if not texts:
        return "없음"
    lines = []
    for text in texts:
        headings = " / ".join(text.headings) or "없음"
        lines.append(f"- 제목: {text.title}\n  - 소제목: {headings}\n  - 첫 문장: {text.first_sentence}")
    return "\n".join(lines)
