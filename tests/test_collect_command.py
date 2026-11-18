"""`blog collect` 한 번 — 호출마다 원문 · 기록이 남고, 실행 기록이 닫히고, 비밀값은 어디에도 없다 (D76 · D78).

예시 설정 그대로(주제 3 · 시드 키워드 22 · 뉴스 질의 6 · 지표 3)를 녹화 응답을 돌려주는 MockTransport 로 돌린다.
"""

import gzip
import json
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest

from blog_auto.clock import KST
from blog_auto.collector.ai import KeywordReview, NewsKeywordPick, NewsTopicInput, ReviewItem
from blog_auto.collector.command import run_collect
from blog_auto.config import ConfigError, Settings, load_settings
from blog_auto.db.connection import connect

WriteConfig = Callable[[dict[str, str]], Path]
FIXTURES = Path(__file__).parent / "fixtures" / "collector"
NOW = datetime(2026, 11, 18, 0, 10, tzinfo=KST)
ENV = {
    "NAVER_CLIENT_ID": "hub-client-id-0001",
    "NAVER_CLIENT_SECRET": "hub-client-secret-0001",
    "NAVER_AD_CUSTOMER_ID": "customer-0001",
    "NAVER_AD_API_KEY": "ad-access-license-0001",
    "NAVER_AD_SECRET_KEY": "ad-secret-key-0001",
    "ECOS_API_KEY": "ecos-key-abcdef123456",
}


class KeepAllAgent:
    """뉴스 키워드는 고르지 않고, 검토는 모두 통과시키는 가짜 AI."""

    def pick_news_keywords(self, inputs: Sequence[NewsTopicInput], *, per_topic: int, today: date) -> NewsKeywordPick:
        return NewsKeywordPick(keywords=[])

    def review_keywords(self, items: Sequence[ReviewItem], *, today: date) -> tuple[KeywordReview, str]:
        return KeywordReview(keep=[item.id for item in items], reject=[], topic_changes=[]), "session-test"


class NoPhrases:
    def top_phrases(self, titles: Iterable[str], queries: Sequence[str], top_n: int) -> list[str]:
        return []


def _respond(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    if host == "api.searchad.naver.com":
        return httpx.Response(200, text=(FIXTURES / "searchad-keywordstool.json").read_text(encoding="utf-8"))
    if path == "/search/v1/news":
        return httpx.Response(200, text=(FIXTURES / "search-news.json").read_text(encoding="utf-8"))
    if path == "/search/v1/blog":
        return httpx.Response(200, text=(FIXTURES / "search-blog.json").read_text(encoding="utf-8"))
    if path == "/search-trend/v1/search":
        # 요청한 그룹마다 녹화 응답의 첫 그룹 시계열을 돌려줌
        recorded = json.loads((FIXTURES / "datalab-search.json").read_text(encoding="utf-8"))
        groups = json.loads(request.content)["keywordGroups"]
        sample = recorded["results"][0]
        recorded["results"] = [
            {**sample, "title": group["groupName"], "keywords": group["keywords"]} for group in groups
        ]
        return httpx.Response(200, json=recorded)
    if host == "ecos.bok.or.kr":
        return httpx.Response(200, text=(FIXTURES / "ecos-statisticsearch.json").read_text(encoding="utf-8"))
    raise AssertionError(f"예상하지 못한 요청: {request.url}")


def _settings(write_config: WriteConfig, tmp_path: Path, env: dict[str, str]) -> Settings:
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
        }
    )
    env_file = tmp_path / ".env"
    env_file.write_text("".join(f"{key}={value}\n" for key, value in env.items()), encoding="utf-8")
    return load_settings(config_file, env_file)


