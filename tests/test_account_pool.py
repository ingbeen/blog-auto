"""계정 고르기 — 설정의 우선순위대로, 5시간 · 7일 한도 사용률이 여유 기준 안인 계정으로 부른다 (D140).

기대값은 D140 에서 온다: 실행의 첫 호출과 글마다 첫 호출 전에 우선순위 위에서부터 고른다 — 5시간 · 7일이 기준
「이하」이고 거부 상태가 아닌 첫 계정. 사용률은 이 실행에서 받은 값을 쓰고, 없거나 창이 다시 찼으면 짧은 호출로 잰다.
같은 글 안에서는 다시 고르지 않는다. 호출이 한도로 거부되면 그 계정은 이 실행에서 빼고 기준 안의 다음 계정으로 같은
호출을 다시 한다. 고를 계정이 없으면 limit 실패이고, 메시지에 계정마다 걸린 까닭이 있다.

가짜 계정은 실제처럼 호출을 «시작할 때» 5시간이 100% 이상이면 거부하고, 받은 사용률은 그 호출 «전» 값이다 (P11 · D129).
"""

import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pydantic import BaseModel

from blog_auto.agent.calls import AgentCaller, AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.invoke import RateLimit, RunOutput
from blog_auto.agent.isolation import PROBE_PROMPT, ProbeAck
from blog_auto.agent.pool import STEP_USAGE_CHECK, PooledCaller, step_caller
from blog_auto.clock import KST
from blog_auto.config import AgentConfig, StepConfig, load_settings
from blog_auto.db.connection import connect
from blog_auto.runlog import RunLog

NOW = datetime(2026, 11, 25, 0, 30, tzinfo=KST)
STEP = StepConfig(model="claude-opus-5-5", effort="high", tools=(), budget_usd=1.0, max_turns=1)
Calls = list[tuple[str, str, int | None]]
WriteConfig = Callable[[dict[str, str]], Path]


@dataclass
class FakeAccount:
    """계정 하나 — 짧은 확인 호출은 사용률을 올리지 않고, 그 밖의 호출은 하나에 `per_call` 만큼 올린다."""

    name: str
    five: float
    seven: float
    calls: Calls
    per_call: float = 0.1
    resets_at: datetime | None = None
    sends_rate: bool = True
    last_rate_limit: RateLimit | None = None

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
        self.calls.append((self.name, step_name, post_id))
        refused = self.five >= 1.0
        status = "rejected" if refused else "allowed"
        rate = RateLimit(self.five, self.seven, five_hour_resets_at=self.resets_at, status=status)
        self.last_rate_limit = rate if self.sends_rate else None
        if refused:
            raise AgentStepError(step_name, FailureKind.LIMIT, "You've hit your session limit")
        if step_name != STEP_USAGE_CHECK:
            self.five += self.per_call
        return output_model.model_validate({"ok": True}), f"{self.name}-{len(self.calls)}"


@dataclass
class Events:
    logged: list[tuple[str, str, dict[str, object]]] = field(default_factory=list)

    def event(self, step: str, event: str, **data: object) -> None:
        self.logged.append((step, event, data))


def _pool(*accounts: FakeAccount, now: Callable[[], datetime] = lambda: NOW) -> PooledCaller:
    return PooledCaller(
        {account.name: account for account in accounts},
        five_hour_max=0.5,
        seven_day_max=0.8,
        usage_step=STEP,
        usage_raw_dir=Path("/runs/raw/agent"),
        now=now,
        log=Events(),
    )


def _call(pool: PooledCaller, step_name: str, post_id: int | None) -> None:
    pool.call(step_name, STEP, "프롬프트", ProbeAck, raw_dir=Path("/runs/raw"), post_id=post_id)


def test_first_account_with_room_is_used_after_one_usage_check() -> None:
    """우선순위 첫 계정에 여유가 있으면 그 계정이다 — 사용률이 아직 없어 짧은 호출로 한 번 잰다.

    Given: a(5시간 10% · 7일 30%) · b(0% · 0%)
    When: 실행의 첫 호출(선정)
    Then: a 를 잰 뒤 a 로 선정, b 는 부르지 않음
    """
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.1, 0.3, calls), FakeAccount("b", 0.0, 0.0, calls))

    _call(pool, "SELECT", None)

    assert calls == [("a", STEP_USAGE_CHECK, None), ("a", "SELECT", None)]


