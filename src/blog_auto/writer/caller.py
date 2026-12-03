from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from blog_auto.agent.calls import AgentStepError, StepCaller
from blog_auto.agent.failures import FailureKind
from blog_auto.config import StepConfig
from blog_auto.runlog import EventLog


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
    images: Sequence[Path] = (),
) -> tuple[T, str]:
    attempt = 0
    while True:
        try:
            return caller.call(step_name, step, prompt, output_model, raw_dir=raw_dir, post_id=post_id, images=images)
        except AgentStepError as exc:
            if exc.kind is not FailureKind.OTHER or attempt >= max_retries:
                raise
            attempt += 1
            log.event("write", "retry", step_name=step_name, attempt=attempt, post_id=post_id, error=str(exc))
