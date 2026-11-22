"""다시 쓰기 — 글 폴더에 남은 선정 · 리서치로 작성부터 다시 한다 (`blog rewrite`, D123).

선정 · 리서치는 호출하지 않고 저장된 값을 돌려준다 — 리서치 몫의 사용량을 아낀다(D108). 작성 · 검사 · 검증 · 재작성 ·
일러스트 · 조립 · 임시저장은 `blog write` 와 같다. `keep_draft` 면 작성도 저장된 원고를 돌려줘 검사 · 검증 · 검토
재작성만 돈다 — 저장한 글의 검토 항목을 끝까지 반영할 때 (D131). 원래 글은 최근 글 대조에서 뺀다 — 같은 리서치로
쓰면 비슷한 것이 당연하다.
"""

import random
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import BaseModel, ValidationError

from blog_auto.clock import now_kst
from blog_auto.config import Settings, StepConfig
from blog_auto.models import PostDraft, PostPackage, Research, SelectedTopic, SelectResult
from blog_auto.publisher.save import DriverFactory
from blog_auto.runlog import RunLog
from blog_auto.writer.caller import StepCaller
from blog_auto.writer.command import CallerFactory, PainterFactory, WriteOutcome, WriteRequest, claude_caller, run_write
from blog_auto.writer.drafting import STEP_WRITE
from blog_auto.writer.research import STEP_RESEARCH
from blog_auto.writer.select import MANUAL_CANDIDATE_ID, STEP_SELECT

REPLAYED_SESSIONS = {STEP_SELECT: "replay-select", STEP_RESEARCH: "replay-research", STEP_WRITE: "replay-write"}


class RewriteSourceError(Exception):
    """다시 쓸 글 폴더를 읽지 못함 — 메시지를 사용자에게 그대로 보여 준다."""


@dataclass(frozen=True)
class RewriteSource:
    post_dir: Path
    package: PostPackage
    research: Research
    recent_key: str | None  # runs/ 기준 글 폴더 — runs/ 밖의 글이면 None (최근 글 대조에 없다)


def load_rewrite_source(post_dir: Path, runs_dir: Path) -> RewriteSource:
    """post.json · research.json 을 읽는다. 없거나 깨졌으면 RewriteSourceError."""
    package = _read(post_dir / "post.json", PostPackage)
    research = _read(post_dir / "research.json", Research)
    try:
        recent_key: str | None = post_dir.resolve().relative_to(runs_dir.resolve()).as_posix()
    except ValueError:
        recent_key = None
    return RewriteSource(post_dir.resolve(), package, research, recent_key)


def _read[T: BaseModel](path: Path, model: type[T]) -> T:
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RewriteSourceError(
            f"{path.name} 이 없습니다: {path.parent}\n→ blog write · blog run 이 만든 글 폴더를 주세요"
        ) from exc
    except (OSError, UnicodeDecodeError, ValidationError) as exc:
        raise RewriteSourceError(f"{path} 를 읽지 못했습니다\n→ {exc}") from exc


class ReplayCaller:
    """선정 · 리서치(keep_draft 면 작성까지)는 저장된 값, 나머지 단계는 실제 호출."""

    def __init__(self, real: StepCaller, source: RewriteSource, *, keep_draft: bool = False) -> None:
        self._real = real
        topic = SelectedTopic(
            id=MANUAL_CANDIDATE_ID,
            format=source.package.format,
            search_intent=source.package.search_intent,
            reason="저장된 리서치로 다시 쓰기",
        )
        self._stored: dict[str, BaseModel] = {
            STEP_SELECT: SelectResult(selected=[topic], rejected=[]),
            STEP_RESEARCH: source.research,
        }
        if keep_draft:
            self._stored[STEP_WRITE] = PostDraft.model_validate(source.package.model_dump(mode="json"))

    def call[T: BaseModel](
        self,
        step_name: str,
        step: StepConfig,
        prompt: str,
        output_model: type[T],
        *,
        raw_dir: Path,
        post_id: int | None = None,
    ) -> tuple[T, str]:
        stored = self._stored.get(step_name)
        if stored is None:
            return self._real.call(step_name, step, prompt, output_model, raw_dir=raw_dir, post_id=post_id)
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
    driver_factory: DriverFactory | None = None,
    transport: httpx.BaseTransport | None = None,
    now: Callable[[], datetime] = now_kst,
    rng: random.Random | None = None,
) -> WriteOutcome:
    """caller_factory 는 선정 · 리서치 밖 단계를 부를 쪽 — 없으면 `claude -p`."""
    real = caller_factory or claude_caller(settings)

    def replay(connection: sqlite3.Connection, run_id: int, run_log: RunLog) -> StepCaller:
        run_log.event("rewrite", "source", post_dir=str(source.post_dir), keep_draft=keep_draft)
        return ReplayCaller(real(connection, run_id, run_log), source, keep_draft=keep_draft)

    package = source.package
    return run_write(
        settings,
        WriteRequest(keyword=package.keyword, pick=1, fmt=package.format, tone=tone, save=save),
        trigger_type="MANUAL",
        caller_factory=replay,
        painter_factory=painter_factory,
        driver_factory=driver_factory,
        transport=transport,
        now=now,
        rng=rng,
        exclude_recent=() if source.recent_key is None else (source.recent_key,),
    )