@pytest.mark.parametrize(
    ("five", "seven"),
    [(0.51, 0.3), (0.1, 0.81)],
    ids=["five-hour-over", "seven-day-over"],
)
def test_account_over_a_bar_is_skipped(five: float, seven: float) -> None:
    """5시간이나 7일이 기준을 넘는 계정은 건너뛰고 다음 계정이다.

    Given: a 가 5시간 51%(기준 50%) 또는 7일 81%(기준 80%), b 는 여유
    When: 실행의 첫 호출
    Then: a 를 잰 뒤 b 를 재고 b 로 선정
    """
    calls: Calls = []
    pool = _pool(FakeAccount("a", five, seven, calls), FakeAccount("b", 0.0, 0.0, calls))

    _call(pool, "SELECT", None)

    assert calls == [("a", STEP_USAGE_CHECK, None), ("b", STEP_USAGE_CHECK, None), ("b", "SELECT", None)]


def test_account_exactly_at_the_bars_is_used() -> None:
    """경계: 기준과 같은 값은 여유가 있다 — 「이하」.

    Given: a 가 5시간 정확히 50% · 7일 정확히 80%
    When: 실행의 첫 호출
    Then: a 로 선정
    """
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.5, 0.8, calls), FakeAccount("b", 0.0, 0.0, calls))

    _call(pool, "SELECT", None)

    assert calls[-1] == ("a", "SELECT", None)


def test_no_account_with_room_is_a_limit_failure_naming_each_account() -> None:
    """고를 계정이 없으면 호출하지 않고 limit 실패 — 메시지에 계정마다 걸린 값과 기준이 있다.

    Given: a 5시간 60% · b 7일 90%
    When: 실행의 첫 호출
    Then: AgentStepError(limit), 메시지에 「a 5시간 60% (기준 50%)」 · 「b 7일 90% (기준 80%)」, 짧은 확인 호출만
    """
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.6, 0.1, calls), FakeAccount("b", 0.0, 0.9, calls))

    with pytest.raises(AgentStepError) as raised:
        _call(pool, "SELECT", None)

    assert raised.value.kind is FailureKind.LIMIT
    assert "a 5시간 60% (기준 50%)" in str(raised.value)
    assert "b 7일 90% (기준 80%)" in str(raised.value)
    assert [step for _, step, _ in calls] == [STEP_USAGE_CHECK, STEP_USAGE_CHECK]


def test_same_post_keeps_its_account_and_a_new_post_chooses_again_from_the_top() -> None:
    """같은 글 안에서는 다시 고르지 않고, 새 글은 위에서부터 다시 고른다 — 이미 받은 사용률로, 다시 재지 않고.

    Given: a 가 호출 하나에 30%p 씩 오름(처음 0%), b 는 여유
    When: 선정 → 1편 리서치 · 작성 → 2편 리서치
    Then: a 는 처음 한 번만 잼, 1편은 기준을 넘어가도(작성 때 60%) a 그대로, 2편은 a 의 마지막 값(60%)이 넘어 b
    """
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.0, 0.1, calls, per_call=0.3), FakeAccount("b", 0.0, 0.1, calls))

    _call(pool, "SELECT", None)
    _call(pool, "RESEARCH", 1)
    _call(pool, "WRITE", 1)
    _call(pool, "RESEARCH", 2)

    assert calls == [
        ("a", STEP_USAGE_CHECK, None),
        ("a", "SELECT", None),
        ("a", "RESEARCH", 1),
        ("a", "WRITE", 1),
        ("b", STEP_USAGE_CHECK, 2),
        ("b", "RESEARCH", 2),
    ]


def test_refused_call_is_made_again_on_the_next_account() -> None:
    """호출이 한도로 거부되면 기준 안의 다음 계정으로 같은 호출을 다시 한다 — 앞의 리서치를 버리지 않는다.

    Given: a 가 45% 에서 리서치로 105% 가 됨, b 는 여유
    When: 1편 리서치 → 작성
    Then: 작성은 a 에서 거부된 뒤 b 를 재고 b 에서 다시, 오류 없음
    """
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.45, 0.1, calls, per_call=0.6), FakeAccount("b", 0.0, 0.1, calls))

    _call(pool, "RESEARCH", 1)
    _call(pool, "WRITE", 1)

    assert calls[1:] == [("a", "RESEARCH", 1), ("a", "WRITE", 1), ("b", STEP_USAGE_CHECK, 1), ("b", "WRITE", 1)]


def test_every_account_refusing_is_a_limit_failure() -> None:
    """모든 계정이 거부하면 limit 실패 — 거부된 계정은 이 실행에서 다시 쓰지 않는다.

    Given: a · b 모두 40% 에서 호출 하나로 110% 가 됨
    When: 1편 리서치 → 작성(a 거부 → b) → 검증(b 거부)
    Then: 검증에서 AgentStepError(limit), 거부된 a 를 다시 재거나 부르지 않음
    """
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.4, 0.1, calls, per_call=0.7), FakeAccount("b", 0.4, 0.1, calls, per_call=0.7))
    _call(pool, "RESEARCH", 1)
    _call(pool, "WRITE", 1)

    with pytest.raises(AgentStepError) as raised:
        _call(pool, "FACTCHECK", 1)

    assert raised.value.kind is FailureKind.LIMIT
    assert calls[-1] == ("b", "FACTCHECK", 1)
    assert calls.count(("a", "FACTCHECK", 1)) == 0


