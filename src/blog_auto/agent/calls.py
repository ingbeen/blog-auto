import sqlite3
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

from blog_auto.agent.failures import FailureKind
from blog_auto.agent.invoke import AgentRequest, RateLimit, Runner, invoke, run_subprocess
from blog_auto.clock import iso
from blog_auto.config import AgentConfig, StepConfig
from blog_auto.db.runs import AgentCallRecord, record_agent_call


class StepCaller(Protocol):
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
    ) -> tuple[T, str]: ...


class AgentStepError(Exception):
    def __init__(self, step: str, kind: FailureKind, detail: str) -> None:
        super().__init__(f"[{step}] {detail}")
        self.step = step
        self.kind = kind


class AgentCaller:
    def __init__(
        self,
        *,
        agent: AgentConfig,
        connection: sqlite3.Connection,
        run_id: int | None,
        runs_dir: Path,
        environ: Mapping[str, str],
        known_secrets: Sequence[str],
        now: Callable[[], datetime],
        runner: Runner = run_subprocess,
        account: str | None = None,
    ) -> None:
        self._agent = agent
        self._connection = connection
        self._run_id = run_id
        self._runs_dir = runs_dir
        self._environ = environ
        self._secrets = tuple(known_secrets)
        self._now = now
        self._runner = runner
        self._account = account
        self.last_rate_limit: RateLimit | None = None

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
        if not raw_dir.is_relative_to(self._runs_dir):
            raise ValueError(f"원문 폴더가 runs 폴더({self._runs_dir}) 밖입니다: {raw_dir}")
        session_id = uuid.uuid4()
        raw_path = raw_dir / f"{step_name.lower()}-{session_id}.json"
        started = time.monotonic()
        result = invoke(
            AgentRequest(prompt=prompt, step=step, session_id=session_id, raw_path=raw_path, images=tuple(images)),
            output_model,
            agent=self._agent,
            environ=self._environ,
            known_secrets=self._secrets,
            runner=self._runner,
        )
        tokens = _token_counts(result.model_usage, result.usage)
        rate_limit = result.rate_limit
        self.last_rate_limit = rate_limit
        record_agent_call(
            self._connection,
            self._run_id,
            AgentCallRecord(
                step=step_name,
                post_id=post_id,
                session_id=str(session_id),
                model=step.model,
                effort=step.effort,
                cost_usd=result.total_cost_usd,
                input_tokens=tokens[0],
                output_tokens=tokens[1],
                cache_creation_tokens=tokens[2],
                cache_read_tokens=tokens[3],
                elapsed_seconds=round(time.monotonic() - started, 2),
                five_hour_utilization=None if rate_limit is None else rate_limit.five_hour_utilization,
                seven_day_utilization=None if rate_limit is None else rate_limit.seven_day_utilization,
                failure_kind=None if result.failure is None else result.failure.value,
                raw_path=raw_path.relative_to(self._runs_dir).as_posix(),
                created_at=iso(self._now()),
                account=self._account,
            ),
        )
        if result.output is None:
            raise AgentStepError(step_name, result.failure or FailureKind.OTHER, result.detail)
        return result.output, str(session_id)


def _token_counts(
    model_usage: Mapping[str, Any], usage: Mapping[str, Any]
) -> tuple[int | None, int | None, int | None, int | None]:
    models = [entry for entry in model_usage.values() if isinstance(entry, Mapping)]
    if models:
        keys = ("inputTokens", "outputTokens", "cacheCreationInputTokens", "cacheReadInputTokens")
        sums = [sum(_int(entry.get(key)) or 0 for entry in models) for key in keys]
        return sums[0], sums[1], sums[2], sums[3]
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    values = [_int(usage.get(key)) for key in keys]
    return values[0], values[1], values[2], values[3]


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None
