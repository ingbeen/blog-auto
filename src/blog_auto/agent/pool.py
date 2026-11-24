"""계정 고르기 — 설정 `[agent] accounts` 의 우선순위대로, 5시간 · 7일 한도 사용률이 여유 기준 안인 계정으로
부른다 (D140).

실행의 첫 호출과 글마다 첫 호출 전에 위에서부터 다시 고른다. 사용률은 이 실행에서 그 계정으로 받은 값을 쓰고,
없거나 창이 다시 찼으면 짧은 호출로 잰다(`blog usage` 와 같은 질문). 호출이 한도로 거부되면 그 계정은 이 실행에서
빼고 기준 안의 다음 계정으로 같은 호출을 다시 한다 — 앞 단계의 리서치 · 원고를 버리지 않는다. 계정마다 토큰 파일을
직접 읽어 키 파일 링크(지금 계정)는 바꾸지 않는다.
"""

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from blog_auto.agent.accounts import account_tokens, active_account
from blog_auto.agent.calls import AgentCaller, AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.invoke import RateLimit, Runner, run_subprocess
from blog_auto.agent.isolation import PROBE_PROMPT, ProbeAck
from blog_auto.config import AgentConfig, StepConfig
from blog_auto.runlog import RunLog

STEP_USAGE_CHECK = "USAGE_CHECK"
RATE_REJECTED = "rejected"


class RatedCaller(Protocol):
    """`AgentCaller` 의 모양 — 부르고, 마지막 호출이 받은 사용률을 남긴다."""

    last_rate_limit: RateLimit | None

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


@dataclass
class _Account:
    caller: RatedCaller
    rate: RateLimit | None = None
    refused: bool = False  # 이 실행에서 호출이 한도로 거부됨 — 다시 고르지 않는다


