import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any, get_args

import pytest

from blog_auto.agent import prompts
from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.invoke import RunOutput
from blog_auto.agent.prompts import render_prompt
from blog_auto.clock import KST
from blog_auto.collector.ai import (
    REJECT_REASONS,
    REVIEW_PROMPT,
    ClaudeKeywordAgent,
    KeywordReview,
    NewsKeyword,
    NewsKeywordPick,
    NewsTopicInput,
    RejectedKeyword,
    RejectReason,
    ReviewItem,
    TopicChange,
    accept_news_picks,
    apply_review,
    review_criteria_hash,
)
from blog_auto.collector.command import claude_agent_factory
from blog_auto.config import Settings, Topic, load_settings
from blog_auto.db.connection import connect
from blog_auto.runlog import RunLog

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 11, 18, 0, 10, tzinfo=KST)
INPUTS = [NewsTopicInput(topic="policy", queries=["지원금 신청"], titles=["청년 월세 지원 확대"], frequent_phrases=[])]
ITEMS = [ReviewItem(id=f"k{index}", keyword=keyword, topic="policy") for index, keyword in enumerate("ABC")]


def test_news_pick_keeps_only_keywords_in_titles() -> None:
    pick = NewsKeywordPick(
        keywords=[
            NewsKeyword(topic="policy", keyword="월세지원"),
            NewsKeyword(topic="policy", keyword="청년·월세"),
            NewsKeyword(topic="policy", keyword="근로장려금"),
        ]
    )

    accepted, problems = accept_news_picks(pick, INPUTS, per_topic=5)

    assert accepted == {"policy": ["월세지원", "청년·월세"]}
    assert problems == ["제목에 없는 키워드 버림: 근로장려금 (policy)"]


def test_news_pick_drops_duplicates_unknown_topics_and_overflow() -> None:
    pick = NewsKeywordPick(
        keywords=[
            NewsKeyword(topic="policy", keyword="월세 지원"),
            NewsKeyword(topic="policy", keyword="월세지원"),
            NewsKeyword(topic="economy", keyword="월세"),
            NewsKeyword(topic="policy", keyword="청년"),
        ]
    )

    accepted, problems = accept_news_picks(pick, INPUTS, per_topic=1)

    assert accepted == {"policy": ["월세 지원"]}
    assert len(problems) == 3


def test_review_maps_ids_to_keywords_with_topic_change() -> None:
    review = KeywordReview(
        keep=["k0", "k2"],
        reject=[RejectedKeyword(id="k1", reason="person", note="인물")],
        topic_changes=[TopicChange(id="k0", topic="finance"), TopicChange(id="k1", topic="economy")],
    )

    verdicts, problems = apply_review(ITEMS, review)

    assert {key: (v.keep, v.topic, v.reason) for key, v in verdicts.items()} == {
        "A": (True, "finance", None),
        "B": (False, "policy", "person"),
        "C": (True, "policy", None),
    }
    assert problems == []


def test_review_resolves_bad_id_sets_conservatively() -> None:
    review = KeywordReview(
        keep=["k0", "k1", "k9"], reject=[RejectedKeyword(id="k1", reason="off_topic", note="무관")], topic_changes=[]
    )

    verdicts, problems = apply_review(ITEMS, review)

    assert {key: v.keep for key, v in verdicts.items()} == {"A": True, "B": False}
    assert len(problems) == 3


def test_reject_reason_table_matches_schema() -> None:
    assert set(REJECT_REASONS) == set(get_args(RejectReason))


SYSTEM_PROMPT = prompts.PROMPTS_DIR / "system.md"
COLLECT_TOPICS: tuple[Topic, ...] = ("policy", "finance")


def test_review_criteria_hash_changes_when_the_topic_policy_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = review_criteria_hash(SYSTEM_PROMPT, COLLECT_TOPICS)
    policy = tmp_path / "topic_policy.md"
    policy.write_text(prompts.TOPIC_POLICY_FILE.read_text(encoding="utf-8") + "\n- 새 경계\n", encoding="utf-8")
    monkeypatch.setattr(prompts, "TOPIC_POLICY_FILE", policy)

    after = review_criteria_hash(SYSTEM_PROMPT, COLLECT_TOPICS)

    assert after != before


