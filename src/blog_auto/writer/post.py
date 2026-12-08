import random
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from blog_auto.agent.calls import AgentStepError, StepCaller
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
from blog_auto.db.season import link_keyword
from blog_auto.fileio import write_bytes_atomic, write_json, write_text_atomic
from blog_auto.gates.banned import Rule, banned_md
from blog_auto.gates.location import block_location
from blog_auto.gates.numbers import NumberFlag, allowed_values, flag_numbers
from blog_auto.gates.readability import readability_notes
from blog_auto.gates.research import check_research
from blog_auto.gates.sources import UrlChecker
from blog_auto.gates.svg import check_svg
from blog_auto.images.photo import PhotoError, PhotoMaker, photo_prompt
from blog_auto.images.render import RenderError
from blog_auto.models import (
    Decision,
    FactCheck,
    FinalDraft,
    Finding,
    Illustration,
    ImageBlock,
    PhotoCheck,
    PostDraft,
    Research,
)
from blog_auto.runlog import RunLog
from blog_auto.writer.assemble import (
    STEP_ILLUSTRATION,
    Painter,
    assemble,
    illustration_variables,
    pick_title_card_palette,
    write_package,
)
from blog_auto.writer.caller import call_with_retry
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
from blog_auto.writer.titles import TitleSearch

STOP_KINDS = frozenset({FailureKind.LIMIT, FailureKind.AUTH})
STEP_PHOTO_CHECK = "PHOTO_CHECK"
PHOTO_SEED_LIMIT = 2**31
PHOTO_PROBLEM_NAMES = {
    "text": "글자 · 로고",
    "mismatch": "장면 다름",
    "anatomy": "손 · 얼굴 · 몸",
    "food": "음식 생김새",
    "real": "실제 대상으로 보임",
    "other": "기타",
}
KEYWORD_FAULT_KINDS = frozenset({FailureKind.QUALITY, FailureKind.BUDGET})
ResumeFrom = Literal["research", "draft"]


@dataclass
class WriteRun:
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
    recent: list[RecentText]
    references: list[tuple[str, str]]
    topic_policy: str
    painter: Painter
    title_search: TitleSearch
    photo_maker: PhotoMaker
    photo_stop: str | None = None
    title_card_backgrounds: list[str] = field(default_factory=list)
    written_titles: list[tuple[str, str]] = field(default_factory=list)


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
    revised_reviews: int = 0
    fixed_findings: int = 0
    kept_reviews: int = 0
    resume_from: ResumeFrom | None = None


@dataclass
class _Record:
    variation: dict[str, str] = field(default_factory=dict)
    research: list[dict[str, Any]] = field(default_factory=list)
    rounds: list[dict[str, Any]] = field(default_factory=list)
    omitted: list[str] = field(default_factory=list)
    photos: list[dict[str, Any]] = field(default_factory=list)
    emphasis_dropped: list[str] = field(default_factory=list)
    title_search: dict[str, Any] | None = None
    finalize: dict[str, Any] | None = None
    failure: str | None = None