class PooledCaller:
    def __init__(
        self,
        callers: Mapping[str, RatedCaller],
        *,
        five_hour_max: float,
        seven_day_max: float,
        usage_step: StepConfig,
        usage_raw_dir: Path,
        now: Callable[[], datetime],
        log: EventLog,
    ) -> None:
        """callers — 우선순위 순서의 계정 이름 → 그 계정 토큰으로 부르는 쪽."""
        if not callers:
            raise ValueError("계정이 하나도 없습니다 — [agent] accounts 를 비우면 PooledCaller 를 쓰지 않습니다")
        self._accounts = {name: _Account(caller) for name, caller in callers.items()}
        self._five_hour_max = five_hour_max
        self._seven_day_max = seven_day_max
        self._usage_step = usage_step
        self._usage_raw_dir = usage_raw_dir
        self._now = now
        self._log = log
        self._started = False
        self._post_id: int | None = None
        self._current = ""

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
        """고른 계정으로 부른다. 고를 계정이 없거나 모든 계정이 거부하면 `AgentStepError`(limit)."""
        if not self._started or post_id != self._post_id:
            self._choose(step_name, post_id, "실행 시작" if not self._started else "글 시작")
            self._started, self._post_id = True, post_id
        # 거부마다 한 계정이 빠지므로 계정 수만큼이면 끝난다 — 예약 실행이 잠금을 쥔 채 돌지 않게 묶는다
        for _ in range(len(self._accounts)):
            name = self._current
            account = self._accounts[name]
            try:
                result = account.caller.call(step_name, step, prompt, output_model, raw_dir=raw_dir, post_id=post_id)
            except AgentStepError as exc:
                self._remember(name)
                if exc.kind is not FailureKind.LIMIT:
                    raise
                account.refused = True
                self._choose(step_name, post_id, f"{name} 가 {step_name} 을 한도로 거부")
                continue
            self._remember(name)
            return result
        raise RuntimeError(f"내부 불변조건 위반: 계정 {len(self._accounts)}개를 모두 거친 뒤에도 고르기가 끝나지 않음")

    def _choose(self, step_name: str, post_id: int | None, reason: str) -> None:
        skipped: list[str] = []
        for name, account in self._accounts.items():
            if account.refused:
                skipped.append(f"{name} 이 실행에서 한도로 거부됨")
                continue
            rate = account.rate if self._fresh(account.rate) else self._measure(name, post_id)
            shortfall = self._shortfall(rate)
            if shortfall is not None:
                skipped.append(f"{name} {shortfall}")
                continue
            self._current = name
            self._log.event(
                "account",
                "chosen",
                account=name,
                reason=reason,
                step_name=step_name,
                post_id=post_id,
                five_hour=None if rate is None else rate.five_hour_utilization,
                seven_day=None if rate is None else rate.seven_day_utilization,
                skipped=skipped,
            )
            return
        self._log.event("account", "none", reason=reason, step_name=step_name, post_id=post_id, skipped=skipped)
        detail = f"여유 있는 계정이 없습니다({reason}) — {' · '.join(skipped)}"
        raise AgentStepError(step_name, FailureKind.LIMIT, detail)

    def _measure(self, name: str, post_id: int | None) -> RateLimit | None:
        """짧은 호출 하나로 그 계정의 지금 사용률 — 거부돼도 사용률은 온다 (D129). 한도 밖의 실패는 그대로 올린다."""
        try:
            self._accounts[name].caller.call(
                STEP_USAGE_CHECK, self._usage_step, PROBE_PROMPT, ProbeAck, raw_dir=self._usage_raw_dir, post_id=post_id
            )
        except AgentStepError as exc:
            if exc.kind is not FailureKind.LIMIT:
                raise
        self._remember(name)
        return self._accounts[name].rate

    def _remember(self, name: str) -> None:
        rate = self._accounts[name].caller.last_rate_limit
        if rate is not None:
            self._accounts[name].rate = rate

    def _fresh(self, rate: RateLimit | None) -> bool:
        if rate is None:
            return False
        now = self._now()
        return all(reset is None or reset > now for reset in (rate.five_hour_resets_at, rate.seven_day_resets_at))

    def _shortfall(self, rate: RateLimit | None) -> str | None:
        if rate is None or rate.five_hour_utilization is None or rate.seven_day_utilization is None:
            return "사용률을 받지 못함"
        if rate.status == RATE_REJECTED:
            return "한도 거부"
        if rate.five_hour_utilization > self._five_hour_max:
            return f"5시간 {rate.five_hour_utilization:.0%} (기준 {self._five_hour_max:.0%})"
        if rate.seven_day_utilization > self._seven_day_max:
            return f"7일 {rate.seven_day_utilization:.0%} (기준 {self._seven_day_max:.0%})"
        return None


def step_caller(
    agent: AgentConfig,
    *,
    connection: sqlite3.Connection,
    run_id: int | None,
    run_log: RunLog,
    environ: Mapping[str, str],
    known_secrets: Sequence[str],
    now: Callable[[], datetime],
    runner: Runner = run_subprocess,
) -> AgentCaller | PooledCaller:
    """설정에 계정 우선순위가 있으면 계정을 고르는 쪽, 없으면 키 파일 계정 하나. 토큰 파일이 하나라도 쓸 수 없으면
    `AccountError`."""

    def caller(account_agent: AgentConfig, name: str | None) -> AgentCaller:
        return AgentCaller(
            agent=account_agent,
            connection=connection,
            run_id=run_id,
            runs_dir=run_log.runs_dir,
            environ=environ,
            known_secrets=known_secrets,
            now=now,
            runner=runner,
            account=name,
        )

    if not agent.accounts:
        return caller(agent, active_account(agent.token_file))
    callers = {
        name: caller(agent.model_copy(update={"token_file": path}), name)
        for name, path in account_tokens(agent.token_file, agent.accounts)
    }
    return PooledCaller(
        callers,
        five_hour_max=agent.start_five_hour_max,
        seven_day_max=agent.start_seven_day_max,
        usage_step=agent.steps.select,
        usage_raw_dir=run_log.run_dir / "raw" / "agent",
        now=now,
        log=run_log,
    )
