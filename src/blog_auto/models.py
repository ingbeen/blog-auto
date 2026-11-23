"""글 작성 단계의 공용 모델 (DESIGN §8) — `--json-schema` 에 넘기는 스키마의 원천이다.

블록은 판별 유니온이 아니라 일반 유니온(anyOf)이다 — `Field(discriminator=)` 는 스키마에 discriminator 키워드를 넣어
CLI 가 「strict mode: unknown keyword」로 거부한다 ([실측] 2026-11-18, docs/POC.md P11). `type` 이 Literal 이라
검증은 한 갈래로만 맞는다.
"""

from typing import Any, Literal

from pydantic import BaseModel, HttpUrl, model_validator

from blog_auto.config import Topic

# ---------------------------------------------------------------- 리서치


class Source(BaseModel):
    id: str
    url: HttpUrl
    title: str
    publisher: str
    published_at: str | None  # 글이 말하는 시점과 발행일을 구분해 적는다
    is_official: bool


class Fact(BaseModel):
    claim: str
    value: str | None
    unit: str | None
    as_of: str | None  # 정보의 기준일
    source_ids: list[str]


class Research(BaseModel):
    queries: list[str]  # 실제로 쓴 검색어 전부
    sources: list[Source]
    facts: list[Fact]
    reader_questions: list[str]
    conflicts: list[str]
    unverified: list[str]


# ---------------------------------------------------------------- 글 블록


def _lines(*texts: str) -> list[str]:
    # 줄마다 공백을 하나로 — 빈 줄은 버림
    return [normalized for text in texts for line in text.split("\n") if (normalized := " ".join(line.split()))]


class HeadingBlock(BaseModel):
    type: Literal["heading"]
    text: str

    def text_lines(self) -> list[str]:
        return _lines(self.text)


class Emphasis(BaseModel):
    text: str  # 그 문단의 한 줄 안에 그대로 있는 조각
    style: Literal["bold", "accent"]  # accent = 굵게 + 강조색 (D125)


class ParagraphBlock(BaseModel):
    type: Literal["paragraph"]
    text: str  # \n 은 새 문단
    align: Literal["left", "center"]
    source_ids: list[str]
    emphasis: list[Emphasis]

    @model_validator(mode="before")
    @classmethod
    def _paragraph_before_emphasis(cls, data: Any) -> Any:
        # D125 전의 글 패키지 문단 — 강조 없이 읽는다
        if isinstance(data, dict) and data.get("type") == "paragraph" and "emphasis" not in data:
            return {**data, "emphasis": []}
        return data

    def text_lines(self) -> list[str]:
        return _lines(self.text)


class ListBlock(BaseModel):
    type: Literal["list"]
    items: list[str]
    ordered: bool
    source_ids: list[str]

    def text_lines(self) -> list[str]:
        return _lines(*self.items)


class QuoteBlock(BaseModel):
    type: Literal["quote"]
    text: str
    source_ids: list[str]
    style: Literal["default", "bubble"]  # bubble = 핵심 문구 말풍선 (D126 · P19)

    @model_validator(mode="before")
    @classmethod
    def _quote_before_style(cls, data: Any) -> Any:
        # D137 전의 글 패키지 인용구 — 따옴표 모양으로 읽는다
        if isinstance(data, dict) and data.get("type") == "quote" and "style" not in data:
            return {**data, "style": "default"}
        return data

    def text_lines(self) -> list[str]:
        return _lines(self.text)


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
        return _lines(*self.headers, *(cell for row in self.rows for cell in row), self.caption or "")


class ImageBlock(BaseModel):
    type: Literal["image"]
    kind: Literal["chart", "illustration"]
    spec: str  # chart 는 series_id, illustration 은 그릴 내용
    alt: str
    caption: str | None

    def text_lines(self) -> list[str]:
        return _lines(self.caption or "")


class StickerBlock(BaseModel):
    type: Literal["sticker"]
    emotion: str  # sticker_map 의 키

    def text_lines(self) -> list[str]:
        return []


class DisclaimerBlock(BaseModel):
    type: Literal["disclaimer"]
    text: str

    def text_lines(self) -> list[str]:
        return _lines(self.text)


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
# source_ids 를 다는 블록 — 숫자 · 날짜가 들어가면 출처가 있어야 함 (DESIGN §7.3)
SourcedBlock = ParagraphBlock | ListBlock | QuoteBlock | TableBlock


class PostDraft(BaseModel):
    """작성 · 재작성 단계 응답. 블록의 source_ids 는 리서치 출처 id 를 가리킨다 — 출처 목록은 코드가
    리서치에서 채운다 (옮겨 적기 방지, D23)."""

    title: str
    title_candidates: list[str]  # 3개
    thumbnail_lines: list[str]  # 대표 이미지에 크게 들어갈 2줄 (D127)
    tags: list[str]
    summary: str  # 텔레그램 요약용 2 ~ 3문장
    blocks: list[Block]


# ---------------------------------------------------------------- 선정 (D95 — 입력 id 로 돌려받는다)

SelectRejectReason = Literal["policy", "recent_duplicate", "similar_to_selected", "hard_to_verify"]


class SelectedTopic(BaseModel):
    id: str
    format: Topic
    search_intent: str  # 검색 의도 — 독자의 검색 질문 하나 (D33)
    reason: str


class RejectedCandidate(BaseModel):
    id: str
    reason: SelectRejectReason
    note: str


class SelectResult(BaseModel):
    selected: list[SelectedTopic]
    rejected: list[RejectedCandidate]


# ---------------------------------------------------------------- 일러스트 · 검증


class Illustration(BaseModel):
    svg: str
    alt: str


class Finding(BaseModel):
    block_index: int  # 제목 · 썸네일 문구 · 요약 · 태그면 -1
    quote: str  # 글에서 그대로 옮긴 문제 부분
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
    """AI 마무리가 남은 지적 하나를 어떻게 했는지 — 반드시 고칠 것은 언제나 fixed (D136)."""

    id: str
    verdict: Literal["fixed", "kept"]
    note: str


class FinalDraft(PostDraft):
    """AI 마무리 응답 — 최종본과 지적마다의 판정 (D136)."""

    decisions: list[Decision]


# ---------------------------------------------------------------- 글 패키지 (임시저장의 유일한 입력, DESIGN §7.5)


class PostPackage(PostDraft):
    sources: list[Source]  # 블록이 가리킨 리서치 출처 — 본문에 보이지 않는다 (D35)
    keyword: str
    format: Topic
    search_intent: str
    tone: str
    variation: dict[str, str]  # 고른 구성 변주 — 축 이름 → 선택 (D34)
    images: dict[str, str]  # 블록 번호 → PNG 상대 경로 (제목 카드는 "title_card")
    created_at: str

    @model_validator(mode="before")
    @classmethod
    def _package_before_thumbnail(cls, data: Any) -> Any:
        # D127 전의 글 패키지 — 대표 이미지는 이미 그려져 있어 다시 저장할 수 있다
        if isinstance(data, dict) and "thumbnail_lines" not in data:
            return {**data, "thumbnail_lines": []}
        return data