def test_every_call_is_recorded_with_raw_file_and_no_secret(write_config: WriteConfig, tmp_path: Path) -> None:
    """호출 수 = api_calls 행 수 = raw 원문 파일 수이고, 실행 폴더 · 실행 기록 어디에도 비밀값이 없다.

    Given: 예시 설정, 키 6개가 든 .env, 녹화 응답을 주는 MockTransport
    When: 수집을 한 번 돌리면
    Then: 종료 코드 0, runs 행이 COLLECT · 끝 시각 · 0 으로 닫힘, 세 개수가 같음, 비밀값 없음
    """
    settings = _settings(write_config, tmp_path, ENV)

    outcome = run_collect(
        settings,
        trigger_type="MANUAL",
        transport=httpx.MockTransport(_respond),
        now=lambda: NOW,
        sleep=lambda _: None,
        phrase_source=NoPhrases,
        agent_factory=lambda *_: None,
    )

    raw_files = sorted((outcome.run_dir / "raw" / "api").glob("*.json.gz"))
    texts = [gzip.decompress(path.read_bytes()).decode("utf-8") for path in raw_files]
    texts.append((outcome.run_dir / "run.jsonl").read_text(encoding="utf-8"))
    connection = connect(settings.paths.db_file)
    run = connection.execute("SELECT COMMAND, FINISHED_AT, EXIT_CODE, SUMMARY_JSON FROM runs").fetchone()
    call_rows = connection.execute("SELECT COUNT(*) FROM api_calls").fetchone()[0]
    connection.close()
    texts.append(run["SUMMARY_JSON"])

    assert outcome.exit_code == 0
    assert (run["COMMAND"], run["FINISHED_AT"] is not None, run["EXIT_CODE"]) == ("COLLECT", True, 0)
    assert call_rows == len(raw_files) == sum(outcome.calls.values()) > 0
    assert set(outcome.calls) == {"SEARCHAD", "SEARCH", "DATALAB", "ECOS"}
    assert not [secret for secret in ENV.values() for text in texts if secret in text]


def test_missing_naver_keys_stop_before_any_call(write_config: WriteConfig, tmp_path: Path) -> None:
    """후보에 필요한 키가 비면 아무것도 부르지 않고 어느 키인지 알려 준다.

    Given: ECOS 키만 든 .env
    When: 수집하면
    Then: ConfigError 에 NAVER_CLIENT_ID · NAVER_AD_SECRET_KEY, DB 도 만들지 않음
    """
    settings = _settings(write_config, tmp_path, {"ECOS_API_KEY": ENV["ECOS_API_KEY"]})

    with pytest.raises(ConfigError, match="NAVER_CLIENT_ID.*NAVER_AD_SECRET_KEY"):
        run_collect(settings, trigger_type="MANUAL", transport=httpx.MockTransport(_respond), now=lambda: NOW)

    assert not settings.paths.db_file.exists()


def test_ai_review_verdicts_are_linked_to_the_run(write_config: WriteConfig, tmp_path: Path) -> None:
    """AI 단계를 엮으면 검토 방식이 AI 이고, 판정 이력이 그 실행의 ID 로 남는다 (D95).

    Given: 검토를 모두 통과시키는 AI
    When: 수집을 한 번 돌리면
    Then: 검토 방식 AI, keyword_reviews 의 RUN_ID 는 모두 이번 실행
    """
    settings = _settings(write_config, tmp_path, ENV)

    outcome = run_collect(
        settings,
        trigger_type="MANUAL",
        transport=httpx.MockTransport(_respond),
        now=lambda: NOW,
        sleep=lambda _: None,
        phrase_source=NoPhrases,
        agent_factory=lambda *_: KeepAllAgent(),
    )

    connection = connect(settings.paths.db_file)
    run_id = connection.execute("SELECT ID FROM runs WHERE RUN_KEY = ?", (outcome.run_key,)).fetchone()[0]
    review_runs = {row[0] for row in connection.execute("SELECT RUN_ID FROM keyword_reviews")}
    connection.close()

    assert outcome.summary is not None
    assert outcome.summary.review.mode == "AI"
    assert review_runs == {run_id}