def test_review_criteria_hash_changes_when_the_review_prompt_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = review_criteria_hash(SYSTEM_PROMPT, COLLECT_TOPICS)
    source = (prompts.PROMPTS_DIR / REVIEW_PROMPT).read_text(encoding="utf-8")
    (tmp_path / REVIEW_PROMPT).write_text(source + "\n- 새 지시\n", encoding="utf-8")
    monkeypatch.setattr(prompts, "PROMPTS_DIR", tmp_path)

    after = review_criteria_hash(SYSTEM_PROMPT, COLLECT_TOPICS)

    assert after != before


def test_review_criteria_hash_changes_when_the_system_prompt_changes(tmp_path: Path) -> None:
    changed = tmp_path / "system.md"
    changed.write_text(SYSTEM_PROMPT.read_text(encoding="utf-8") + "\n11. 새 규칙\n", encoding="utf-8")

    assert review_criteria_hash(changed, COLLECT_TOPICS) != review_criteria_hash(SYSTEM_PROMPT, COLLECT_TOPICS)


def test_review_criteria_hash_changes_when_the_collect_topics_change() -> None:
    assert review_criteria_hash(SYSTEM_PROMPT, (*COLLECT_TOPICS, "festival")) != review_criteria_hash(
        SYSTEM_PROMPT, COLLECT_TOPICS
    )


def test_review_criteria_hash_ignores_the_order_of_collect_topics() -> None:
    assert review_criteria_hash(SYSTEM_PROMPT, ("finance", "policy")) == review_criteria_hash(
        SYSTEM_PROMPT, ("policy", "finance")
    )


@pytest.mark.parametrize(
    ("name", "variables"),
    [
        ("news_keywords.md", {"today": "2026-11-18", "per_topic": 20, "topics_json": "[]", "topic_policy": "정책"}),
        (
            "keyword_review.md",
            {
                "today": "2026-11-18",
                "topics": "policy · finance",
                "candidates_json": "[]",
                "reasons": "| 코드 | 뜻 |",
                "topic_policy": "정책",
            },
        ),
    ],
)
def test_prompts_render_and_refuse_missing_variables(name: str, variables: dict[str, Any]) -> None:
    rendered = render_prompt(name, **variables)
    missing = dict(variables)
    missing.pop("topic_policy")

    assert "변수:" not in rendered
    assert "정책" in rendered
    with pytest.raises(Exception, match="topic_policy"):
        render_prompt(name, **missing)


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    token_file = tmp_path / "token"
    token_file.write_text("sk-ant-oat01-test-token-value\n", encoding="utf-8")
    return load_settings(
        write_config(
            {
                'token_file = "~/.blog-auto/keys/claude-oauth-token"': f'token_file = "{token_file}"',
                'claude_bin = "claude"': 'claude_bin = "sh"',
            }
        ),
        tmp_path / ".env",
    )


def _agent(
    write_config: WriteConfig,
    tmp_path: Path,
    connection: sqlite3.Connection,
    stdout: str,
    *,
    collect_topics: Sequence[Topic] | None = None,
    prompts: list[str] | None = None,
) -> ClaudeKeywordAgent:
    settings = _settings(write_config, tmp_path)

    def runner(
        args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int
    ) -> RunOutput:
        if prompts is not None:
            prompts.append(stdin)
        return RunOutput(returncode=0, stdout=stdout, stderr="")

    run_log = RunLog(tmp_path / "runs", "20261118-0010-test", known_secrets=(), now=lambda: NOW)
    return ClaudeKeywordAgent(
        agent=settings.agent,
        collect_topics=settings.collector.topics if collect_topics is None else collect_topics,
        connection=connection,
        run_id=None,
        run_log=run_log,
        environ={"PATH": "/bin:/usr/bin"},
        known_secrets=(),
        now=lambda: NOW,
        runner=runner,
    )


