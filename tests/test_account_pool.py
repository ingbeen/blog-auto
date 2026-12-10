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
        images: Sequence[Path] = (),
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
    calls: Calls = []
    pool = _pool(FakeAccount("a", five, seven, calls), FakeAccount("b", 0.0, 0.0, calls))

    _call(pool, "SELECT", None)

    assert calls == [("a", STEP_USAGE_CHECK, None), ("b", STEP_USAGE_CHECK, None), ("b", "SELECT", None)]


def test_account_exactly_at_the_bars_is_used() -> None:
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.5, 0.8, calls), FakeAccount("b", 0.0, 0.0, calls))

    _call(pool, "SELECT", None)

    assert calls[-1] == ("a", "SELECT", None)


def test_no_account_with_room_is_a_limit_failure_naming_each_account() -> None:
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.6, 0.1, calls), FakeAccount("b", 0.0, 0.9, calls))

    with pytest.raises(AgentStepError) as raised:
        _call(pool, "SELECT", None)

    assert raised.value.kind is FailureKind.LIMIT
    assert "a 5시간 60% (기준 50%)" in str(raised.value)
    assert "b 7일 90% (기준 80%)" in str(raised.value)
    assert [step for _, step, _ in calls] == [STEP_USAGE_CHECK, STEP_USAGE_CHECK]


def test_same_post_keeps_its_account_and_a_new_post_chooses_again_from_the_top() -> None:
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
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.45, 0.1, calls, per_call=0.6), FakeAccount("b", 0.0, 0.1, calls))

    _call(pool, "RESEARCH", 1)
    _call(pool, "WRITE", 1)

    assert calls[1:] == [("a", "RESEARCH", 1), ("a", "WRITE", 1), ("b", STEP_USAGE_CHECK, 1), ("b", "WRITE", 1)]


def test_every_account_refusing_is_a_limit_failure() -> None:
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
            images: Sequence[Path] = (),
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
    calls: Calls = []
    pool = _pool(FakeAccount("a", 0.0, 0.0, calls, sends_rate=False), FakeAccount("b", 0.0, 0.0, calls))

    _call(pool, "SELECT", None)

    assert calls[-1] == ("b", "SELECT", None)


def test_other_failures_are_not_moved_to_another_account() -> None:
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
            images: Sequence[Path] = (),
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


def _agent(write_config: WriteConfig, tmp_path: Path, accounts: str) -> AgentConfig:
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


def _refusing_runner(refused: set[tuple[str, bool]], seen: list[tuple[str, bool]]) -> Callable[..., RunOutput]:
    allowing = _runner({"tok-a": 0.1, "tok-b": 0.1}, [])

    def run(args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int) -> RunOutput:
        call = (env["CLAUDE_CODE_OAUTH_TOKEN"], stdin == PROBE_PROMPT)
        seen.append(call)
        if call not in refused:
            return allowing(args, env=env, stdin=stdin, cwd=cwd, timeout_seconds=timeout_seconds)
        windows = {"five_hour": {"utilization": 1}, "seven_day": {"utilization": 0.1}}
        info = {"status": "rejected", "overageStatus": "rejected", "unifiedWindows": windows}
        messages = [
            {"type": "rate_limit_event", "rate_limit_info": info},
            {"type": "result", "is_error": True, "result": "처음 보는 한도 문구", "total_cost_usd": 0},
        ]
        return RunOutput(returncode=1, stdout="\n".join(json.dumps(m) for m in messages) + "\n", stderr="")

    return run


@pytest.mark.parametrize(
    ("refused", "expected"),
    [
        ({("tok-a", True)}, [("tok-a", True), ("tok-b", True), ("tok-b", False)]),
        ({("tok-a", False)}, [("tok-a", True), ("tok-a", False), ("tok-b", True), ("tok-b", False)]),
    ],
    ids=["refused_at_the_usage_check", "refused_at_the_call"],
)
def test_refusal_in_unknown_words_moves_the_call_to_the_next_account(
    write_config: WriteConfig, tmp_path: Path, refused: set[tuple[str, bool]], expected: list[tuple[str, bool]]
) -> None:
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
        runner=_refusing_runner(refused, seen),
    )

    caller.call("SELECT", agent.steps.select, "프롬프트", ProbeAck, raw_dir=run_log.run_dir / "raw" / "agent")

    connection.close()
    assert seen == expected


def test_pooled_calls_use_each_accounts_own_token_and_record_the_account(
    write_config: WriteConfig, tmp_path: Path
) -> None:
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


def test_a_higher_five_hour_bar_keeps_an_account_the_post_bar_would_skip(
    write_config: WriteConfig, tmp_path: Path
) -> None:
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
        five_hour_max=0.9,
    )

    caller.call("COMMENT", agent.steps.comment, "프롬프트", ProbeAck, raw_dir=run_log.run_dir / "raw" / "agent")

    connection.close()
    assert seen == [("tok-a", True), ("tok-a", False)]


def test_without_account_order_the_key_file_account_is_called_and_recorded(
    write_config: WriteConfig, tmp_path: Path
) -> None:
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
