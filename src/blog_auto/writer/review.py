"""검사 — 기계 검사(DESIGN §7.3)와 AI 검증(D36)의 결과를 합쳐 재작성 사유를 만든다.

숫자 대조가 걸러 낸 숫자는 AI 검증이 판정한다 — 스크립트는 관용 표현 · 글 구성 판정만 통과로 받고, 판정이 없거나
모르는 판정이면 실패로 둔다. LLM 검증이 「0원」을 놓친 적이 있어(P11) AI 가 넘길 수 있는 문을 좁게 둔다
(사용자 결정 2026-11-18).
"""

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from blog_auto.config import Topic
from blog_auto.gates.banned import Rule, check_banned
from blog_auto.gates.location import block_location
from blog_auto.gates.numbers import NumberFlag
from blog_auto.gates.similarity import check_reference_overlap, check_similarity
from blog_auto.gates.sources import check_block_sources
from blog_auto.gates.structure import check_structure
from blog_auto.models import Block, FactCheck, Finding, NumberReview, PostDraft, Research

STEP_FACTCHECK = "FACTCHECK"
DISMISSIBLE_VERDICTS = frozenset({"idiom", "structure"})
TITLE_AREA = "제목 · 썸네일 문구 · 요약 · 태그"
# 검토 항목(should_fix)에 붙이는 종류 이름 — 사람이 읽는 말 (D116). 재작성 사유는 영어 코드 그대로
KIND_LABELS: Mapping[str, str] = {
    "misleading": "오해 소지",
    "overclaim": "과장 · 단정",
    "unsupported": "근거 없음",
    "mismatch": "자료와 다름",
    "wrong_source": "출처 틀림",
    "policy": "주제 정책 위반",
}


@dataclass(frozen=True)
class DraftLimits:
    """글 모양 검사의 기준 — 설정 값."""

    illustration_max: int
    length_min: int
    length_max: int
    similarity_max: float
    reference_overlap_min_chars: int
    thumbnail_line_chars_max: int
    table_columns_max: int


def published_text(draft: PostDraft) -> str:
    # 금지 표현을 볼 글자 — 제목 · 썸네일 문구 · 본문 · 태그 (알림용 요약 · 사람이 고르는 제목 후보는 빼고)
    lines = (line for block in draft.blocks for line in block.text_lines())
    return "\n".join([draft.title, *draft.thumbnail_lines, *lines, *draft.tags])


def body_text(draft: PostDraft) -> str:
    return "\n".join(line for block in draft.blocks for line in block.text_lines())


def mechanical_failures(
    draft: PostDraft,
    *,
    research: Research,
    fmt: Topic,
    allowed: frozenset[Decimal],
    rules: tuple[Rule, ...],
    limits: DraftLimits,
    chart_series: Collection[str],
    sticker_emotions: Collection[str],
    recent_bodies: Sequence[tuple[str, str]],
    references: Sequence[tuple[str, str]],
) -> list[str]:
    """숫자 대조를 뺀 기계 검사 — 숫자는 AI 판정을 거친 뒤 합친다."""
    reasons = check_structure(
        draft,
        fmt=fmt,
        illustration_max=limits.illustration_max,
        chart_series=chart_series,
        sticker_emotions=sticker_emotions,
        length_min=limits.length_min,
        length_max=limits.length_max,
        thumbnail_line_chars_max=limits.thumbnail_line_chars_max,
        table_columns_max=limits.table_columns_max,
    )
    reasons += check_banned(published_text(draft), rules)
    reasons += check_block_sources(draft, {source.id for source in research.sources}, allowed)
    reasons += check_similarity(body_text(draft), recent_bodies, limits.similarity_max)
    reasons += check_reference_overlap(published_text(draft), references, limits.reference_overlap_min_chars)
    return reasons


@dataclass(frozen=True)
class FlaggedNumber:
    id: str
    flag: NumberFlag


def number_ids(flags: Sequence[NumberFlag]) -> list[FlaggedNumber]:
    return [FlaggedNumber(f"n{number}", flag) for number, flag in enumerate(flags, start=1)]


def factcheck_variables(
    *,
    today: date,
    keyword: str,
    fmt: Topic,
    search_intent: str,
    research: Research,
    draft: PostDraft,
    topic_policy: str,
    flagged: Sequence[FlaggedNumber],
) -> dict[str, Any]:
    # 모델이 블록 번호를 직접 세다 틀리지 않게 번호를 붙여 넘김
    numbered = draft.model_dump(mode="json")
    numbered["blocks"] = [{"index": index, **block} for index, block in enumerate(numbered["blocks"])]
    return {
        "today": today.isoformat(),
        "keyword": keyword,
        "format": fmt,
        "search_intent": search_intent,
        "research_json": research.model_dump_json(indent=2),
        "draft_json": json.dumps(numbered, ensure_ascii=False, indent=2),
        "topic_policy": topic_policy,
        "flagged_numbers_json": json.dumps(
            [
                {"id": item.id, "text": item.flag.text, "where": item.flag.where, "context": item.flag.context}
                for item in flagged
            ],
            ensure_ascii=False,
            indent=1,
        ),
    }


