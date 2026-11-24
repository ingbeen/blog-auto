import contextlib
import json
import os
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.browser.chrome import PROFILE_LOCK_NAME
from blog_auto.clock import KST
from blog_auto.config import BrowserConfig, Settings, StepConfig, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.lock import lock_path, run_lock
from blog_auto.models import (
    Fact,
    FactCheck,
    HeadingBlock,
    ParagraphBlock,
    PostDraft,
    Research,
    SelectResult,
    Source,
)
from blog_auto.notify.telegram import NotifyError
from blog_auto.publisher.save import DriverResult, PostDriver, SaveStop, SaveTarget
from blog_auto.run import RunDeps, RunOutcome, RunRequest, run_pipeline
from blog_auto.writer import command

WriteConfig = Callable[[dict[str, str]], Path]
FIXTURES = Path(__file__).parent / "fixtures" / "collector"
NOW = datetime(2026, 11, 20, 0, 30, tzinfo=KST)
NAVER_ENV = {
    "NAVER_CLIENT_ID": "hub-client-id-0001",
    "NAVER_CLIENT_SECRET": "hub-client-secret-0001",
    "NAVER_AD_CUSTOMER_ID": "customer-0001",
    "NAVER_AD_API_KEY": "ad-access-license-0001",
    "NAVER_AD_SECRET_KEY": "ad-secret-key-0001",
}
SCHEDULE = RunRequest(count=None, save=True, trigger="SCHEDULE")
MANUAL_ONE = RunRequest(count=1, save=True, trigger="MANUAL")


@dataclass
class FakeCaller:
    responses: dict[str, list[BaseModel | AgentStepError]]
    steps: list[str] = field(default_factory=list)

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
        self.steps.append(step_name)
        item = self.responses[step_name].pop(0)
        if isinstance(item, AgentStepError):
            raise item
        if not isinstance(item, output_model):
            raise AssertionError(f"{step_name} 응답이 {output_model.__name__} 가 아닙니다")
        return item, f"session-{len(self.steps)}"


class FakePainter:
    def title_card(self, *, lines: Sequence[str], label: str, footnote: str, out: Path) -> None:
        self._png(out)

    def chart(self, series_id: str, out: Path) -> None:
        self._png(out)

    def illustration(self, svg: str, out: Path) -> None:
        self._png(out)

    def close(self) -> None:
        pass

    def _png(self, out: Path) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x89PNG fake")


@dataclass
class FakeDriver:
    stop: FailureKind | None = None
    saved: list[str] = field(default_factory=list)

    def save(
        self,
        target: SaveTarget,
        *,
        shots_dir: Path,
        before_click: Callable[[int], None],
        confirm: Callable[[str], bool] | None,
        own_resume: Callable[[datetime], bool],
    ) -> DriverResult:
        if self.stop is not None:
            raise SaveStop(self.stop, "로그인 화면으로 넘어갔습니다", input_started=False)
        before_click(3)
        self.saved.append(target.package.title)
        return DriverResult(declined=False, draft_count_before=3, draft_count_after=4, notes=())


@dataclass
class FakeSender:
    fail: bool = False
    sent: list[tuple[str, bool]] = field(default_factory=list)

    def send(self, text: str, *, silent: bool) -> None:
        if self.fail:
            raise NotifyError("텔레그램이 거절했습니다 — HTTP 401")
        self.sent.append((text, silent))


@dataclass
class FakeQuitter:
    lock: Path | None = None
    calls: int = 0

    def __call__(self, config: BrowserConfig) -> int:
        self.calls += 1
        if self.lock is not None:
            self.lock.unlink()
        return 4321


class NoPhrases:
    def top_phrases(self, titles: Iterable[str], queries: Sequence[str], top_n: int) -> list[str]:
        return []


