import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from blog_auto.config import FormatConfig, Topic
from blog_auto.gates.banned import Rule, check_banned, check_written_date
from blog_auto.gates.keyword import check_keyword
from blog_auto.gates.location import block_location
from blog_auto.gates.numbers import NumberFlag, card_numbers_outside_body
from blog_auto.gates.similarity import check_reference_overlap, check_similarity
from blog_auto.gates.sources import check_block_sources
from blog_auto.gates.structure import check_cards, check_structure
from blog_auto.gates.title import check_title_similarity
from blog_auto.models import Block, FactCheck, Finding, ImageBlock, NumberReview, PostDraft, Research
from blog_auto.text import one_line

STEP_FACTCHECK = "FACTCHECK"
DISMISSIBLE_VERDICTS = frozenset({"idiom", "structure"})
TITLE_AREA = "제목 · 썸네일 문구 · 요약 · 태그"
SEVERITY_LABELS: Mapping[str, str] = {"must_fix": "반드시 고칠 것", "should_fix": "검토 항목"}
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
    illustration_max: int
    photo_min: int
    photo_max: int
    photo_offset_max: float
    length_min: int
    length_max: int
    keyword_count_min: int
    keyword_count_max: int
    similarity_max: float
    title_similarity_max: float
    reference_overlap_min_chars: int
    thumbnail_line_chars_max: int
    card_lines_min: int
    card_lines_max: int
    card_line_chars_max: int
    table_columns_max: int


def published_text(draft: PostDraft) -> str:
    lines = (line for block in draft.blocks for line in block.text_lines())
    cards = (line for block in draft.blocks if isinstance(block, ImageBlock) for line in block.card_lines())
    return "\n".join([draft.title, *draft.thumbnail_lines, *lines, *cards, *draft.tags])


def body_text(draft: PostDraft) -> str:
    return "\n".join(line for block in draft.blocks for line in block.text_lines())


def mechanical_failures(
    draft: PostDraft,
    *,
    today: date,
    keyword: str,
    research: Research,
    fmt: Topic,
    fmt_config: FormatConfig,
    allowed: frozenset[Decimal],
    rules: tuple[Rule, ...],
    limits: DraftLimits,
    chart_series: Collection[str],
    sticker_emotions: Collection[str],
    recent_bodies: Sequence[tuple[str, str]],
    recent_titles: Sequence[tuple[str, str]],
    top_titles: Sequence[str],
    references: Sequence[tuple[str, str]],
) -> list[str]:
    reasons = check_structure(
        draft,
        fmt=fmt,
        fmt_config=fmt_config,
        illustration_max=limits.illustration_max,
        photo_min=limits.photo_min,
        photo_max=limits.photo_max,
        photo_offset_max=limits.photo_offset_max,
        chart_series=chart_series,
        sticker_emotions=sticker_emotions,
        length_min=limits.length_min,
        length_max=limits.length_max,
        thumbnail_line_chars_max=limits.thumbnail_line_chars_max,
        table_columns_max=limits.table_columns_max,
    )
    reasons += check_cards(
        draft.blocks,
        lines_min=limits.card_lines_min,
        lines_max=limits.card_lines_max,
        line_chars_max=limits.card_line_chars_max,
    )
    reasons += card_numbers_outside_body(draft, allowed)
    reasons += check_keyword(
        draft.blocks, keyword, count_min=limits.keyword_count_min, count_max=limits.keyword_count_max
    )
    reasons += check_title_similarity(
        draft.title,
        keyword=keyword,
        top_titles=top_titles,
        recent_titles=recent_titles,
        max_similarity=limits.title_similarity_max,
    )
    reasons += check_banned(published_text(draft), rules)
    reasons += check_written_date(published_text(draft), today)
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


