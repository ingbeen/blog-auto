from typing import Literal, TypeGuard, get_args

from pydantic import BaseModel, HttpUrl

from blog_auto.config import TitleCardPalette, Topic
from blog_auto.text import reader_lines

TITLE_CARD_KEY = "title_card"
CardKind = Literal["summary", "schedule"]
CARD_KINDS: frozenset[str] = frozenset(get_args(CardKind))
AI_IMAGE_KINDS: frozenset[str] = frozenset({"illustration", "photo"})


class Source(BaseModel):
    id: str
    url: HttpUrl
    title: str
    publisher: str
    published_at: str | None
    is_official: bool


class Fact(BaseModel):
    claim: str
    value: str | None
    unit: str | None
    as_of: str | None
    source_ids: list[str]


class Research(BaseModel):
    queries: list[str]
    sources: list[Source]
    facts: list[Fact]
    reader_questions: list[str]
    conflicts: list[str]
    unverified: list[str]


class HeadingBlock(BaseModel):
    type: Literal["heading"]
    text: str

    def text_lines(self) -> list[str]:
        return reader_lines(self.text)


class Emphasis(BaseModel):
    text: str
    style: Literal["bold", "accent"]


class ParagraphBlock(BaseModel):
    type: Literal["paragraph"]
    text: str
    align: Literal["left", "center"]
    source_ids: list[str]
    emphasis: list[Emphasis]

    def text_lines(self) -> list[str]:
        return reader_lines(self.text)


class ListBlock(BaseModel):
    type: Literal["list"]
    items: list[str]
    ordered: bool
    source_ids: list[str]

    def text_lines(self) -> list[str]:
        return reader_lines(*self.items)


class QuoteBlock(BaseModel):
    type: Literal["quote"]
    text: str
    source_ids: list[str]
    style: Literal["default", "bubble"]

    def text_lines(self) -> list[str]:
        return reader_lines(self.text)


class DividerBlock(BaseModel):
    type: Literal["divider"]

    def text_lines(self) -> list[str]:
        return []


class TableBlock(BaseModel):
    type: Literal["table"]
    headers: list[str]
    rows: list[list[str]]
    caption: str | None
    source_ids: list[str]

    def text_lines(self) -> list[str]:
        return reader_lines(*self.headers, *(cell for row in self.rows for cell in row), self.caption or "")


class ImageBlock(BaseModel):
    type: Literal["image"]
    kind: Literal["chart", "illustration", "photo", CardKind]
    spec: str
    alt: str
    caption: str | None

    def text_lines(self) -> list[str]:
        return reader_lines(self.caption or "")

    def card_lines(self) -> list[str]:
        return reader_lines(self.spec) if is_card_kind(self.kind) else []


def is_card_kind(kind: str) -> TypeGuard[CardKind]:
    return kind in CARD_KINDS


class StickerBlock(BaseModel):
    type: Literal["sticker"]
    emotion: str

    def text_lines(self) -> list[str]:
        return []


class DisclaimerBlock(BaseModel):
    type: Literal["disclaimer"]
    text: str

    def text_lines(self) -> list[str]:
        return reader_lines(self.text)


Block = (
    HeadingBlock
    | ParagraphBlock
    | ListBlock
    | QuoteBlock
    | DividerBlock
    | TableBlock
    | ImageBlock
    | StickerBlock
    | DisclaimerBlock
)


class PostDraft(BaseModel):
    """작성 · 재작성 단계 응답. 블록의 source_ids 는 리서치 출처 id 를 가리킨다 — 출처 목록은 코드가
    리서치에서 채운다 (옮겨 적기 방지)."""

    title: str
    title_candidates: list[str]
    thumbnail_lines: list[str]
    tags: list[str]
    summary: str
    blocks: list[Block]


SelectRejectReason = Literal["policy", "recent_duplicate", "similar_to_selected", "hard_to_verify", "weak_season"]


class SelectedTopic(BaseModel):
    id: str
    format: Topic
    search_intent: str
    reason: str
    keyword: str | None = None
    theme: str | None


class RejectedCandidate(BaseModel):
    id: str
    reason: SelectRejectReason
    note: str


class SelectResult(BaseModel):
    selected: list[SelectedTopic]
    rejected: list[RejectedCandidate]


class Illustration(BaseModel):
    svg: str
    alt: str


PhotoProblemCode = Literal["text", "mismatch", "anatomy", "food", "real", "other"]


class PhotoProblem(BaseModel):
    code: PhotoProblemCode
    detail: str


class PhotoCheck(BaseModel):
    verdict: Literal["pass", "redo"]
    problems: list[PhotoProblem]

    def passed(self) -> bool:
        return self.verdict == "pass" and not self.problems


CommentSkipReason = Literal["heavy", "thin"]


class CommentDraft(BaseModel):
    """댓글 단계 응답. 댓글을 쓰면 comment 에 댓글, skip_reason 은 null. 쓰지 않을 글이면 comment 는 null 이고
    skip_reason 에 코드 — heavy: 부고 · 투병 · 사고처럼 무거운 글, thin: 본문이 거의 없어 짚을 내용이 없는 글."""

    comment: str | None
    skip_reason: CommentSkipReason | None


class ThemeCommentDraft(CommentDraft):
    """이웃 찾기 댓글 단계 응답. CommentDraft 에 더해 buddy_message 에 서로이웃 신청 메시지 — 댓글을 쓰면 함께 쓰고,
    쓰지 않을 글이면(skip_reason) null."""

    buddy_message: str | None


class Finding(BaseModel):
    block_index: int
    quote: str
    kind: Literal["unsupported", "mismatch", "overclaim", "wrong_source", "policy", "misleading"]
    severity: Literal["must_fix", "should_fix"]
    reason: str
    fix: str


class NumberReview(BaseModel):
    """숫자 대조가 걸러 낸 숫자 하나에 대한 판정 — 스크립트는 idiom · structure 만 통과로 받는다."""

    id: str
    verdict: Literal["unsupported", "idiom", "structure"]
    note: str


class FactCheck(BaseModel):
    findings: list[Finding]
    number_reviews: list[NumberReview]
    verdict: Literal["pass", "fail"]


class Decision(BaseModel):
    """AI 마무리가 남은 지적 하나를 어떻게 했는지 — 반드시 고칠 것은 언제나 fixed."""

    id: str
    verdict: Literal["fixed", "kept"]
    note: str


class FinalDraft(PostDraft):
    """AI 마무리 응답 — 최종본과 지적마다의 판정."""

    decisions: list[Decision]


class PostPackage(PostDraft):
    sources: list[Source]
    keyword: str
    format: Topic
    search_intent: str
    theme: str | None = None
    tone: str
    variation: dict[str, str]
    images: dict[str, str]
    title_card_palette: TitleCardPalette
    created_at: str
