"""단계 호출 기록 — `invoke` 한 번마다 `agent_calls` 한 행과 원문 파일을 남긴다 (DESIGN §4.2 · §4.5).

수집(06)과 글 작성(07)의 단계가 같은 기록 · 같은 토큰 계산을 쓰게 한 곳에 둔다.
"""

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
        """account — agent.token_file 이 누구의 토큰인지, agent_calls 에 남길 계정 이름 (None = 모름)."""
        self._agent = agent
        self._connection = connection
        self._run_id = run_id
        self._runs_dir = runs_dir
        self._environ = environ
        self._secrets = tuple(known_secrets)
        self._now = now
        self._runner = runner
        self._account = account
        # 마지막 호출이 받은 사용률 — 실패한 호출도 (거부돼도 온다, D129)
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
    ) -> tuple[T, str]:
        """응답 모델과 세션 ID. 실패하면 기록을 남긴 뒤 `AgentStepError` 를 올린다."""
        if not raw_dir.is_relative_to(self._runs_dir):
            # 부른 뒤에 상대 경로를 못 만들면 쓴 양을 기록하지 못함 → 부르기 전에 거부
            raise ValueError(f"원문 폴더가 runs 폴더({self._runs_dir}) 밖입니다: {raw_dir}")
        session_id = uuid.uuid4()
        raw_path = raw_dir / f"{step_name.lower()}-{session_id}.json"
        started = time.monotonic()
        result = invoke(
            AgentRequest(prompt=prompt, step=step, session_id=session_id, raw_path=raw_path),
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
    """(입력, 출력, 캐시 생성, 캐시 읽기) 토큰. 기준은 모델별 modelUsage 의 합 — 최상위 usage 는
    여러 턴의 합계가 아니고 예산 초과 응답에서 0 이라 modelUsage 가 없을 때만 쓴다 (DESIGN §4.2)."""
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
