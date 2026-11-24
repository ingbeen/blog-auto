"""글 한 편 — 리서치 → 작성 → 검사 · 검증 → 재작성 → 일러스트 · 조립 (DESIGN §7.2 · §7.5 · §9).

실행 폴더 `post-NN-k<ID>/` 에 남긴다.

상태: STARTED → RESEARCHED → DRAFTED(검사 통과) / GATE_FAILED(검사 실패) / SKIPPED(호출 실패).
키워드: 글이 되면 USED, 품질 · 예산 실패면 SKIPPED, 한도 · 인증 · 기타 실패는 키워드 탓이 아니라 NEW 그대로
(사용자 결정 2026-11-18).
"""

import json
import random
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.prompts import render_prompt
from blog_auto.clock import iso
from blog_auto.config import Settings, StepConfig, Topic
from blog_auto.db.connection import transaction
from blog_auto.db.keywords import STATUS_SKIPPED as KEYWORD_SKIPPED
from blog_auto.db.keywords import STATUS_USED, set_keyword_status
from blog_auto.db.posts import (
    STATUS_DRAFTED,
    STATUS_GATE_FAILED,
    STATUS_RESEARCHED,
    STATUS_SKIPPED,
    insert_post,
    update_post,
)
from blog_auto.fileio import write_text_atomic
from blog_auto.gates.banned import Rule, banned_md
from blog_auto.gates.numbers import NumberFlag, allowed_values, flag_numbers
from blog_auto.gates.readability import readability_notes
from blog_auto.gates.research import check_research
from blog_auto.gates.sources import UrlChecker
from blog_auto.gates.svg import check_svg
from blog_auto.images.render import RenderError
from blog_auto.models import Decision, FactCheck, FinalDraft, Finding, Illustration, ImageBlock, PostDraft, Research
from blog_auto.runlog import RunLog
from blog_auto.writer.assemble import STEP_ILLUSTRATION, Painter, assemble, illustration_variables, write_package
from blog_auto.writer.caller import StepCaller, call_with_retry
from blog_auto.writer.drafting import (
    STEP_FINALIZE,
    STEP_REWRITE,
    STEP_WRITE,
    ChartSeriesInfo,
    Style,
    pick_variation,
    write_variables,
)
from blog_auto.writer.emphasis import EmphasisLimits, accept_emphasis
from blog_auto.writer.recent import RecentText, patterns_md
from blog_auto.writer.research import STEP_RESEARCH, drop_dead_sources, research_variables
from blog_auto.writer.review import (
    STEP_FACTCHECK,
    DraftLimits,
    Review,
    apply_number_reviews,
    carried_number_failures,
    combine,
    factcheck_variables,
    finalize_items,
    finalize_text,
    mechanical_failures,
    merge_factchecks,
    number_ids,
)
from blog_auto.writer.select import Pick

# 남은 글도 멈춤 — 한도는 다음 글도 같은 한도에, 인증은 전체 중단 (DESIGN §9)
STOP_KINDS = frozenset({FailureKind.LIMIT, FailureKind.AUTH})
# 키워드 탓인 실패 — 같은 키워드를 다시 고르지 않게
KEYWORD_FAULT_KINDS = frozenset({FailureKind.QUALITY, FailureKind.BUDGET})
# 글 폴더에 남은 것 — 검사를 통과한 리서치, 그 위에 원고까지
ResumeFrom = Literal["research", "draft"]


@dataclass
class WriteRun:
    """실행 하나에서 글마다 같이 쓰는 것."""

    settings: Settings
    connection: sqlite3.Connection
    run_id: int
    run_log: RunLog
    caller: StepCaller
    url_checker: UrlChecker
    today: date
    now: Callable[[], datetime]
    rng: random.Random
    style: Style
    rules: tuple[Rule, ...]
    charts: list[ChartSeriesInfo]
    recent: list[RecentText]  # 유사도 대조 대상 (새 글부터)
    references: list[tuple[str, str]]  # 참고 샘플 (「<팩>/<글번호>」, 글자) — 그대로 겹치면 실패 (D55)
    topic_policy: str
    painter: Painter