def _naver(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    if host == "api.searchad.naver.com":
        return httpx.Response(200, text=(FIXTURES / "searchad-keywordstool.json").read_text(encoding="utf-8"))
    if path in ("/search/v1/news", "/search/v1/blog"):
        name = "search-news.json" if path.endswith("news") else "search-blog.json"
        return httpx.Response(200, text=(FIXTURES / name).read_text(encoding="utf-8"))
    if path == "/search-trend/v1/search":
        recorded = json.loads((FIXTURES / "datalab-search.json").read_text(encoding="utf-8"))
        sample = recorded["results"][0]
        groups = json.loads(request.content)["keywordGroups"]
        recorded["results"] = [{**sample, "title": g["groupName"], "keywords": g["keywords"]} for g in groups]
        return httpx.Response(200, json=recorded)
    raise AssertionError(f"예상하지 못한 요청: {request.url}")


def _broken_naver(request: httpx.Request) -> httpx.Response:
    raise RuntimeError("수집 중 모르는 오류")


SOURCES = [
    Source.model_validate(
        {"id": sid, "url": url, "title": "t", "publisher": "p", "published_at": None, "is_official": True}
    )
    for sid, url in (
        ("s1", "https://www.nts.go.kr/eitc"),
        ("s2", "https://www.korea.kr/briefing"),
        ("s3", "https://news.example.com/eitc"),
    )
]
RESEARCH = Research(
    queries=["근로장려금 신청", "근로장려금 지급액 2026", "근로장려금 기한 후 신청"],
    sources=SOURCES,
    facts=[Fact(claim="최대 지급액은 330만 원", value="330만", unit="원", as_of="2026-05-01", source_ids=["s1"])],
    reader_questions=[],
    conflicts=[],
    unverified=[],
)
DRAFT = PostDraft(
    title="근로장려금 신청 정리",
    title_candidates=["근로장려금 정리", "근로장려금 신청", "근로장려금 기간"],
    thumbnail_lines=["근로장려금", "신청 방법 정리"],
    tags=["근로장려금"],
    summary="근로장려금 신청 방법을 정리했어요.",
    blocks=[
        ParagraphBlock(
            type="paragraph",
            text="근로장려금은 최대 330만 원까지 받을 수 있어요.",
            align="left",
            source_ids=["s1"],
            emphasis=[],
        ),
        HeadingBlock(type="heading", text="신청 방법"),
        ParagraphBlock(
            type="paragraph", text="홈택스에서 신청할 수 있어요.", align="left", source_ids=["s2"], emphasis=[]
        ),
    ],
)
PASS = FactCheck(findings=[], number_reviews=[], verdict="pass")


def _select(*ids: str) -> SelectResult:
    return SelectResult.model_validate(
        {
            "selected": [{"id": i, "format": "policy", "search_intent": f"{i} 신청 방법", "reason": "r"} for i in ids],
            "rejected": [],
        }
    )


def _one_post() -> FakeCaller:
    return FakeCaller({"SELECT": [_select("c1")], "RESEARCH": [RESEARCH], "WRITE": [DRAFT], "FACTCHECK": [PASS]})


def _settings(write_config: WriteConfig, tmp_path: Path, *, env: dict[str, str], **lines: str) -> Settings:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    token = tmp_path / "keys" / "claude-oauth-token"
    token.parent.mkdir(exist_ok=True)
    token.write_text("token-value-0001", encoding="utf-8")
    token.chmod(0o600)
    replacements = {
        'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
        'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
        'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
        'home_dir = "~/.blog-auto"': f'home_dir = "{home}"',
        'token_file = "~/.blog-auto/keys/claude-oauth-token"': f'token_file = "{token}"',
        "length_min = 1500": "length_min = 20",
        **lines,
    }
    env_file = tmp_path / ".env"
    env_file.write_text("".join(f"{key}={value}\n" for key, value in env.items()), encoding="utf-8")
    return load_settings(write_config(replacements), env_file)


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    return _settings(write_config, tmp_path, env=NAVER_ENV)


@pytest.fixture
def no_keys(write_config: WriteConfig, tmp_path: Path) -> Settings:
    loaded = _settings(write_config, tmp_path, env={})
    _seed(loaded)
    return loaded


def _seed(settings: Settings) -> None:
    connection = connect(settings.paths.db_file)
    for keyword, score in (("근로장려금", 9.0), ("자녀장려금", 8.0)):
        keyword_id = save_keyword(
            connection, keyword=keyword, topic="POLICY", exclusion_reason=None, now=NOW.isoformat()
        )
        upsert_snapshot(connection, Snapshot(keyword_id, "2026-11-19", "SEED", 100, 200, "높음", 10, 1.1, score, {}))
    connection.close()


@pytest.fixture(autouse=True)
def reference_packs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(command, "STYLE_PACKS_DIR", tmp_path / "packs")


def _run(
    settings: Settings,
    request: RunRequest,
    *,
    caller: FakeCaller | None = None,
    driver: FakeDriver | None = None,
    sender: FakeSender | None = None,
    naver: Callable[[httpx.Request], httpx.Response] = _naver,
    environ: dict[str, str] | None = None,
    painter_factory: Callable[..., Any] | None = None,
    quitter: FakeQuitter | None = None,
) -> RunOutcome:
    used_driver = driver or FakeDriver()

    def open_driver(_: Settings) -> contextlib.AbstractContextManager[PostDriver]:
        return contextlib.nullcontext(used_driver)

    deps = RunDeps(
        chrome_quitter=quitter or FakeQuitter(),
        now=lambda: NOW,
        sender_factory=lambda _: sender,
        collect_transport=httpx.MockTransport(naver),
        sleep=lambda _: None,
        phrase_source=NoPhrases,
        keyword_agent_factory=lambda *_: None,
        caller_factory=lambda *_: caller or _one_post(),
        painter_factory=painter_factory or (lambda *_: FakePainter()),
        driver_factory=open_driver,
        link_transport=httpx.MockTransport(lambda _: httpx.Response(200)),
    )
    return run_pipeline(settings, request, environ=environ or {}, deps=deps)


@contextlib.contextmanager
def _db(settings: Settings) -> Iterator[sqlite3.Connection]:
    connection = connect(settings.paths.db_file)
    try:
        yield connection
    finally:
        connection.close()


def _runs(settings: Settings) -> list[sqlite3.Row]:
    with _db(settings) as connection:
        return connection.execute("SELECT * FROM runs ORDER BY ID").fetchall()


def test_scheduled_run_collects_writes_saves_and_notifies_once(settings: Settings) -> None:
    sender, driver = FakeSender(), FakeDriver()

    outcome = _run(settings, SCHEDULE, sender=sender, driver=driver)

    rows = _runs(settings)
    assert outcome.exit_code == 0
    assert [(r["COMMAND"], r["TRIGGER_TYPE"], r["FINISHED_AT"] is not None, r["EXIT_CODE"]) for r in rows] == [
        ("RUN", "SCHEDULE", True, 0)
    ]
    assert outcome.run_dir is not None and outcome.write is not None
    assert list((outcome.run_dir / "raw" / "api").glob("*.json.gz"))
    assert outcome.write.posts[0].post_dir.parent == outcome.run_dir
    assert driver.saved == ["근로장려금 신청 정리"]
    assert len(sender.sent) == 1
    text, silent = sender.sent[0]
    assert silent is True
    assert text.splitlines()[0].endswith("예약 실행")
    assert text.splitlines()[1] == "임시저장 1 / 목표 2편"


@pytest.mark.parametrize(("request_", "closes"), [(SCHEDULE, True), (MANUAL_ONE, False)], ids=["schedule", "manual"])
def test_only_scheduled_run_quits_the_running_dedicated_chrome(
    settings: Settings, request_: RunRequest, closes: bool
) -> None:
    settings.browser.profile_dir.mkdir(parents=True)
    lock = settings.browser.profile_dir / PROFILE_LOCK_NAME
    lock.symlink_to("host.local-4321")
    quitter, sender = FakeQuitter(lock), FakeSender()

    _run(settings, request_, sender=sender, quitter=quitter)

    assert quitter.calls == (1 if closes else 0)
    assert ("[경고] 켜져 있던 전용 크롬을 닫고 저장했습니다" in sender.sent[0][0]) is closes


def test_notify_failure_does_not_change_the_result(settings: Settings) -> None:
    outcome = _run(settings, MANUAL_ONE, sender=FakeSender(fail=True))

    summary = json.loads(_runs(settings)[0]["SUMMARY_JSON"])
    assert outcome.exit_code == 0
    assert outcome.notify_error is not None and "HTTP 401" in outcome.notify_error
    assert summary["notify_error"] == outcome.notify_error


def test_missing_naver_keys_flag_urgent_and_write_from_earlier_candidates(no_keys: Settings) -> None:
    sender, driver = FakeSender(), FakeDriver()

    outcome = _run(no_keys, MANUAL_ONE, sender=sender, driver=driver)

    assert driver.saved == ["근로장려금 신청 정리"]
    assert sender.sent[0][0].splitlines()[2].startswith("[긴급] 수집: .env 에 값이 없습니다")
    assert outcome.exit_code == 1


def test_unexpected_collect_error_is_reported_and_writing_continues(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, env=NAVER_ENV)
    _seed(settings)
    sender, driver = FakeSender(), FakeDriver()

    outcome = _run(settings, MANUAL_ONE, sender=sender, driver=driver, naver=_broken_naver)

    assert driver.saved == ["근로장려금 신청 정리"]
    assert "[수집 실패] 수집: RuntimeError: 수집 중 모르는 오류" in sender.sent[0][0]
    assert outcome.run_dir is not None
    assert "collect_crashed" in (outcome.run_dir / "run.jsonl").read_text(encoding="utf-8")


def test_limit_stops_remaining_posts_and_is_reported(no_keys: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1", "c2")],
            "RESEARCH": [AgentStepError("RESEARCH", FailureKind.LIMIT, "You've hit your session limit")],
        }
    )
    sender, driver = FakeSender(), FakeDriver()

    outcome = _run(
        no_keys, RunRequest(count=2, save=True, trigger="MANUAL"), caller=caller, sender=sender, driver=driver
    )

    text = sender.sent[0][0]
    assert driver.saved == []
    assert "[한도] limit 실패로 남은 글을 멈췄습니다" in text
    assert "쓰지 못한 키워드: 자녀장려금" in text
    assert outcome.exit_code == 1