class _Quality(Exception):
    pass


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
        self._top_titles: tuple[str, ...] = ()
        self._title_search_problem: str | None = None
        self._photo_notes: list[str] = []

    def run(self) -> tuple[PostDraft, Review]:
        research = self._research()
        self._resume_from = "research"
        update_post(self._run.connection, self._post_id, status=STATUS_RESEARCHED)
        draft, review = self._write(research)
        self._package(draft, review, research)
        return draft, review

    def _research(self) -> Research:
        settings = self._run.settings
        feedback: list[str] = []
        for _ in range(settings.writer.max_research_reruns + 1):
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
                fmt_config=settings.formats[self._pick.format],
                min_queries=settings.gates.min_queries,
                min_sources=settings.gates.min_sources,
                min_official=settings.gates.min_official,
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
            write_json(self._dir / "research.json", cleaned.model_dump(mode="json"))
            if not problems:
                return cleaned
            feedback = [*problems, *dropped]
        raise _Quality(f"리서치 검사 실패 — {' / '.join(feedback)}")

    def _write(self, research: Research) -> tuple[PostDraft, Review]:
        run, pick = self._run, self._pick
        variation = pick_variation(run.style.variations_file, run.rng)
        self._record.variation = variation
        top = run.title_search(pick.candidate.keyword)
        self._top_titles = top.titles
        self._record.title_search = {"compared": len(top.titles), "problem": top.problem}
        self._title_search_problem = top.problem
        if top.problem is not None:
            run.run_log.event("write", "title_search_unavailable", post_id=self._post_id, problem=top.problem)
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
                banned_md=banned_md(run.rules),
                writer=run.settings.writer,
                rewrite_feedback=feedback,
                previous=previous,
                finalize=finalize,
            )

        prompt = render_prompt("write.md", **variables((), None))
        draft, _ = self._call(STEP_WRITE, run.settings.agent.steps.write, prompt, PostDraft)
        write_json(self._dir / "draft.json", draft.model_dump(mode="json"))
        self._resume_from = "draft"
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
            if self._rewrites >= run.settings.writer.max_rewrites:
                break
            self._rewrites += 1
            self._revised += len(review.should_fix)
            prompt = render_prompt("write.md", **variables((*review.failures, *review.revisions), draft))
            draft, _ = self._call(STEP_REWRITE, run.settings.agent.steps.rewrite, prompt, PostDraft)
            write_json(self._dir / f"draft-rewrite-{self._rewrites}.json", draft.model_dump(mode="json"))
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
        settings = self._run.settings
        items = finalize_items(review.findings)
        texts = [finalize_text(item_id, finding) for item_id, finding in items.items()]
        rounds: list[dict[str, Any]] = []
        record: dict[str, Any] = {"from_earlier_draft": from_earlier, "findings": texts, "rounds": rounds}
        self._record.finalize = record
        feedback = (*review.checks, *texts, *self._readability(draft))
        current = draft
        problems: list[str] = []
        for number in range(1, settings.writer.finalize_max_rounds + 1):
            prompt = render_prompt("write.md", **variables(feedback, current, True))
            try:
                result, _ = self._call(STEP_FINALIZE, settings.agent.steps.finalize, prompt, FinalDraft)
            except AgentStepError as exc:
                if exc.kind in STOP_KINDS or not review.passed:
                    raise
                left = len(review.should_fix)
                note = f"AI 마무리 호출 실패({exc.kind}) — 남은 검토 {left}건을 고치지 못하고 저장했습니다"
                record["error"] = f"{exc.kind} — {exc}"
                return draft, replace(review, notes=(*review.notes, note))
            current = PostDraft.model_validate(result.model_dump(mode="json", exclude={"decisions"}))
            write_json(self._dir / f"draft-final-{number}.json", current.model_dump(mode="json"))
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
                return current, replace(review, checks=(), findings=(), readability=(), notes=notes)
            feedback = tuple(problems)
        raise _Quality(f"AI 마무리 {settings.writer.finalize_max_rounds}번 뒤에도 자동 검사 실패 {len(problems)}건")

    def _recheck(
        self, draft: PostDraft, research: Research, allowed: frozenset[Decimal], dismissed: tuple[NumberFlag, ...]
    ) -> list[str]:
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
            today=run.today,
            keyword=pick.candidate.keyword,
            research=research,
            fmt=pick.format,
            fmt_config=settings.formats[pick.format],
            allowed=allowed,
            rules=run.rules,
            limits=DraftLimits(
                illustration_max=settings.writer.illustration_max,
                photo_min=settings.writer.photo_min,
                photo_max=settings.writer.photo_max,
                photo_offset_max=settings.writer.photo_offset_max,
                length_min=settings.writer.length_min,
                length_max=settings.writer.length_max,
                keyword_count_min=settings.writer.keyword_count_min,
                keyword_count_max=settings.writer.keyword_count_max,
                similarity_max=settings.gates.similarity_max,
                title_similarity_max=settings.gates.title_similarity_max,
                reference_overlap_min_chars=settings.gates.reference_overlap_min_chars,
                thumbnail_line_chars_max=settings.writer.thumbnail_line_chars_max,
                card_lines_min=settings.writer.card_lines_min,
                card_lines_max=settings.writer.card_lines_max,
                card_line_chars_max=settings.writer.card_line_chars_max,
                table_columns_max=settings.writer.table_columns_max,
            ),
            chart_series=[chart.series_id for chart in run.charts],
            sticker_emotions=run.style.sticker_emotions,
            recent_bodies=[(text.label, text.body) for text in run.recent],
            recent_titles=[*run.written_titles, *((text.label, text.title) for text in run.recent)],
            top_titles=self._top_titles,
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
        for _ in range(settings.writer.factcheck_samples):
            try:
                check, _ = self._call(STEP_FACTCHECK, settings.agent.steps.factcheck, prompt, FactCheck)
            except AgentStepError as exc:
                if exc.kind in STOP_KINDS:
                    raise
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
        readability = self._readability(draft)
        review = replace(review, notes=(*review.notes, *readability), readability=tuple(readability))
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

    def _package(self, draft: PostDraft, review: Review, research: Research) -> None:
        run, pick = self._run, self._pick
        draft, svgs, omitted = self._illustrate(draft)
        photos = self._photograph(draft, omitted)
        writer = run.settings.writer
        limits = EmphasisLimits(writer.emphasis_bold_max, writer.emphasis_accent_max, writer.emphasis_accent_chars_max)
        blocks, self._record.emphasis_dropped = accept_emphasis(draft.blocks, limits)
        draft = draft.model_copy(update={"blocks": blocks})
        recent_backgrounds = [*run.title_card_backgrounds, *(text.title_card_background for text in run.recent)]
        palette = pick_title_card_palette(run.settings.images, recent_backgrounds, run.rng)
        assembled = assemble(
            draft,
            research=research,
            keyword=pick.candidate.keyword,
            fmt=pick.format,
            search_intent=pick.search_intent,
            theme=pick.theme,
            category=run.settings.blog.categories[pick.format],
            tone=run.style.tone,
            variation=self._record.variation,
            title_card_palette=palette,
            svgs=svgs,
            photos=photos,
            omitted=omitted,
            painter=run.painter,
            post_dir=self._dir,
            today=run.today,
            created_at=iso(run.now()),
        )
        self._record.omitted = list(assembled.omitted)
        write_package(assembled, self._dir)
        run.title_card_backgrounds.insert(0, palette.background)
        run.written_titles.insert(0, (f"{run.today.isoformat()} 「{draft.title}」", draft.title))

    def _illustrate(self, draft: PostDraft) -> tuple[PostDraft, dict[int, str], dict[int, str]]:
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
            write_text_atomic(self._dir / "images" / f"block-{index}-illustration.svg", result.svg)
            reasons = check_svg(result.svg)
            if reasons:
                omitted[index] = f"SVG 검사 실패: {' / '.join(reasons)}"
                continue
            svgs[index] = result.svg
            blocks[index] = block.model_copy(update={"alt": result.alt})
        return draft.model_copy(update={"blocks": blocks}), svgs, omitted

    def _photograph(self, draft: PostDraft, omitted: dict[int, str]) -> dict[int, Path]:
        run = self._run
        photos: dict[int, Path] = {}
        unchecked: list[str] = []
        for index, block in enumerate(draft.blocks):
            if not (isinstance(block, ImageBlock) and block.kind == "photo"):
                continue
            where = block_location(draft.blocks, index)
            if run.photo_stop is not None:
                problem = f"만들지 못함 — {run.photo_stop}"
                omitted[index] = f"생성 사진 {problem}"
                self._photo_notes.append(f"생성 사진 1장 뺌({where}) — {problem}")
                continue
            path, problem, checked = self._make_photo(index, block)
            if path is None:
                omitted[index] = f"생성 사진 {problem}"
                self._photo_notes.append(f"생성 사진 1장 뺌({where}) — {problem}")
                continue
            photos[index] = path
            if not checked:
                unchecked.append(where)
        if unchecked:
            places = " · ".join(unchecked)
            self._photo_notes.append(f"생성 사진 {len(unchecked)}장은 확인하지 못했습니다({places}) — 발행 전에 보세요")
        return photos

    def _make_photo(self, index: int, block: ImageBlock) -> tuple[Path | None, str, bool]:
        run = self._run
        settings = run.settings
        prompt = photo_prompt(block.spec)
        attempts: list[dict[str, Any]] = []
        self._record.photos.append({"block": index, "prompt": prompt, "attempts": attempts})
        problems: list[str] = []
        for number in range(1, settings.images.photo_regenerate_max + 2):
            seed = run.rng.randrange(PHOTO_SEED_LIMIT)
            try:
                photo = run.photo_maker.make(prompt, seed=seed, post_id=self._post_id)
            except PhotoError as exc:
                attempts.append({"seed": seed, "error": str(exc)})
                if exc.stops_run:
                    run.photo_stop = str(exc)
                return None, f"만들지 못함 — {exc}", True
            path = self._dir / "images" / f"photo-{index}-{number}{photo.suffix}"
            write_bytes_atomic(path, photo.data)
            attempt: dict[str, Any] = {"seed": seed, "file": path.name, "neurons": photo.neurons}
            attempts.append(attempt)
            try:
                check, _ = self._call(
                    STEP_PHOTO_CHECK,
                    settings.agent.steps.photo_check,
                    render_prompt("photo_check.md", scene=block.spec),
                    PhotoCheck,
                    images=(path,),
                )
            except AgentStepError as exc:
                if exc.kind in STOP_KINDS:
                    raise
                attempt["check_error"] = str(exc)
                return path, "", False
            attempt["check"] = check.model_dump(mode="json")
            if check.passed():
                return path, "", True
            problems += [PHOTO_PROBLEM_NAMES[problem.code] for problem in check.problems] or ["판정이 다시"]
        names = " · ".join(dict.fromkeys(problems))
        return None, f"확인을 {len(attempts)}번 통과하지 못함({names})", True

    def _call[T: BaseModel](
        self, step_name: str, step: StepConfig, prompt: str, model: type[T], *, images: tuple[Path, ...] = ()
    ) -> tuple[T, str]:
        return call_with_retry(
            self._run.caller,
            step_name,
            step,
            prompt,
            model,
            raw_dir=self._raw,
            post_id=self._post_id,
            max_retries=self._run.settings.writer.other_max_retries,
            log=self._run.run_log,
            images=images,
        )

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
            season = self._pick.candidate.season
            if season is not None and (failure is None or failure in KEYWORD_FAULT_KINDS):
                link_keyword(run.connection, keyword_id, season.signature)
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
            notes=(
                *(() if self._title_search_problem is None else (self._title_search_problem,)),
                *(self._photo_notes if status == STATUS_DRAFTED else ()),
                *(() if last is None else last.notes),
            ),
            revised_reviews=self._revised,
            fixed_findings=self._fixed,
            kept_reviews=self._kept,
            resume_from=self._resume_from,
        )

    def save_record(self) -> None:
        write_json(
            self._dir / "gate.json",
            {
                "variation": self._record.variation,
                "research": self._record.research,
                "rounds": self._record.rounds,
                "omitted": self._record.omitted,
                "photos": self._record.photos,
                "emphasis_dropped": self._record.emphasis_dropped,
                "title_search": self._record.title_search,
                "finalize": self._record.finalize,
                "failure": self._record.failure,
            },
        )


def _decision_problems(items: dict[str, Finding], decisions: list[Decision]) -> list[str]:
    decided = {decision.id for decision in decisions}
    problems = [f"판정이 빠짐: {item_id}" for item_id in items if item_id not in decided]
    problems += [f"모르는 id: {decision.id}" for decision in decisions if decision.id not in items]
    problems += [
        f"반드시 고칠 것을 그대로 둠: {decision.id}"
        for decision in decisions
        if decision.id in items and items[decision.id].severity == "must_fix" and decision.verdict == "kept"
    ]
    return problems
