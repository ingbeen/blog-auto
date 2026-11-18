"""글 작성 단계의 claude -p 호출 — 실패 갈래대로 다시 부른다 (DESIGN §9).

`other`(네트워크 · 파싱 · 시간 초과 · 모르는 실패)만 설정 횟수까지 다시 부르고, `limit` · `auth` · `budget` 은
다시 불러도 같은 결과라 바로 올린다.
"""

from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.config import StepConfig


class StepCaller(Protocol):
    """`agent.calls.AgentCaller` 의 모양 — 테스트는 가짜로 바꾼다."""

    def call[T: BaseModel](
        self,
        step_name: str,
        step: StepConfig,
        prompt: str,
        output_model: type[T],
        *,
        raw_dir: Path,
        post_id: int | None = None,
    ) -> tuple[T, str]: ...


class EventLog(Protocol):
    def event(self, step: str, event: str, **data: object) -> None: ...


def call_with_retry[T: BaseModel](
    caller: StepCaller,
    step_name: str,
    step: StepConfig,
    prompt: str,
    output_model: type[T],
    *,
    raw_dir: Path,
    post_id: int | None,
    max_retries: int,
    log: EventLog,
) -> tuple[T, str]:
    attempt = 0
    while True:
        try:
            return caller.call(step_name, step, prompt, output_model, raw_dir=raw_dir, post_id=post_id)
        except AgentStepError as exc:
            if exc.kind is not FailureKind.OTHER or attempt >= max_retries:
                raise
            attempt += 1
            log.event("write", "retry", step_name=step_name, attempt=attempt, post_id=post_id, error=str(exc))
