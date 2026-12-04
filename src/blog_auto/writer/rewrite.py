import json
import random
import re
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from blog_auto.agent.calls import StepCaller
from blog_auto.clock import now_kst
from blog_auto.config import Settings, StepConfig, Topic
from blog_auto.images.photo import PhotoMakerFactory
from blog_auto.models import PostDraft, PostPackage, Research, SelectedTopic, SelectResult
from blog_auto.publisher.save import DriverFactory
from blog_auto.runlog import RunLog
from blog_auto.writer.command import CallerFactory, PainterFactory, WriteOutcome, WriteRequest, claude_caller, run_write
from blog_auto.writer.drafting import STEP_WRITE
from blog_auto.writer.research import STEP_RESEARCH
from blog_auto.writer.select import MANUAL_CANDIDATE_ID, STEP_SELECT, Pick

REPLAYED_SESSIONS = {STEP_SELECT: "replay-select", STEP_RESEARCH: "replay-research", STEP_WRITE: "replay-write"}
POST_DIR_NAME = re.compile(r"post-(\d+)-k(\d+)")
LATER_DRAFT_FILES = (re.compile(r"draft-final-(\d+)\.json"), re.compile(r"draft-rewrite-(\d+)\.json"))
_PICK = TypeAdapter(Pick)


class RewriteSourceError(Exception):
    pass


@dataclass(frozen=True)
class RewriteSource:
    post_dir: Path
    keyword: str
    format: Topic
    search_intent: str
    theme: str | None
    research: Research
    draft: PostDraft | None
    recent_key: str | None


def load_rewrite_source(post_dir: Path, runs_dir: Path) -> RewriteSource:
    research = _read(post_dir / "research.json", Research)
    if (post_dir / "post.json").exists():
        package = _read(post_dir / "post.json", PostPackage)
        keyword, fmt, search_intent, theme = package.keyword, package.format, package.search_intent, package.theme
        draft: PostDraft | None = PostDraft.model_validate(package.model_dump(mode="json"))
    else:
        pick = _selected_pick(post_dir)
        keyword, fmt, search_intent, theme = pick.candidate.keyword, pick.format, pick.search_intent, pick.theme
        draft = _last_draft(post_dir)
    try:
        recent_key: str | None = post_dir.resolve().relative_to(runs_dir.resolve()).as_posix()
    except ValueError:
        recent_key = None
    return RewriteSource(post_dir.resolve(), keyword, fmt, search_intent, theme, research, draft, recent_key)