def test_account_refused_while_its_rates_look_fine_is_not_chosen_again() -> None:
    """한도 거부는 사용률과 따로 기억한다 — 5시간 · 7일이 여유로 보여도 이 실행에서 거부한 계정은 다시 고르지 않는다.

    Given: a 는 사용률 10% 로 보이지만 작성 호출을 한도로 거부(모델별 한도처럼), b 는 여유
    When: 1편 리서치 → 작성 → 2편 리서치
    Then: 작성은 b 에서 다시, 2편은 처음부터 b — 거부 뒤 a 를 다시 재거나 부르지 않음
    """
    calls: Calls = []

    @dataclass
    class RefusesWrite(FakeAccount):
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
            if step_name != "WRITE":
                return super().call(step_name, step, prompt, output_model, raw_dir=raw_dir, post_id=post_id)
            self.calls.append((self.name, step_name, post_id))
            self.last_rate_limit = RateLimit(self.five, self.seven, status="allowed")
            raise AgentStepError(step_name, FailureKind.LIMIT, "weekly limit")

    pool = _pool(RefusesWrite("a", 0.1, 0.1, calls, per_call=0.0), FakeAccount("b", 0.0, 0.1, calls))

    _call(pool, "RESEARCH", 1)
    _call(pool, "WRITE", 1)
    _call(pool, "RESEARCH", 2)

    assert calls == [
        ("a", STEP_USAGE_CHECK, 1),
        ("a", "RESEARCH", 1),
        ("a", "WRITE", 1),
        ("b", STEP_USAGE_CHECK, 1),
        ("b", "WRITE", 1),
        ("b", "RESEARCH", 2),
    ]


def test_rate_from_a_window_that_has_reset_is_measured_again() -> None:
    """5시간 창이 다시 찬 뒤에는 받아 둔 사용률을 믿지 않고 다시 잰다.

    Given: a 의 5시간 창이 01:00 에 다시 참, 1편은 00:30
    When: 1편 리서치, 시계가 01:10 으로 간 뒤 2편 리서치
    Then: a 를 두 번 잼
    """
    calls: Calls = []
    clock = {"now": NOW}
    account = FakeAccount("a", 0.0, 0.1, calls, resets_at=NOW + timedelta(minutes=30))
    pool = _pool(account, FakeAccount("b", 0.0, 0.1, calls), now=lambda: clock["now"])

    _call(pool, "RESEARCH", 1)
    clock["now"] = NOW + timedelta(minutes=40)
    _call(pool, "RESEARCH", 2)

    assert calls.count(("a", STEP_USAGE_CHECK, 1)) == 1
    assert calls.count(("a", STEP_USAGE_CHECK, 2)) == 1


def test_account_without_usage_is_skipped() -> None:
    """경계: 사용률을 받지 못한 계정은 여유를 모르므로 건너뛴다.

    Given: a 는 사용률 이벤트를 보내지 않음, b 는 여유
    When: 실행의 첫 호출
    Then: b 로 선정
    """
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.0, 0.0, calls, sends_rate=False), FakeAccount("b", 0.0, 0.0, calls))

    _call(pool, "SELECT", None)

    assert calls[-1] == ("b", "SELECT", None)


def test_other_failures_are_not_moved_to_another_account() -> None:
    """한도가 아닌 실패(인증 · 기타)는 계정을 바꾸지 않고 그대로 올린다 — 인증 실패는 전체 중단(DESIGN §9).

    Given: a 의 호출이 인증 실패
    When: 실행의 첫 호출
    Then: AgentStepError(auth), b 는 부르지 않음
    """
    calls: Calls = []

    @dataclass
    class AuthFailing(FakeAccount):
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
            if step_name == STEP_USAGE_CHECK:
                return super().call(step_name, step, prompt, output_model, raw_dir=raw_dir, post_id=post_id)
            self.calls.append((self.name, step_name, post_id))
            raise AgentStepError(step_name, FailureKind.AUTH, "invalid auth token")

    pool = _pool(AuthFailing("a", 0.0, 0.0, calls), FakeAccount("b", 0.0, 0.0, calls))

    with pytest.raises(AgentStepError) as raised:
        _call(pool, "SELECT", None)

    assert raised.value.kind is FailureKind.AUTH
    assert all(name == "a" for name, _, _ in calls)


# ---------------------------------------------------------------- 실제 AgentCaller · 토큰 파일로 (step_caller)