@dataclass(frozen=True)
class PostOutcome:
    number: int
    keyword: str
    format: Topic
    post_id: int
    post_dir: Path
    status: str
    reason: str | None
    title: str | None
    failure: FailureKind | None
    rewrites: int
    notes: tuple[str, ...]
    revised_reviews: int = 0  # 재작성에 넘긴 검토 항목 수 — 회차를 합친 것 (D120)
    # AI 마무리가 고친 지적 · 판정해 그대로 둔 검토 항목 수 — 사람에게 가지 않고 gate.json 에 판정과 함께 (D136)
    fixed_findings: int = 0
    kept_reviews: int = 0
    resume_from: ResumeFrom | None = None  # blog rewrite 로 이어 쓸 수 있는 자리 — None 이면 리서치도 없음


@dataclass
class _Record:
    """gate.json — 리서치 시도 · 검사 회차 · 실패를 남긴다 (도중에 멈춰도 그때까지)."""

    variation: dict[str, str] = field(default_factory=dict)
    research: list[dict[str, Any]] = field(default_factory=list)
    rounds: list[dict[str, Any]] = field(default_factory=list)
    omitted: list[str] = field(default_factory=list)
    emphasis_dropped: list[str] = field(default_factory=list)
    finalize: dict[str, Any] | None = None  # AI 마무리 — 넘긴 지적 · 회차마다 판정과 다시 본 자동 검사 (D136)
    failure: str | None = None


class _Quality(Exception):
    """검사에 끝내 걸림 — 재작성 · 리서치 재실행을 다 쓴 뒤."""


def write_post(run: WriteRun, pick: Pick, keyword_id: int, number: int) -> PostOutcome:
    post_dir = run.run_log.run_dir / f"post-{number:02d}-k{keyword_id}"
    post_dir.mkdir(parents=True, exist_ok=False)
    post_id = insert_post(
        run.connection,
        run_id=run.run_id,
        keyword_id=keyword_id,
        fmt=pick.format,
        search_intent=pick.search_intent,
        post_dir=post_dir.relative_to(run.run_log.runs_dir).as_posix(),
        created_at=iso(run.now()),
    )
    flow = _PostFlow(run, pick, number, post_id, post_dir)
    run.run_log.event("write", "post_start", post_id=post_id, keyword=pick.candidate.keyword, format=pick.format)
    try:
        draft, review = flow.run()
    except AgentStepError as exc:
        return flow.finish(STATUS_SKIPPED, f"{exc.kind} — {exc}", exc.kind, keyword_id)
    except _Quality as exc:
        return flow.finish(STATUS_GATE_FAILED, str(exc), FailureKind.QUALITY, keyword_id)
    except RenderError as exc:
        return flow.finish(STATUS_SKIPPED, f"이미지를 만들지 못했습니다 — {exc}", FailureKind.OTHER, keyword_id)
    finally:
        flow.save_record()
    return flow.finish(STATUS_DRAFTED, None, None, keyword_id, title=draft.title, review=review)


