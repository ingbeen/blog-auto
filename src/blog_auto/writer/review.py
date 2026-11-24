"""검사 — 기계 검사(DESIGN §7.3)와 AI 검증(D36)의 결과를 합쳐 재작성 · AI 마무리(D136)의 사유를 만든다.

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
from blog_auto.text import one_line

STEP_FACTCHECK = "FACTCHECK"
DISMISSIBLE_VERDICTS = frozenset({"idiom", "structure"})
TITLE_AREA = "제목 · 썸네일 문구 · 요약 · 태그"
SEVERITY_LABELS: Mapping[str, str] = {"must_fix": "반드시 고칠 것", "should_fix": "검토 항목"}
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


def merge_factchecks(checks: Sequence[FactCheck]) -> FactCheck:
    """여러 번 돌린 검증을 하나로 (D135).

    지적은 합집합(같은 블록 · 같은 인용은 하나, 엄격도는 반드시 쪽), 숫자 판정은 이어 붙인다(`apply_number_reviews` 가
    판정이 갈리면 근거 없음으로 둔다), verdict 는 지적에서 다시 센다.
    """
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
    """검사 한 회차 — 원본만 두고, 재작성 · gate.json 에 넘길 글자는 속성이 만든다."""

    checks: tuple[str, ...]  # 자동 검사 사유 — 기계 검사 · 근거 없는 숫자 (AI 마무리에도 넘김)
    findings: tuple[Finding, ...]
    dismissed: tuple[tuple[NumberFlag, NumberReview], ...]  # AI 가 관용 · 구성으로 넘긴 숫자
    notes: tuple[str, ...]  # 응답 문제 · 검증 실패 경고 · 가독성
    blocks: tuple[Block, ...]  # 지적한 원고 — 검토 항목의 위치(소제목)를 찾는다
    readability: tuple[str, ...] = ()  # 재작성할 때 함께 넘길 가독성 알림 (D120)

    @property
    def passed(self) -> bool:
        return not self.failures

    @property
    def failures(self) -> tuple[str, ...]:
        """재작성 사유 — 비면 통과."""
        return (*self.checks, *(finding_text(finding) for finding in self._findings("must_fix")))

    @property
    def should_fix(self) -> tuple[str, ...]:
        """검토 항목 — gate.json 에 남는 꼴(소제목 위치 · 우리말). 사람에게는 가지 않는다 (D131)."""
        return tuple(review_text(finding, self.blocks) for finding in self._findings("should_fix"))

    @property
    def revisions(self) -> tuple[str, ...]:
        """재작성할 때 함께 넘길 것 — 검토 항목(블록 번호 · 영어 종류) · 가독성 (D120)."""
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
    """AI 마무리에 넘길 지적 — id(f1, f2 …)로 판정을 받는다 (D136)."""
    return {f"f{number}": finding for number, finding in enumerate(findings, start=1)}


def finalize_text(item_id: str, finding: Finding) -> str:
    return f"[{item_id} · {SEVERITY_LABELS[finding.severity]} · {finding.kind}] {_finding_body(finding)}"


def _finding_body(finding: Finding) -> str:
    where = TITLE_AREA if finding.block_index < 0 else f"블록 {finding.block_index}"
    return f"{where}: 「{finding.quote}」 — {finding.reason} → {finding.fix}"


def carried_number_failures(flags: Sequence[NumberFlag], dismissed: Sequence[NumberFlag]) -> list[str]:
    """AI 마무리 원고의 숫자 대조 — 다시 AI 판정을 받지 않으므로, 앞 검증이 관용 · 구성으로 넘긴 숫자만
    같은 숫자 · 같은 문맥일 때 넘기고 나머지는 근거 없음 (D136)."""
    kept = {(flag.text, flag.context) for flag in dismissed}
    return [flag.reason() for flag in flags if (flag.text, flag.context) not in kept]


def review_text(finding: Finding, blocks: Sequence[Block]) -> str:
    where = TITLE_AREA if finding.block_index < 0 else block_location(blocks, finding.block_index)
    return f"[{KIND_LABELS[finding.kind]}] {where}: 「{finding.quote}」 — {finding.reason} → {finding.fix}"