def _keep_first_envelope() -> str:
    return json.dumps(
        {
            "type": "result",
            "is_error": False,
            "structured_output": {"keep": ["k0"], "reject": [], "topic_changes": []},
            "total_cost_usd": 0.01,
            "usage": {"input_tokens": 1, "output_tokens": 1},
            "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 10, "outputTokens": 1}},
        }
    )


def test_review_prompt_allows_topic_changes_only_into_the_collect_topics(
    write_config: WriteConfig, tmp_path: Path, connection: sqlite3.Connection
) -> None:
    prompts: list[str] = []
    agent = _agent(
        write_config,
        tmp_path,
        connection,
        _keep_first_envelope(),
        collect_topics=("policy", "finance"),
        prompts=prompts,
    )

    agent.review_keywords(ITEMS[:1], today=date(2026, 11, 18))

    assert "수집 주제(policy · finance) 중에서만" in prompts[0]


def test_agent_criteria_hash_follows_its_collect_topics(
    write_config: WriteConfig, tmp_path: Path, connection: sqlite3.Connection
) -> None:
    (tmp_path / "narrow").mkdir()
    (tmp_path / "wide").mkdir()
    narrow = _agent(write_config, tmp_path / "narrow", connection, "", collect_topics=("policy",))
    wide = _agent(write_config, tmp_path / "wide", connection, "", collect_topics=("policy", "festival"))

    assert narrow.review_criteria_hash() != wide.review_criteria_hash()


def test_collect_agent_factory_hands_the_collect_topics_to_the_agent(
    write_config: WriteConfig, tmp_path: Path, connection: sqlite3.Connection
) -> None:
    settings = _settings(write_config, tmp_path)
    run_log = RunLog(tmp_path / "runs", "20261118-0010-test", known_secrets=(), now=lambda: NOW)

    agent = claude_agent_factory(settings)(connection, 1, run_log)

    expected = review_criteria_hash(settings.agent.system_prompt_file, settings.collector.topics)
    assert agent is not None and agent.review_criteria_hash() == expected


def test_review_call_is_recorded_with_usage(
    write_config: WriteConfig, tmp_path: Path, connection: sqlite3.Connection
) -> None:
    envelope = {
        "type": "result",
        "is_error": False,
        "structured_output": {"keep": ["k0"], "reject": [], "topic_changes": []},
        "total_cost_usd": 0.02,
        "usage": {"input_tokens": 2, "output_tokens": 80},
        "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 1200, "outputTokens": 90, "cacheCreationInputTokens": 300}},
    }
    agent = _agent(write_config, tmp_path, connection, json.dumps(envelope))

    review, _ = agent.review_keywords(ITEMS[:1], today=date(2026, 11, 18))

    row = connection.execute(
        "SELECT STEP, MODEL, COST_USD, INPUT_TOKENS, FAILURE_KIND, RAW_PATH FROM agent_calls"
    ).fetchone()
    assert review.keep == ["k0"]
    assert (row["STEP"], row["MODEL"], row["COST_USD"], row["INPUT_TOKENS"], row["FAILURE_KIND"]) == (
        "KEYWORD_REVIEW",
        "claude-opus-5-5",
        pytest.approx(0.02),
        1200,
        None,
    )
    assert (tmp_path / "runs" / row["RAW_PATH"]).is_file()


def test_failed_call_raises_and_is_recorded(
    write_config: WriteConfig, tmp_path: Path, connection: sqlite3.Connection
) -> None:
    envelope = {"type": "result", "is_error": False, "structured_output": {"wrong": True}}
    agent = _agent(write_config, tmp_path, connection, json.dumps(envelope))

    with pytest.raises(AgentStepError) as excinfo:
        agent.pick_news_keywords(INPUTS, per_topic=5, today=date(2026, 11, 18))

    failure = connection.execute("SELECT FAILURE_KIND FROM agent_calls").fetchone()["FAILURE_KIND"]
    assert excinfo.value.kind is FailureKind.OTHER
    assert failure == "other"