def _selected_pick(post_dir: Path) -> Pick:
    named = POST_DIR_NAME.fullmatch(post_dir.name)
    if named is None:
        raise RewriteSourceError(
            f"post.json 이 없고 글 폴더 이름이 post-NN-k<ID> 가 아닙니다: {post_dir}\n"
            "→ blog write · blog post · blog run 이 만든 글 폴더를 주세요"
        )
    number, keyword_id = int(named[1]), int(named[2])
    select_file = post_dir.parent / "select.json"
    try:
        selection = json.loads(select_file.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RewriteSourceError(
            f"post.json 도 그 실행의 select.json 도 없습니다: {post_dir}\n"
            "→ blog write · blog post · blog run 이 만든 글 폴더를 주세요"
        ) from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RewriteSourceError(f"{select_file} 를 읽지 못했습니다\n→ {exc}") from exc
    picks = selection.get("picks") if isinstance(selection, dict) else None
    if not isinstance(picks, list) or not 1 <= number <= len(picks):
        raise RewriteSourceError(
            f"{select_file} 에 {number}번째 글의 선정이 없습니다\n→ 글 폴더와 실행 폴더를 확인하세요"
        )
    try:
        pick = _PICK.validate_python(picks[number - 1])
    except ValidationError as exc:
        raise RewriteSourceError(f"{select_file} 의 {number}번째 선정을 읽지 못했습니다\n→ {exc}") from exc
    if pick.candidate.keyword_id is not None and pick.candidate.keyword_id != keyword_id:
        raise RewriteSourceError(
            f"글 폴더의 키워드 ID(k{keyword_id})가 {select_file} 의 {number}번째 선정"
            f"(「{pick.candidate.keyword}」 k{pick.candidate.keyword_id})과 다릅니다\n"
            "→ 글 폴더 이름을 바꾸지 않았는지 확인하세요"
        )
    return pick


def _last_draft(post_dir: Path) -> PostDraft | None:
    for pattern in LATER_DRAFT_FILES:
        numbered = [(int(found[1]), path) for path in post_dir.iterdir() if (found := pattern.fullmatch(path.name))]
        if numbered:
            return _read(max(numbered, key=lambda item: item[0])[1], PostDraft)
    first = post_dir / "draft.json"
    return _read(first, PostDraft) if first.exists() else None


def _read[T: BaseModel](path: Path, model: type[T]) -> T:
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RewriteSourceError(
            f"{path.name} 이 없습니다: {path.parent}\n→ blog write · blog post · blog run 이 만든 글 폴더를 주세요"
        ) from exc
    except (OSError, UnicodeDecodeError, ValidationError) as exc:
        raise RewriteSourceError(f"{path} 를 읽지 못했습니다\n→ {exc}") from exc


def _with_saved_theme(settings: Settings, source: RewriteSource) -> Settings:
    themes = {**settings.blog.themes, source.format: () if source.theme is None else (source.theme,)}
    return settings.model_copy(update={"blog": settings.blog.model_copy(update={"themes": themes})})


class ReplayCaller:
    def __init__(self, real: StepCaller, source: RewriteSource, *, keep_draft: bool = False) -> None:
        self._real = real
        topic = SelectedTopic(
            id=MANUAL_CANDIDATE_ID,
            format=source.format,
            search_intent=source.search_intent,
            reason="저장된 리서치로 다시 쓰기",
            theme=source.theme,
        )
        self._stored: dict[str, BaseModel] = {
            STEP_SELECT: SelectResult(selected=[topic], rejected=[]),
            STEP_RESEARCH: source.research,
        }
        if keep_draft:
            if source.draft is None:
                raise RuntimeError(f"내부 불변조건 위반: keep_draft 인데 원고가 없음 ({source.post_dir})")
            self._stored[STEP_WRITE] = source.draft

    def call[T: BaseModel](
        self,
        step_name: str,
        step: StepConfig,
        prompt: str,
        output_model: type[T],
        *,
        raw_dir: Path,
        post_id: int | None = None,
        images: Sequence[Path] = (),
    ) -> tuple[T, str]:
        stored = self._stored.get(step_name)
        if stored is None:
            return self._real.call(
                step_name, step, prompt, output_model, raw_dir=raw_dir, post_id=post_id, images=images
            )
        return output_model.model_validate(stored.model_dump(mode="json")), REPLAYED_SESSIONS[step_name]


def run_rewrite(
    settings: Settings,
    source: RewriteSource,
    *,
    tone: str | None,
    save: bool,
    keep_draft: bool = False,
    caller_factory: CallerFactory | None = None,
    painter_factory: PainterFactory | None = None,
    photo_factory: PhotoMakerFactory | None = None,
    driver_factory: DriverFactory | None = None,
    transport: httpx.BaseTransport | None = None,
    api_transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    rng: random.Random | None = None,
) -> WriteOutcome:
    if keep_draft and source.draft is None:
        raise RewriteSourceError(
            f"원고가 없어 --keep-draft 로 다시 쓸 수 없습니다 (작성 전에 멈춘 글): {source.post_dir}\n"
            "→ --keep-draft 없이 다시 쓰면 남은 리서치로 작성부터 합니다"
        )
    real = caller_factory or claude_caller(settings)

    def replay(connection: sqlite3.Connection, run_id: int, run_log: RunLog) -> StepCaller:
        run_log.event("rewrite", "source", post_dir=str(source.post_dir), keep_draft=keep_draft)
        return ReplayCaller(real(connection, run_id, run_log), source, keep_draft=keep_draft)

    return run_write(
        _with_saved_theme(settings, source),
        WriteRequest(keyword=source.keyword, pick=1, fmt=source.format, tone=tone, save=save),
        trigger_type="MANUAL",
        caller_factory=replay,
        painter_factory=painter_factory,
        photo_factory=photo_factory,
        driver_factory=driver_factory,
        transport=transport,
        api_transport=api_transport,
        now=now,
        rng=rng,
        exclude_recent=() if source.recent_key is None else (source.recent_key,),
    )
