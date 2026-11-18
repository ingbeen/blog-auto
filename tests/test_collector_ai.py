"""수집의 AI 단계 — 응답을 스크립트가 다시 검사하고, 프롬프트는 빈칸 없이 채워지고, 호출마다 기록이 남는다 (D95)."""

import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any, get_args

import pytest

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.agent.invoke import RunOutput
from blog_auto.agent.prompts import render_prompt
from blog_auto.clock import KST
from blog_auto.collector.ai import (
    REJECT_REASONS,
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
)
from blog_auto.config import load_settings
from blog_auto.db.connection import connect
from blog_auto.runlog import RunLog

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 11, 18, 0, 10, tzinfo=KST)
INPUTS = [NewsTopicInput(topic="policy", queries=["지원금 신청"], titles=["청년 월세 지원 확대"], frequent_phrases=[])]
ITEMS = [ReviewItem(id=f"k{index}", keyword=keyword, topic="policy") for index, keyword in enumerate("ABC")]


# ---------------------------------------------------------------- 뉴스 키워드 검사


def test_news_pick_keeps_only_keywords_in_titles() -> None:
    """제목 안에 있는 글자로 된 키워드만 받는다 — 띄어쓰기 · 문장부호 차이는 괜찮다.

    Given: 제목 「청년 월세 지원 확대」, 고른 키워드 「월세지원」 · 「청년·월세」 · 「근로장려금」
    When: 검사하면
    Then: 앞의 둘만, 문제 목록에 근로장려금
    """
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
    """띄어쓰기만 다른 중복 · 입력에 없는 주제 · 주제당 개수 초과는 버린다.

    Given: 「월세 지원」 · 「월세지원」(중복) · economy(입력에 없음) · 「청년」(개수 초과), 주제당 1개
    When: 검사하면
    Then: 「월세 지원」 하나, 문제 3건
    """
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


# ---------------------------------------------------------------- 후보 검토 검사


def test_review_maps_ids_to_keywords_with_topic_change() -> None:
    """keep · reject 를 id 로 받아 키워드별 판정으로 바꾸고, 주제 재분류는 keep 에만 적용한다.

    Given: A keep(→ finance), B reject(person), C keep, B 에도 재분류가 붙어 있음
    When: 판정을 맞추면
    Then: A keep · finance, B reject · person, C keep · policy, 문제 없음
    """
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
    """id 가 어긋나면: 모르는 id 는 버리고, 두 곳에 있으면 reject, 빠진 id 는 판정 없음.

    Given: keep [k0, k1, k9], reject [k1] — k2 는 빠짐, k9 는 모르는 id
    When: 판정을 맞추면
    Then: A keep, B reject, C 판정 없음, 문제 3건
    """
    review = KeywordReview(
        keep=["k0", "k1", "k9"], reject=[RejectedKeyword(id="k1", reason="off_topic", note="무관")], topic_changes=[]
    )

    verdicts, problems = apply_review(ITEMS, review)

    assert {key: v.keep for key, v in verdicts.items()} == {"A": True, "B": False}
    assert len(problems) == 3


# ---------------------------------------------------------------- 프롬프트


def test_reject_reason_table_matches_schema() -> None:
    """프롬프트에 싣는 사유 표의 코드는 응답 스키마의 열거형과 같다 — 한쪽만 고치면 AI 가 없는 코드를 쓴다.

    Given: REJECT_REASONS 와 RejectReason
    When: 코드 집합을 비교하면
    Then: 같다
    """
    assert set(REJECT_REASONS) == set(get_args(RejectReason))


@pytest.mark.parametrize(
    ("name", "variables"),
    [
        ("news_keywords.md", {"today": "2026-11-18", "per_topic": 20, "topics_json": "[]", "topic_policy": "정책"}),
        (
            "keyword_review.md",
            {"today": "2026-11-18", "candidates_json": "[]", "reasons": "| 코드 | 뜻 |", "topic_policy": "정책"},
        ),
    ],
)
def test_prompts_render_and_refuse_missing_variables(name: str, variables: dict[str, Any]) -> None:
    """프롬프트는 머리의 변수로 채워지고, 하나라도 빠지면 빈칸으로 넘어가지 않고 멈춘다.

    Given: 변수를 다 준 경우와 하나 뺀 경우
    When: 렌더하면
    Then: 다 주면 변수 목록 주석 없이 본문이 나오고, 빼면 예외
    """
    rendered = render_prompt(name, **variables)
    missing = dict(variables)
    missing.pop("topic_policy")

    assert "변수:" not in rendered
    assert "정책" in rendered
    with pytest.raises(Exception, match="topic_policy"):
        render_prompt(name, **missing)


# ---------------------------------------------------------------- claude -p 호출 기록


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    yield opened
    opened.close()


def _agent(
    write_config: WriteConfig, tmp_path: Path, connection: sqlite3.Connection, stdout: str
) -> ClaudeKeywordAgent:
    token_file = tmp_path / "token"
    token_file.write_text("sk-ant-oat01-test-token-value\n", encoding="utf-8")
    settings = load_settings(
        write_config(
            {
                'token_file = "~/.blog-auto/keys/claude-oauth-token"': f'token_file = "{token_file}"',
                'claude_bin = "claude"': 'claude_bin = "sh"',
            }
        ),
        tmp_path / ".env",
    )

    def runner(
        args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int
    ) -> RunOutput:
        return RunOutput(returncode=0, stdout=stdout, stderr="")

    run_log = RunLog(tmp_path / "runs", "20261118-0010-test", known_secrets=(), now=lambda: NOW)
    return ClaudeKeywordAgent(
        agent=settings.agent,
        connection=connection,
        run_id=None,
        run_log=run_log,
        environ={"PATH": "/bin:/usr/bin"},
        known_secrets=(),
        now=lambda: NOW,
        runner=runner,
    )


def test_review_call_is_recorded_with_usage(
    write_config: WriteConfig, tmp_path: Path, connection: sqlite3.Connection
) -> None:
    """AI 호출마다 agent_calls 한 행(단계 · 모델 · 비용 · 토큰 · 원문 경로)이 남고, 응답은 스키마 모델로 온다.

    Given: structured_output 에 검토 결과를 담고, usage 와 modelUsage 의 토큰이 다른 claude 응답
    When: 후보를 검토하면
    Then: KeywordReview, agent_calls 에 KEYWORD_REVIEW 행 (비용 0.02 · 입력 토큰 1200), 원문 있음
          — 입력 토큰은 usage 의 2 가 아니라 modelUsage 의 1200 (DESIGN §4.2)
    """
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
    """스키마에 맞지 않는 응답은 AgentStepError 로 올리고, 실패 갈래도 기록한다.

    Given: structured_output 이 스키마와 다른 응답
    When: 뉴스 키워드를 고르면
    Then: AgentStepError(other), agent_calls 의 FAILURE_KIND 는 other
    """
    envelope = {"type": "result", "is_error": False, "structured_output": {"wrong": True}}
    agent = _agent(write_config, tmp_path, connection, json.dumps(envelope))

    with pytest.raises(AgentStepError) as excinfo:
        agent.pick_news_keywords(INPUTS, per_topic=5, today=date(2026, 11, 18))

    failure = connection.execute("SELECT FAILURE_KIND FROM agent_calls").fetchone()["FAILURE_KIND"]
    assert excinfo.value.kind is FailureKind.OTHER
    assert failure == "other"
