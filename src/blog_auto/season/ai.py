import sqlite3
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from typing import Protocol

from blog_auto.agent.invoke import Runner, run_subprocess
from blog_auto.agent.pool import step_caller
from blog_auto.agent.prompts import render_prompt, topic_policy
from blog_auto.config import AgentConfig
from blog_auto.runlog import RunLog
from blog_auto.season.annual import (
    MONEY_PROMPT,
    STEP_SEASON_ANNUAL,
    STEP_SEASON_MONEY,
    AnnualPick,
    LastYearEvent,
    MoneyPick,
    annual_variables,
)
from blog_auto.season.annual import PROMPT as ANNUAL_PROMPT
from blog_auto.season.events import SeasonEvent
from blog_auto.season.schedules import PROMPT as SCHEDULE_PROMPT
from blog_auto.season.schedules import STEP_SEASON_SCHEDULE, NewsInput, SchedulePick, schedule_variables
from blog_auto.season.terms import PROMPT as TERMS_PROMPT
from blog_auto.season.terms import STEP_SEASON_TERMS, TermInput, TermsPick, terms_variables


class SeasonAgent(Protocol):
    def pick_schedules(self, inputs: Sequence[NewsInput], *, today: date, last_day: date) -> SchedulePick: ...

    def find_annual(
        self,
        *,
        today: date,
        month_from: date,
        month_to: date,
        known: Sequence[SeasonEvent],
        last_year: Sequence[LastYearEvent],
        official_domains: Sequence[str],
    ) -> AnnualPick: ...

    def find_money(
        self,
        *,
        today: date,
        month_from: date,
        month_to: date,
        known: Sequence[SeasonEvent],
        last_year: Sequence[LastYearEvent],
        official_domains: Sequence[str],
    ) -> MoneyPick: ...


SeasonAgentFactory = Callable[[sqlite3.Connection, int | None, RunLog], SeasonAgent]


class TermAgent(Protocol):
    def suggest_terms(self, inputs: Sequence[TermInput], *, today: date) -> TermsPick: ...


TermAgentFactory = Callable[[sqlite3.Connection, int | None, RunLog], TermAgent]


class ClaudeSeasonAgent:
    def __init__(
        self,
        *,
        agent: AgentConfig,
        connection: sqlite3.Connection,
        run_id: int | None,
        run_log: RunLog,
        environ: Mapping[str, str],
        known_secrets: Sequence[str],
        now: Callable[[], datetime],
        runner: Runner = run_subprocess,
    ) -> None:
        self._agent = agent
        self._raw_dir = run_log.run_dir / "raw" / "agent"
        self._caller = step_caller(
            agent,
            connection=connection,
            run_id=run_id,
            run_log=run_log,
            environ=environ,
            known_secrets=known_secrets,
            now=now,
            runner=runner,
        )

    def pick_schedules(self, inputs: Sequence[NewsInput], *, today: date, last_day: date) -> SchedulePick:
        prompt = render_prompt(
            SCHEDULE_PROMPT,
            **schedule_variables(inputs, today=today, last_day=last_day, topic_policy=topic_policy()),
        )
        output, _ = self._caller.call(
            STEP_SEASON_SCHEDULE, self._agent.steps.season_schedule, prompt, SchedulePick, raw_dir=self._raw_dir
        )
        return output

    def find_annual(
        self,
        *,
        today: date,
        month_from: date,
        month_to: date,
        known: Sequence[SeasonEvent],
        last_year: Sequence[LastYearEvent],
        official_domains: Sequence[str],
    ) -> AnnualPick:
        prompt = render_prompt(
            ANNUAL_PROMPT,
            **annual_variables(
                today=today,
                month_from=month_from,
                month_to=month_to,
                known=known,
                last_year=last_year,
                official_domains=official_domains,
                topic_policy=topic_policy(),
            ),
        )
        output, _ = self._caller.call(
            STEP_SEASON_ANNUAL, self._agent.steps.season_annual, prompt, AnnualPick, raw_dir=self._raw_dir
        )
        return output

    def find_money(
        self,
        *,
        today: date,
        month_from: date,
        month_to: date,
        known: Sequence[SeasonEvent],
        last_year: Sequence[LastYearEvent],
        official_domains: Sequence[str],
    ) -> MoneyPick:
        prompt = render_prompt(
            MONEY_PROMPT,
            **annual_variables(
                today=today,
                month_from=month_from,
                month_to=month_to,
                known=known,
                last_year=last_year,
                official_domains=official_domains,
                topic_policy=topic_policy(),
            ),
        )
        output, _ = self._caller.call(
            STEP_SEASON_MONEY, self._agent.steps.season_money, prompt, MoneyPick, raw_dir=self._raw_dir
        )
        return output

    def suggest_terms(self, inputs: Sequence[TermInput], *, today: date) -> TermsPick:
        prompt = render_prompt(TERMS_PROMPT, **terms_variables(inputs, today=today))
        output, _ = self._caller.call(
            STEP_SEASON_TERMS, self._agent.steps.season_terms, prompt, TermsPick, raw_dir=self._raw_dir
        )
        return output