def _agent(write_config: WriteConfig, tmp_path: Path, accounts: str) -> AgentConfig:
    """계정 a · b 의 토큰과 a 를 가리키는 키 파일 링크 — 가짜 claude 는 sh."""
    folder = tmp_path / "keys" / "claude"
    folder.mkdir(parents=True)
    for name in ("a", "b"):
        (folder / name).write_text(f"tok-{name}\n", encoding="utf-8")
        (folder / name).chmod(0o600)
    token_file = tmp_path / "keys" / "claude-oauth-token"
    os.symlink(Path("claude") / "a", token_file)
    settings = load_settings(
        write_config(
            {
                'token_file = "~/.blog-auto/keys/claude-oauth-token"': f'token_file = "{token_file}"',
                'claude_bin = "claude"': 'claude_bin = "sh"',
                "accounts = []": f"accounts = {accounts}",
            }
        ),
        tmp_path / ".env",
    )
    return settings.agent


def _runner(five_by_token: Mapping[str, float], seen: list[tuple[str, bool]]) -> Callable[..., RunOutput]:
    """토큰마다 정한 5시간 사용률을 보내는 가짜 claude — 받은 토큰과 짧은 확인 호출인지를 기록한다."""

    def run(args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int) -> RunOutput:
        token = env["CLAUDE_CODE_OAUTH_TOKEN"]
        seen.append((token, stdin == PROBE_PROMPT))
        windows = {"five_hour": {"utilization": five_by_token[token]}, "seven_day": {"utilization": 0.1}}
        messages = [
            {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": windows}},
            {"type": "result", "is_error": False, "structured_output": {"ok": True}, "total_cost_usd": 0.01},
        ]
        return RunOutput(returncode=0, stdout="\n".join(json.dumps(m) for m in messages) + "\n", stderr="")

    return run


def test_pooled_calls_use_each_accounts_own_token_and_record_the_account(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    """계정마다 그 계정의 토큰 파일로 부르고 agent_calls 에 계정 이름을 남긴다 — 키 파일 링크(지금 계정)는 그대로.

    Given: 우선순위 a · b, a 의 5시간 60%(기준 50% 넘음) · b 10%, 키 파일은 a 를 가리키는 링크
    When: 실행의 첫 호출(선정)
    Then: a 토큰으로 확인 → b 토큰으로 확인 → b 토큰으로 선정, 행의 계정 a · b · b, 키 파일 링크는 여전히 a
    """
    agent = _agent(write_config, tmp_path, '["a", "b"]')
    seen: list[tuple[str, bool]] = []
    connection = connect(tmp_path / "blog.db")
    run_log = RunLog(tmp_path / "runs", "20261125-0030-test", known_secrets=(), now=lambda: NOW)
    caller = step_caller(
        agent,
        connection=connection,
        run_id=None,
        run_log=run_log,
        environ={"PATH": "/bin:/usr/bin"},
        known_secrets=(),
        now=lambda: NOW,
        runner=_runner({"tok-a": 0.6, "tok-b": 0.1}, seen),
    )

    caller.call("SELECT", agent.steps.select, "프롬프트", ProbeAck, raw_dir=run_log.run_dir / "raw" / "agent")

    rows = [tuple(row) for row in connection.execute("SELECT STEP, ACCOUNT FROM agent_calls ORDER BY ID")]
    connection.close()
    assert seen == [("tok-a", True), ("tok-b", True), ("tok-b", False)]
    assert rows == [(STEP_USAGE_CHECK, "a"), (STEP_USAGE_CHECK, "b"), ("SELECT", "b")]
    assert os.readlink(agent.token_file) == str(Path("claude") / "a")


def test_without_account_order_the_key_file_account_is_called_and_recorded(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    """경계: 우선순위가 비면 지금처럼 키 파일 계정 하나 — 재지 않고 부르며, 행에는 링크가 가리키는 계정 이름.

    Given: accounts = [], 키 파일은 a 를 가리키는 링크
    When: 선정 하나
    Then: 고르는 쪽이 아니라 AgentCaller, a 토큰으로 한 번만, 행의 계정 a
    """
    agent = _agent(write_config, tmp_path, "[]")
    seen: list[tuple[str, bool]] = []
    connection = connect(tmp_path / "blog.db")
    run_log = RunLog(tmp_path / "runs", "20261125-0030-test", known_secrets=(), now=lambda: NOW)
    caller = step_caller(
        agent,
        connection=connection,
        run_id=None,
        run_log=run_log,
        environ={"PATH": "/bin:/usr/bin"},
        known_secrets=(),
        now=lambda: NOW,
        runner=_runner({"tok-a": 0.9}, seen),
    )

    caller.call("SELECT", agent.steps.select, "프롬프트", ProbeAck, raw_dir=run_log.run_dir / "raw" / "agent")

    row = connection.execute("SELECT ACCOUNT FROM agent_calls").fetchone()
    connection.close()
    assert isinstance(caller, AgentCaller)
    assert seen == [("tok-a", False)]
    assert row[0] == "a"