def test_claude_auth_failure_at_select_is_urgent(no_keys: Settings) -> None:
    caller = FakeCaller({"SELECT": [AgentStepError("SELECT", FailureKind.AUTH, "invalid auth token")]})
    sender = FakeSender()

    outcome = _run(no_keys, MANUAL_ONE, caller=caller, sender=sender)

    assert outcome.write is not None and outcome.write.posts == []
    assert "[긴급] 선정 단계 실패(auth)" in sender.sent[0][0]
    assert outcome.exit_code == 1


def test_naver_login_screen_at_save_is_urgent(no_keys: Settings) -> None:
    sender = FakeSender()

    outcome = _run(no_keys, MANUAL_ONE, sender=sender, driver=FakeDriver(stop=FailureKind.AUTH))

    text = sender.sent[0][0]
    assert "[긴급] 임시저장: 로그인 화면으로 넘어갔습니다" in text
    assert "→ blog save --post-dir" in text
    assert outcome.exit_code == 1


def test_crash_sends_urgent_notice_closes_the_run_and_reraises(no_keys: Settings) -> None:
    def broken_painter(*_: object) -> FakePainter:
        raise RuntimeError("그리는 쪽 고장")

    sender = FakeSender()

    with pytest.raises(RuntimeError, match="그리는 쪽 고장"):
        _run(no_keys, MANUAL_ONE, sender=sender, painter_factory=broken_painter)

    row = _runs(no_keys)[0]
    assert len(sender.sent) == 1
    assert "[긴급]" in sender.sent[0][0] and "RuntimeError: 그리는 쪽 고장" in sender.sent[0][0]
    assert (row["FINISHED_AT"] is not None, row["EXIT_CODE"]) == (True, 1)
    assert json.loads(row["SUMMARY_JSON"])["error"] == "RuntimeError: 그리는 쪽 고장"


