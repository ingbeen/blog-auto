"""09 표본 — 저장된 리서치로 다시 쓰기. 운영 흐름(`run_write`)을 그대로 돌리되 선정 · 리서치만 저장된 값으로.

작성 · 검사 · 검증 · 재작성 · 일러스트 · 조립 · 미리보기는 실제로 돈다(사용량이 듦). 임시저장은 하지 않는다.
원래 글은 최근 글 유사도 대조에서 뺀다 — 같은 리서치로 쓰면 비슷한 것이 당연하다. 말투는 설정의 [style] tone.

실행: uv run python poc/style_rewrite.py <원래 글 폴더>   (예: runs/20261119-1226-5cc9/post-01-k425)
"""

import argparse
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from blog_auto.config import StepConfig, load_settings
from blog_auto.db.posts import RecentPost
from blog_auto.models import PostPackage, Research, SelectedTopic, SelectResult
from blog_auto.runlog import RunLog
from blog_auto.writer import command
from blog_auto.writer.caller import StepCaller
from blog_auto.writer.command import WriteRequest, run_write
from blog_auto.writer.recent import RecentText
from blog_auto.writer.research import STEP_RESEARCH
from blog_auto.writer.select import STEP_SELECT

REPLAYED = {STEP_SELECT: "replay-select", STEP_RESEARCH: "replay-research"}


class ReplayCaller:
    """선정 · 리서치는 저장된 값, 나머지 단계는 실제 호출."""

    def __init__(self, real: StepCaller, select: SelectResult, research: Research) -> None:
        self._real = real
        self._stored: dict[str, BaseModel] = {STEP_SELECT: select, STEP_RESEARCH: research}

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
        return output_model.model_validate(stored.model_dump(mode="json")), REPLAYED[step_name]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="원래 글 폴더 — post.json · research.json 이 있는 곳")
    args = parser.parse_args()
    source: Path = args.source.resolve()
    package = PostPackage.model_validate_json((source / "post.json").read_text(encoding="utf-8"))
    research = Research.model_validate_json((source / "research.json").read_text(encoding="utf-8"))
    settings = load_settings()
    select = SelectResult(
        selected=[
            SelectedTopic(
                id="c1", format=package.format, search_intent=package.search_intent, reason="저장된 리서치로 다시 쓰기"
            )
        ],
        rejected=[],
    )
    real_factory = command._claude_caller(settings)

    def factory(connection: sqlite3.Connection, run_id: int, run_log: RunLog) -> StepCaller:
        return ReplayCaller(real_factory(connection, run_id, run_log), select, research)

    original_load_recent = command.load_recent
    excluded = source.relative_to(settings.paths.runs_dir.resolve()).as_posix()

    def load_recent_without_source(runs_dir: Path, posts: Sequence[RecentPost]) -> tuple[list[RecentText], list[str]]:
        return original_load_recent(runs_dir, [post for post in posts if post.post_dir != excluded])

    command.load_recent = load_recent_without_source
    outcome = run_write(
        settings,
        WriteRequest(keyword=package.keyword, pick=1, fmt=package.format, tone=None, save=False),
        trigger_type="MANUAL",
        caller_factory=factory,
    )
    summary: dict[str, Any] = {"run_dir": str(outcome.run_dir), "error": outcome.error}
    print(summary)
    for post in outcome.posts:
        print(f"{post.status} 재작성 {post.rewrites} — {post.title or post.reason}")
        print(f"  미리보기: {post.post_dir / 'preview.html'}")
        for item in (*post.should_fix, *post.notes):
            print(f"  - {item[:160]}")
    for call in outcome.usage:
        rates = (call.five_hour_utilization, call.seven_day_utilization)
        print(f"  {call.step} {call.model} · {call.effort} {call.cost_usd} USD {call.elapsed_seconds}s 사용률 {rates}")


if __name__ == "__main__":
    main()