class _PostFlow:
    def __init__(self, run: WriteRun, pick: Pick, number: int, post_id: int, post_dir: Path) -> None:
        self._run = run
        self._pick = pick
        self._number = number
        self._post_id = post_id
        self._dir = post_dir
        self._raw = post_dir / "raw"
        self._record = _Record()
        self._rewrites = 0
        self._revised = 0
        self._fixed = 0
        self._kept = 0
        self._last_review: Review | None = None
        self._resume_from: ResumeFrom | None = None

    def run(self) -> tuple[PostDraft, Review]:
        research = self._research()
        self._resume_from = "research"
        update_post(self._run.connection, self._post_id, status=STATUS_RESEARCHED)
        draft, review = self._write(research)
        self._package(draft, review, research)
        return draft, review

    # ------------------------------------------------------------ 리서치 (검사 실패 시 다시)
    def _research(self) -> Research:
        settings = self._run.settings
        feedback: list[str] = []
        for _ in range(settings.run.max_research_reruns + 1):
            prompt = render_prompt(
                "research.md",
                **research_variables(
                    today=self._run.today,
                    keyword=self._pick.candidate.keyword,
                    fmt=self._pick.format,
                    search_intent=self._pick.search_intent,
                    official_domains=settings.writer.official_domains,
                    retry_feedback=feedback,
                ),
            )
            research, session_id = self._call(STEP_RESEARCH, settings.agent.steps.research, prompt, Research)
            checks = {str(source.url): self._run.url_checker.check(str(source.url)) for source in research.sources}
            cleaned, dropped = drop_dead_sources(research, checks)
            problems = check_research(
                cleaned,
                fmt=self._pick.format,
                min_queries=settings.gates.min_queries,
                min_sources=settings.gates.min_sources,
                policy_min_official=settings.gates.policy_min_official,
                official_domains=settings.writer.official_domains,
            )
            self._record.research.append(
                {
                    "session_id": session_id,
                    "problems": problems,
                    "dropped": dropped,
                    "url_checks": {
                        url: {"status": check.status, "detail": check.detail} for url, check in checks.items()
                    },
                }
            )
            _write_json(self._dir / "research.json", cleaned.model_dump(mode="json"))
            if not problems:
                return cleaned
            feedback = [*problems, *dropped]
        raise _Quality(f"리서치 검사 실패 — {' / '.join(feedback)}")

    # ------------------------------------------------------------ 작성 · 검사 · 재작성
    def _write(self, research: Research) -> tuple[PostDraft, Review]:
        run, pick = self._run, self._pick
        variation = pick_variation(run.style.variations_file, run.rng)
        self._record.variation = variation
        allowed = allowed_values(run.today, [pick.candidate.keyword, pick.search_intent])
        patterns = patterns_md(run.recent[: run.settings.writer.avoid_recent_count])

        def variables(feedback: tuple[str, ...], previous: PostDraft | None, finalize: bool = False) -> dict[str, Any]:
            return write_variables(
                today=run.today,
                keyword=pick.candidate.keyword,
                fmt=pick.format,
                search_intent=pick.search_intent,
                research=research,
                style=run.style,
                variation=variation,
                recent_patterns=patterns,
                charts=run.charts,
                illustration_max=run.settings.writer.illustration_max,
                banned_md=banned_md(run.rules),
                length_min=run.settings.writer.length_min,
                length_max=run.settings.writer.length_max,
                line_chars_max=run.settings.writer.line_chars_max,
                block_lines_max=run.settings.writer.block_lines_max,
                thumbnail_line_chars_max=run.settings.writer.thumbnail_line_chars_max,
                emphasis_bold_max=run.settings.writer.emphasis_bold_max,
                emphasis_accent_max=run.settings.writer.emphasis_accent_max,
                emphasis_accent_chars_max=run.settings.writer.emphasis_accent_chars_max,
                table_columns_max=run.settings.writer.table_columns_max,
                table_cell_chars_max=run.settings.writer.table_cell_chars_max,
                rewrite_feedback=feedback,
                previous=previous,
                finalize=finalize,
            )

        prompt = render_prompt("write.md", **variables((), None))
        draft, _ = self._call(STEP_WRITE, run.settings.agent.steps.write, prompt, PostDraft)
        _write_json(self._dir / "draft.json", draft.model_dump(mode="json"))
        self._resume_from = "draft"
        # 검토 항목만 남아 통과한 원고 — 검토 재작성이 검사에 걸리면 이것으로 돌아가 마무리한다 (D120 · D136)
        passing: tuple[PostDraft, Review] | None = None
        from_earlier = False
        while True:
            review = self._review(draft, research, allowed)
            self._last_review = review
            if review.passed and not review.should_fix:
                return draft, review
            if review.passed:
                passing = (draft, review)
            elif passing is not None:
                draft, review = passing
                from_earlier = True
                break
            if self._rewrites >= run.settings.run.max_rewrites:
                break
            self._rewrites += 1
            self._revised += len(review.should_fix)
            prompt = render_prompt("write.md", **variables((*review.failures, *review.revisions), draft))
            draft, _ = self._call(STEP_REWRITE, run.settings.agent.steps.rewrite, prompt, PostDraft)
            _write_json(self._dir / f"draft-rewrite-{self._rewrites}.json", draft.model_dump(mode="json"))
        return self._finalize(draft, review, research, allowed, variables, from_earlier=from_earlier)

    def _finalize(
        self,
        draft: PostDraft,
        review: Review,
        research: Research,
        allowed: frozenset[Decimal],
        variables: Callable[[tuple[str, ...], PostDraft | None, bool], dict[str, Any]],
        *,
        from_earlier: bool,
    ) -> tuple[PostDraft, Review]:
        """AI 마무리 (D136) — 남은 지적은 AI 가 고치거나(반드시 고칠 것은 언제나) 판정해 최종본을 쓰고, AI 검증 없이
        자동 검사만 다시 본다. 걸리면 그 사유만 고치는 마무리를 `finalize_max_rounds` 번까지."""
        settings = self._run.settings
        items = finalize_items(review.findings)
        texts = [finalize_text(item_id, finding) for item_id, finding in items.items()]
        rounds: list[dict[str, Any]] = []
        record: dict[str, Any] = {"from_earlier_draft": from_earlier, "findings": texts, "rounds": rounds}
        self._record.finalize = record
        feedback = (*review.checks, *texts, *self._readability(draft))
        current = draft
        problems: list[str] = []
        for number in range(1, settings.run.finalize_max_rounds + 1):
            prompt = render_prompt("write.md", **variables(feedback, current, True))
            try:
                result, _ = self._call(STEP_FINALIZE, settings.agent.steps.finalize, prompt, FinalDraft)
            except AgentStepError as exc:
                if exc.kind in STOP_KINDS or not review.passed:
                    raise
                # 통과한 원고는 버리지 않는다 — 남은 검토는 고치지 못한 채 저장 (D120)
                left = len(review.should_fix)
                note = f"AI 마무리 호출 실패({exc.kind}) — 남은 검토 {left}건을 고치지 못하고 저장했습니다"
                record["error"] = f"{exc.kind} — {exc}"
                return draft, replace(review, should_fix=(), notes=(*review.notes, note))
            current = PostDraft.model_validate(result.model_dump(mode="json", exclude={"decisions"}))
            _write_json(self._dir / f"draft-final-{number}.json", current.model_dump(mode="json"))
            problems = self._recheck(current, research, allowed, review.dismissed_flags)
            rounds.append(
                {
                    "decisions": [decision.model_dump(mode="json") for decision in result.decisions],
                    "decision_problems": _decision_problems(items, result.decisions) if number == 1 else [],
                    "problems": problems,
                }
            )
            if number == 1:
                known = [decision for decision in result.decisions if decision.id in items]
                self._fixed = sum(decision.verdict == "fixed" for decision in known)
                self._kept = sum(decision.verdict == "kept" for decision in known)
            if not problems:
                drafted = set(self._readability(draft))
                notes = (*(note for note in review.notes if note not in drafted), *self._readability(current))
                return current, replace(
                    review, failures=(), should_fix=(), revisions=(), notes=notes, checks=(), findings=()
                )
            feedback = tuple(problems)
        raise _Quality(f"AI 마무리 {settings.run.finalize_max_rounds}번 뒤에도 자동 검사 실패 {len(problems)}건")

    def _recheck(
        self, draft: PostDraft, research: Research, allowed: frozenset[Decimal], dismissed: tuple[NumberFlag, ...]
    ) -> list[str]:
        """AI 마무리 원고의 자동 검사 — 기계 검사와 숫자 대조만. AI 검증은 다시 하지 않는다 (D136)."""
        numbers = carried_number_failures(flag_numbers(draft, research, allowed), dismissed)
        return [*self._mechanical(draft, research, allowed), *numbers]

    def _readability(self, draft: PostDraft) -> list[str]:
        writer = self._run.settings.writer
        return readability_notes(
            draft.blocks,
            line_chars_max=writer.line_chars_max,
            block_lines_max=writer.block_lines_max,
            table_cell_chars_max=writer.table_cell_chars_max,
        )

    def _mechanical(self, draft: PostDraft, research: Research, allowed: frozenset[Decimal]) -> list[str]:
        run, pick = self._run, self._pick
        settings = run.settings
        return mechanical_failures(
            draft,
            research=research,
            fmt=pick.format,
            allowed=allowed,
            rules=run.rules,
            limits=DraftLimits(
                illustration_max=settings.writer.illustration_max,
                length_min=settings.writer.length_min,
                length_max=settings.writer.length_max,
                similarity_max=settings.gates.similarity_max,
                reference_overlap_min_chars=settings.gates.reference_overlap_min_chars,
                thumbnail_line_chars_max=settings.writer.thumbnail_line_chars_max,
                table_columns_max=settings.writer.table_columns_max,
            ),
            chart_series=[chart.series_id for chart in run.charts],
            sticker_emotions=run.style.sticker_emotions,
            recent_bodies=[(text.label, text.body) for text in run.recent],
            references=run.references,
        )

    def _review(self, draft: PostDraft, research: Research, allowed: frozenset[Decimal]) -> Review:
        run, pick = self._run, self._pick
        settings = run.settings
        mechanical = self._mechanical(draft, research, allowed)
        flagged = number_ids(flag_numbers(draft, research, allowed))
        prompt = render_prompt(
            "factcheck.md",
            **factcheck_variables(
                today=run.today,
                keyword=pick.candidate.keyword,
                fmt=pick.format,
                search_intent=pick.search_intent,
                research=research,
                draft=draft,
                topic_policy=run.topic_policy,
                flagged=flagged,
            ),
        )
        checks: list[FactCheck] = []
        errors: list[str] = []
        for _ in range(settings.run.factcheck_samples):
            try:
                check, _ = self._call(STEP_FACTCHECK, settings.agent.steps.factcheck, prompt, FactCheck)
            except AgentStepError as exc:
                if exc.kind in STOP_KINDS:
                    raise
                # 검토 단계 실패는 남은 검증 · 기계 결과로 진행 (D95 · D135) — 모두 실패면 걸린 숫자는 모두 실패
                errors.append(f"{exc.kind} — {exc}")
                continue
            checks.append(check)
        factcheck = merge_factchecks(checks) if checks else None
        review = combine(
            mechanical,
            apply_number_reviews(flagged, None if factcheck is None else factcheck.number_reviews),
            factcheck,
            None if checks else " / ".join(errors),
            blocks=draft.blocks,
        )
        # 가독성만으로는 재작성하지 않는다 — 다른 까닭으로 재작성할 때 함께 넘긴다 (D56 · D120)
        readability = self._readability(draft)
        review = replace(review, notes=(*review.notes, *readability), revisions=(*review.revisions, *readability))
        self._record.rounds.append(
            {
                "rewrite": self._rewrites,
                "passed": review.passed,
                "failures": list(review.failures),
                "should_fix": list(review.should_fix),
                "revisions": list(review.revisions),
                "dismissed_numbers": list(review.dismissed_numbers),
                "notes": list(review.notes),
                "factcheck": None if factcheck is None else factcheck.model_dump(mode="json"),
                "factchecks": [check.model_dump(mode="json") for check in checks],
                "factcheck_errors": errors,
            }
        )
        return review

    # ------------------------------------------------------------ 일러스트 · 조립
    def _package(self, draft: PostDraft, review: Review, research: Research) -> None:
        run, pick = self._run, self._pick
        draft, svgs, omitted = self._illustrate(draft)
        writer = run.settings.writer
        limits = EmphasisLimits(writer.emphasis_bold_max, writer.emphasis_accent_max, writer.emphasis_accent_chars_max)
        blocks, self._record.emphasis_dropped = accept_emphasis(draft.blocks, limits)
        draft = draft.model_copy(update={"blocks": blocks})
        assembled = assemble(
            draft,
            research=research,
            keyword=pick.candidate.keyword,
            fmt=pick.format,
            search_intent=pick.search_intent,
            category=run.settings.blog.categories[pick.format],
            tone=run.style.tone,
            variation=self._record.variation,
            svgs=svgs,
            omitted=omitted,
            painter=run.painter,
            post_dir=self._dir,
            today=run.today,
            created_at=iso(run.now()),
        )
        self._record.omitted = list(assembled.omitted)
        write_package(assembled, self._dir)

    def _illustrate(self, draft: PostDraft) -> tuple[PostDraft, dict[int, str], dict[int, str]]:
        """(대체 텍스트를 그림 설명으로 바꾼 글, 블록 번호 → 검사한 SVG, 블록 번호 → 뺄 사유). 일러스트는 선택이라
        한도 · 인증이 아닌 실패는 그 블록만 뺀다 (DESIGN §7.3)."""
        settings = self._run.settings
        blocks = list(draft.blocks)
        svgs: dict[int, str] = {}
        omitted: dict[int, str] = {}
        for index, block in enumerate(draft.blocks):
            if not (isinstance(block, ImageBlock) and block.kind == "illustration"):
                continue
            prompt = render_prompt("illustration.md", **illustration_variables(block.spec, settings))
            try:
                result, _ = self._call(STEP_ILLUSTRATION, settings.agent.steps.illustration, prompt, Illustration)
            except AgentStepError as exc:
                if exc.kind in STOP_KINDS:
                    raise
                omitted[index] = f"일러스트 호출 실패({exc.kind})"
                continue
            # 사람이 그림의 뜻까지 본다 (D41) — 검사에 걸린 것도 남김
            write_text_atomic(self._dir / "images" / f"block-{index}-illustration.svg", result.svg)
            reasons = check_svg(result.svg)
            if reasons:
                omitted[index] = f"SVG 검사 실패: {' / '.join(reasons)}"
                continue
            svgs[index] = result.svg
            blocks[index] = block.model_copy(update={"alt": result.alt})
        return draft.model_copy(update={"blocks": blocks}), svgs, omitted

    def _call[T: BaseModel](self, step_name: str, step: StepConfig, prompt: str, model: type[T]) -> tuple[T, str]:
        return call_with_retry(
            self._run.caller,
            step_name,
            step,
            prompt,
            model,
            raw_dir=self._raw,
            post_id=self._post_id,
            max_retries=self._run.settings.run.other_max_retries,
            log=self._run.run_log,
        )

    # ------------------------------------------------------------ 끝
    def finish(
        self,
        status: str,
        reason: str | None,
        failure: FailureKind | None,
        keyword_id: int,
        *,
        title: str | None = None,
        review: Review | None = None,
    ) -> PostOutcome:
        run = self._run
        now = iso(run.now())
        self._record.failure = reason
        with transaction(run.connection):
            update_post(run.connection, self._post_id, status=status, reason=reason, title=title)
            if failure is None:
                set_keyword_status(run.connection, keyword_id, status=STATUS_USED, reason=None, now=now)
            elif failure in KEYWORD_FAULT_KINDS:
                set_keyword_status(run.connection, keyword_id, status=KEYWORD_SKIPPED, reason=reason, now=now)
        last = review or self._last_review
        run.run_log.event("write", "post_finish", post_id=self._post_id, status=status, reason=reason)
        return PostOutcome(
            number=self._number,
            keyword=self._pick.candidate.keyword,
            format=self._pick.format,
            post_id=self._post_id,
            post_dir=self._dir,
            status=status,
            reason=reason,
            title=title,
            failure=failure,
            rewrites=self._rewrites,
            notes=() if last is None else last.notes,
            revised_reviews=self._revised,
            fixed_findings=self._fixed,
            kept_reviews=self._kept,
            resume_from=self._resume_from,
        )

    def save_record(self) -> None:
        _write_json(
            self._dir / "gate.json",
            {
                "variation": self._record.variation,
                "research": self._record.research,
                "rounds": self._record.rounds,
                "omitted": self._record.omitted,
                "emphasis_dropped": self._record.emphasis_dropped,
                "finalize": self._record.finalize,
                "failure": self._record.failure,
            },
        )


def _decision_problems(items: dict[str, Finding], decisions: list[Decision]) -> list[str]:
    """AI 마무리 판정의 응답 문제 — gate.json 에만 남기고 실패로 다루지 않는다 (D136)."""
    decided = {decision.id for decision in decisions}
    problems = [f"판정이 빠짐: {item_id}" for item_id in items if item_id not in decided]
    problems += [f"모르는 id: {decision.id}" for decision in decisions if decision.id not in items]
    problems += [
        f"반드시 고칠 것을 그대로 둠: {decision.id}"
        for decision in decisions
        if decision.id in items and items[decision.id].severity == "must_fix" and decision.verdict == "kept"
    ]
    return problems


def _write_json(path: Path, value: Any) -> None:
    write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")