@dataclass(frozen=True)
class NumberOutcome:
    remaining: tuple[FlaggedNumber, ...]  # 실패로 남는 숫자
    dismissed: tuple[tuple[FlaggedNumber, NumberReview], ...]  # AI 가 넘긴 숫자 — 사람에게 보인다
    problems: tuple[str, ...]  # 응답 문제 (모르는 id · 판정 누락 …)


def apply_number_reviews(flagged: Sequence[FlaggedNumber], reviews: Sequence[NumberReview] | None) -> NumberOutcome:
    """reviews 가 None 이면(검증 실패) 걸린 숫자를 모두 실패로 둔다."""
    if reviews is None:
        return NumberOutcome(tuple(flagged), (), ())
    known = {item.id for item in flagged}
    problems: list[str] = []
    by_id: dict[str, list[NumberReview]] = {}
    for review in reviews:
        if review.id not in known:
            problems.append(f"숫자 판정의 모르는 id 버림: {review.id}")
        else:
            by_id.setdefault(review.id, []).append(review)
    remaining: list[FlaggedNumber] = []
    dismissed: list[tuple[FlaggedNumber, NumberReview]] = []
    for item in flagged:
        verdicts = by_id.get(item.id, [])
        if not verdicts:
            problems.append(f"숫자 판정이 빠짐: {item.id} 「{item.flag.text}」 → 근거 없음으로 둠")
            remaining.append(item)
        elif all(review.verdict in DISMISSIBLE_VERDICTS for review in verdicts):
            dismissed.append((item, verdicts[0]))
        else:
            # 판정이 갈리면 쓰지 않는 쪽 — 근거 없음
            remaining.append(item)
    return NumberOutcome(tuple(remaining), tuple(dismissed), tuple(problems))


@dataclass(frozen=True)
class Review:
    failures: tuple[str, ...]  # 재작성 사유 — 비면 통과
    should_fix: tuple[str, ...]  # 검토 항목 — gate.json 에 남는 꼴(소제목 위치 · 우리말). 사람에게는 가지 않는다 (D131)
    dismissed_numbers: tuple[str, ...]
    notes: tuple[str, ...]  # 응답 문제 · 검증 실패 경고
    revisions: tuple[str, ...] = ()  # 재작성할 때 함께 넘길 것 — 검토 항목(블록 번호 · 영어 종류) · 가독성 (D120)

    @property
    def passed(self) -> bool:
        return not self.failures


def combine(
    mechanical: Sequence[str],
    numbers: NumberOutcome,
    factcheck: FactCheck | None,
    factcheck_error: str | None,
    *,
    blocks: Sequence[Block],
) -> Review:
    findings = [] if factcheck is None else factcheck.findings
    notes = list(numbers.problems)
    if factcheck_error is not None:
        notes.append(f"AI 검증 실패 — 기계 검사만으로 판정했습니다. 사람이 더 꼼꼼히 보세요: {factcheck_error}")
    must_fix = [finding for finding in findings if finding.severity == "must_fix"]
    if factcheck is not None and (factcheck.verdict == "fail") != bool(must_fix):
        notes.append(
            f"AI 검증의 verdict({factcheck.verdict})가 must_fix 개수({len(must_fix)})와 맞지 않음 — 개수로 판정"
        )
    return Review(
        failures=(*mechanical, *(item.flag.reason() for item in numbers.remaining), *map(finding_text, must_fix)),
        should_fix=tuple(review_text(finding, blocks) for finding in findings if finding.severity == "should_fix"),
        dismissed_numbers=tuple(
            f"「{item.flag.text}」 — {item.flag.where}: {review.verdict} ({review.note})"
            for item, review in numbers.dismissed
        ),
        notes=tuple(notes),
        revisions=tuple(finding_text(finding) for finding in findings if finding.severity == "should_fix"),
    )


def finding_text(finding: Finding) -> str:
    where = TITLE_AREA if finding.block_index < 0 else f"블록 {finding.block_index}"
    return f"[검증 · {finding.kind}] {where}: 「{finding.quote}」 — {finding.reason} → {finding.fix}"


def review_text(finding: Finding, blocks: Sequence[Block]) -> str:
    where = TITLE_AREA if finding.block_index < 0 else block_location(blocks, finding.block_index)
    return f"[{KIND_LABELS[finding.kind]}] {where}: 「{finding.quote}」 — {finding.reason} → {finding.fix}"