def merge_factchecks(checks: Sequence[FactCheck]) -> FactCheck:
    if not checks:
        raise ValueError("합칠 검증 응답이 없습니다")
    merged: dict[tuple[int, str], Finding] = {}
    for check in checks:
        for finding in check.findings:
            key = (finding.block_index, one_line(finding.quote))
            kept = merged.get(key)
            if kept is None or (kept.severity == "should_fix" and finding.severity == "must_fix"):
                merged[key] = finding
    findings = list(merged.values())
    return FactCheck(
        findings=findings,
        number_reviews=[review for check in checks for review in check.number_reviews],
        verdict="fail" if any(finding.severity == "must_fix" for finding in findings) else "pass",
    )


@dataclass(frozen=True)
class NumberOutcome:
    remaining: tuple[FlaggedNumber, ...]
    dismissed: tuple[tuple[FlaggedNumber, NumberReview], ...]
    problems: tuple[str, ...]


def apply_number_reviews(flagged: Sequence[FlaggedNumber], reviews: Sequence[NumberReview] | None) -> NumberOutcome:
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
            remaining.append(item)
    return NumberOutcome(tuple(remaining), tuple(dismissed), tuple(problems))


@dataclass(frozen=True)
class Review:
    checks: tuple[str, ...]
    findings: tuple[Finding, ...]
    dismissed: tuple[tuple[NumberFlag, NumberReview], ...]
    notes: tuple[str, ...]
    blocks: tuple[Block, ...]
    readability: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return not self.failures

    @property
    def failures(self) -> tuple[str, ...]:
        return (*self.checks, *(finding_text(finding) for finding in self._findings("must_fix")))

    @property
    def should_fix(self) -> tuple[str, ...]:
        return tuple(review_text(finding, self.blocks) for finding in self._findings("should_fix"))

    @property
    def revisions(self) -> tuple[str, ...]:
        return (*(finding_text(finding) for finding in self._findings("should_fix")), *self.readability)

    @property
    def dismissed_numbers(self) -> tuple[str, ...]:
        return tuple(
            f"「{flag.text}」 — {flag.where}: {review.verdict} ({review.note})" for flag, review in self.dismissed
        )

    @property
    def dismissed_flags(self) -> tuple[NumberFlag, ...]:
        return tuple(flag for flag, _ in self.dismissed)

    def _findings(self, severity: str) -> list[Finding]:
        return [finding for finding in self.findings if finding.severity == severity]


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
        checks=(*mechanical, *(item.flag.reason() for item in numbers.remaining)),
        findings=tuple(findings),
        dismissed=tuple((item.flag, review) for item, review in numbers.dismissed),
        notes=tuple(notes),
        blocks=tuple(blocks),
    )


def finding_text(finding: Finding) -> str:
    return f"[검증 · {finding.kind}] {_finding_body(finding)}"


def finalize_items(findings: Sequence[Finding]) -> dict[str, Finding]:
    return {f"f{number}": finding for number, finding in enumerate(findings, start=1)}


def finalize_text(item_id: str, finding: Finding) -> str:
    return f"[{item_id} · {SEVERITY_LABELS[finding.severity]} · {finding.kind}] {_finding_body(finding)}"


def _finding_body(finding: Finding) -> str:
    where = TITLE_AREA if finding.block_index < 0 else f"블록 {finding.block_index}"
    return f"{where}: 「{finding.quote}」 — {finding.reason} → {finding.fix}"


def carried_number_failures(flags: Sequence[NumberFlag], dismissed: Sequence[NumberFlag]) -> list[str]:
    kept = {(flag.text, flag.context) for flag in dismissed}
    return [flag.reason() for flag in flags if (flag.text, flag.context) not in kept]


def review_text(finding: Finding, blocks: Sequence[Block]) -> str:
    where = TITLE_AREA if finding.block_index < 0 else block_location(blocks, finding.block_index)
    return f"[{KIND_LABELS[finding.kind]}] {where}: 「{finding.quote}」 — {finding.reason} → {finding.fix}"