@pytest.mark.parametrize("count", [None, 1], ids=["daily_drafts", "with_count"])
def test_schedule_with_zero_daily_drafts_is_refused_and_notified(
    write_config: WriteConfig, tmp_path: Path, count: int | None
) -> None:
    settings = _settings(write_config, tmp_path, env=NAVER_ENV, **{"daily_drafts = 2": "daily_drafts = 0"})
    sender = FakeSender()

    outcome = _run(settings, RunRequest(count=count, save=True, trigger="SCHEDULE"), sender=sender)

    assert outcome.exit_code == 1
    assert outcome.refused is not None and "예약 실행을 하지 않습니다" in outcome.refused
    assert _runs(settings) == []
    assert "예약 실행을 시작하지 않았습니다" in sender.sent[0][0]


def test_manual_run_without_count_and_zero_drafts_is_refused_quietly(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, env=NAVER_ENV, **{"daily_drafts = 2": "daily_drafts = 0"})
    sender = FakeSender()

    outcome = _run(settings, RunRequest(count=None, save=True, trigger="MANUAL"), sender=sender)

    assert outcome.refused is not None and "--count" in outcome.refused
    assert sender.sent == []


def test_api_key_in_environment_is_refused(settings: Settings) -> None:
    outcome = _run(settings, SCHEDULE, sender=FakeSender(), environ={"ANTHROPIC_API_KEY": ""})

    assert outcome.refused is not None and "ANTHROPIC_API_KEY" in outcome.refused
    assert _runs(settings) == []


