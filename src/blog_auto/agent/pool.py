import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from blog_auto.agent.accounts import account_tokens, active_account
from blog_auto.agent.calls import AgentCaller, AgentStepError, StepCaller
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.invoke import RateLimit, Runner, run_subprocess
from blog_auto.agent.isolation import PROBE_PROMPT, ProbeAck
from blog_auto.config import AgentConfig, StepConfig
from blog_auto.runlog import EventLog, RunLog

STEP_USAGE_CHECK = "USAGE_CHECK"
RATE_REJECTED = "rejected"


class RatedCaller(StepCaller, Protocol):
    last_rate_limit: RateLimit | None


@dataclass
class _Account:
    caller: RatedCaller
    rate: RateLimit | None = None
    refused: bool = False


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
        images: Sequence[Path] = (),
    ) -> tuple[T, str]:
        if not self._started or post_id != self._post_id:
            self._choose(step_name, post_id, "실행 시작" if not self._started else "글 시작")
            self._started, self._post_id = True, post_id
        for _ in range(len(self._accounts)):
            name = self._current
            account = self._accounts[name]
            try:
                result = account.caller.call(
                    step_name, step, prompt, output_model, raw_dir=raw_dir, post_id=post_id, images=images
                )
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
    five_hour_max: float | None = None,
) -> AgentCaller | PooledCaller:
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
        five_hour_max=agent.post_start_five_hour_max if five_hour_max is None else five_hour_max,
        seven_day_max=agent.start_seven_day_max,
        usage_step=agent.steps.select,
        usage_raw_dir=run_log.run_dir / "raw" / "agent",
        now=now,
        log=run_log,
    )