def test_missing_key_file_is_refused(settings: Settings) -> None:
    settings.agent.token_file.unlink()

    outcome = _run(settings, MANUAL_ONE, sender=FakeSender())

    assert outcome.refused is not None and "키 파일" in outcome.refused


def test_account_in_the_order_without_a_usable_token_is_refused_and_notified(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path, env=NAVER_ENV, **{"accounts = []": 'accounts = ["a", "b"]'})
    folder = settings.agent.token_file.parent / "claude"
    folder.mkdir()
    (folder / "b").write_text("token-b", encoding="utf-8")
    (folder / "b").chmod(0o600)
    sender = FakeSender()

    outcome = _run(settings, SCHEDULE, sender=sender)

    assert outcome.refused is not None
    assert "Claude 계정" in outcome.refused
    assert "저장된 계정이 아닙니다: a" in outcome.refused
    assert "save-claude-token.sh a" in outcome.refused
    assert _runs(settings) == []
    assert len(sender.sent) == 1


def test_running_lock_refuses_a_second_run(settings: Settings) -> None:
    sender = FakeSender()

    with run_lock(lock_path(settings.paths.home_dir)):
        outcome = _run(settings, SCHEDULE, sender=sender)

    assert outcome.refused is not None and "진행 중" in outcome.refused
    assert _runs(settings) == []
    assert len(sender.sent) == 1


def test_backup_runs_on_the_weekday_only_once(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, env={}, **{"backup_weekday = 7": "backup_weekday = 5"})
    _seed(settings)
    sender = FakeSender()
    select_fails = FakeCaller({"SELECT": [AgentStepError("SELECT", FailureKind.AUTH, "invalid auth token")]})

    first = _run(settings, MANUAL_ONE, sender=sender)
    second = _run(settings, MANUAL_ONE, sender=sender, caller=select_fails)

    assert first.backup is not None and first.backup.is_file()
    assert second.backup is None
    assert len(list((settings.paths.data_dir / "backups").glob("*.db"))) == 1
    assert "DB 백업:" in sender.sent[0][0]


def test_no_backup_on_other_weekdays(no_keys: Settings) -> None:
    outcome = _run(no_keys, MANUAL_ONE, sender=FakeSender())

    assert outcome.backup is None
    assert not (no_keys.paths.data_dir / "backups").exists()


def test_lock_file_is_left_in_place(settings: Settings) -> None:
    _run(settings, MANUAL_ONE, sender=FakeSender())

    assert lock_path(settings.paths.home_dir).is_file()
    assert os.access(lock_path(settings.paths.home_dir), os.R_OK)
