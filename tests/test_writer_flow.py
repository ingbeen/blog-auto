import contextlib
import json
import random
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.config import Settings, StepConfig, TitleCardPalette, Topic, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.indicators import upsert_points
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.db.season import StoredEvent, upsert_events, written_signatures
from blog_auto.images.photo import Photo, PhotoError
from blog_auto.models import (
    CardKind,
    DisclaimerBlock,
    Emphasis,
    Fact,
    FactCheck,
    FinalDraft,
    Finding,
    HeadingBlock,
    Illustration,
    ImageBlock,
    NumberReview,
    ParagraphBlock,
    PhotoCheck,
    PhotoProblem,
    PostDraft,
    PostPackage,
    Research,
    SelectResult,
    Source,
)
from blog_auto.publisher.save import DriverResult, PostDriver, SaveStop, SaveTarget
from blog_auto.season.board import event_signature
from blog_auto.season.events import SeasonEvent
from blog_auto.style.sample import Sample, SampleComponent, SampleLine, samples_dir, write_sample
from blog_auto.writer import command
from blog_auto.writer.command import WriteOutcome, WriteRequest, run_write
from blog_auto.writer.rewrite import RewriteSource, RewriteSourceError, load_rewrite_source, run_rewrite
from blog_auto.writer.titles import MISSING_KEYS

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 11, 18, 9, 0, tzinfo=KST)
Response = BaseModel | AgentStepError


@dataclass
class FakeCaller:
    responses: dict[str, list[Response]]
    calls: list[tuple[str, str, Path, int | None]] = field(default_factory=list)
    images: list[tuple[str, tuple[Path, ...]]] = field(default_factory=list)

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
        self.calls.append((step_name, prompt, raw_dir, post_id))
        if images:
            self.images.append((step_name, tuple(images)))
        queue = self.responses.get(step_name, [])
        if not queue:
            raise AssertionError(f"{step_name} 에 줄 응답이 더 없습니다")
        item = queue.pop(0)
        if isinstance(item, AgentStepError):
            raise item
        if not isinstance(item, output_model):
            raise AssertionError(f"{step_name} 응답이 {output_model.__name__} 가 아닙니다")
        return item, f"session-{len(self.calls)}"

    def steps(self) -> list[str]:
        return [call[0] for call in self.calls]

    def prompts(self, step_name: str) -> list[str]:
        return [call[1] for call in self.calls if call[0] == step_name]


@dataclass
class FakePhotoMaker:
    results: list[Photo | PhotoError] = field(default_factory=list)
    made: list[tuple[str, int, int | None]] = field(default_factory=list)

    def make(self, prompt: str, *, seed: int, post_id: int | None) -> Photo:
        self.made.append((prompt, seed, post_id))
        if not self.results:
            raise AssertionError("사진을 더 만들 응답이 없습니다")
        item = self.results.pop(0)
        if isinstance(item, PhotoError):
            raise item
        return item


@dataclass
class FakePainter:
    drawn: list[tuple[str, str]] = field(default_factory=list)
    palettes: list[TitleCardPalette] = field(default_factory=list)
    closed: bool = False

    def title_card(
        self, *, lines: Sequence[str], label: str, footnote: str, palette: TitleCardPalette, out: Path
    ) -> None:
        self.palettes.append(palette)
        self._png(out, f"title_card:{' / '.join(lines)}:{label}:{footnote}")

    def card(self, *, kind: CardKind, lines: Sequence[str], palette: TitleCardPalette, out: Path) -> None:
        self._png(out, f"card:{kind}:{' / '.join(lines)}")

    def chart(self, series_id: str, out: Path) -> None:
        self._png(out, f"chart:{series_id}")

    def illustration(self, svg: str, out: Path) -> None:
        self._png(out, "illustration")

    def close(self) -> None:
        self.closed = True

    def _png(self, out: Path, kind: str) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x89PNG fake")
        self.drawn.append((kind, out.name))


@dataclass
class FakeDriver:
    caller: FakeCaller
    fail: bool = False
    opened: int = 0
    saved: list[tuple[str, int]] = field(default_factory=list)

    def save(
        self,
        target: SaveTarget,
        *,
        shots_dir: Path,
        before_click: Callable[[int], None],
        confirm: Callable[[str], bool] | None,
        own_resume: Callable[[datetime], bool],
    ) -> DriverResult:
        self.saved.append((target.package.title, len(self.caller.calls)))
        if self.fail:
            raise SaveStop(FailureKind.OTHER, "저장 전 대조가 다릅니다", input_started=True)
        before_click(3)
        return DriverResult(declined=False, draft_count_before=3, draft_count_after=4, notes=())


def _source(source_id: str, url: str) -> Source:
    return Source.model_validate(
        {"id": source_id, "url": url, "title": "t", "publisher": "p", "published_at": None, "is_official": True}
    )


SOURCES = [
    _source("s1", "https://www.nts.go.kr/eitc"),
    _source("s2", "https://www.korea.kr/briefing"),
    _source("s3", "https://news.example.com/eitc"),
]
FACTS = [
    Fact(claim="근로장려금 최대 지급액은 330만 원", value="330만", unit="원", as_of="2026-05-01", source_ids=["s1"]),
    Fact(claim="정기 신청은 5월 1일부터 31일까지", value=None, unit=None, as_of="2026-05-01", source_ids=["s2"]),
]


def _research(**fields: Any) -> Research:
    values: dict[str, Any] = {
        "queries": ["근로장려금 신청", "근로장려금 지급액 2026", "근로장려금 기한 후 신청"],
        "sources": SOURCES,
        "facts": FACTS,
        "reader_questions": [],
        "conflicts": [],
        "unverified": [],
    }
    values.update(fields)
    return Research.model_validate(values)


SUMMARY_CARD = ImageBlock(
    type="image", kind="summary", spec="한눈에 정리\n최대 330만 원\n5월 1일 ~ 31일 신청", alt="요약", caption=None
)


def _draft(first: str | None = None, *, finance: bool = False, keyword: str = "근로장려금") -> PostDraft:
    opening = first or f"{keyword}은 일하는 가구를 돕는 제도예요. 최대 330만 원까지 받을 수 있어요."
    blocks: list[Any] = [
        ParagraphBlock(type="paragraph", text=opening, align="left", source_ids=["s1"], emphasis=[]),
        HeadingBlock(type="heading", text="신청 기간"),
        ParagraphBlock(
            type="paragraph", text="정기 신청은 5월 1일부터 31일까지예요.", align="left", source_ids=["s2"], emphasis=[]
        ),
        ParagraphBlock(
            type="paragraph", text="2026년 11월 기준으로 정리했어요.", align="left", source_ids=[], emphasis=[]
        ),
        SUMMARY_CARD,
    ]
    if finance:
        blocks.append(DisclaimerBlock(type="disclaimer", text="특정 상품의 가입을 권유하지 않습니다."))
    return PostDraft(
        title=f"{keyword} 신청 정리",
        title_candidates=[f"{keyword} 정리", f"{keyword} 신청", f"{keyword} 기간"],
        thumbnail_lines=["근로장려금", "신청 기간 정리"],
        tags=["근로장려금"],
        summary="근로장려금 신청 기간과 금액을 정리했어요.",
        blocks=blocks,
    )


BANNED_DRAFT = _draft("근로장려금은 일하는 가구를 돕는 제도예요. 직접 신청해 보니 최대 330만 원까지 받을 수 있어요.")
PASS = FactCheck(findings=[], number_reviews=[], verdict="pass")
LONG_LINE = "근로장려금은 일하는 가구를 돕는 제도이고 최대 330만 원까지 받을 수 있으며 정기 신청은 5월에 해요."
FINAL_DRAFT = _draft("근로장려금은 일하는 가구를 돕는 제도예요. 국세청 안내로는 최대 330만 원까지 받을 수 있어요.")


def _final(draft: PostDraft, *decisions: tuple[str, str]) -> FinalDraft:
    made = [{"id": item_id, "verdict": verdict, "note": "메모"} for item_id, verdict in decisions]
    return FinalDraft.model_validate({**draft.model_dump(mode="json"), "decisions": made})


def _select(*ids: str, fmt: str = "policy", theme: str | None = None) -> SelectResult:
    return SelectResult.model_validate(
        {
            "selected": [
                {"id": i, "format": fmt, "search_intent": f"{i} 신청 방법", "reason": "r", "theme": theme} for i in ids
            ],
            "rejected": [],
        }
    )


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    return _settings(write_config, tmp_path)


@pytest.fixture
def settings_three_rewrites(write_config: WriteConfig, tmp_path: Path) -> Settings:
    return _settings(write_config, tmp_path, {"max_rewrites = 1": "max_rewrites = 3"})


@pytest.fixture
def settings_two_samples(write_config: WriteConfig, tmp_path: Path) -> Settings:
    return _settings(write_config, tmp_path, {"factcheck_samples = 1": "factcheck_samples = 2"})


def _settings(write_config: WriteConfig, tmp_path: Path, extra: dict[str, str] | None = None) -> Settings:
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
            "length_min = 1500": "length_min = 20",
            "keyword_count_min = 3": "keyword_count_min = 1",
            **(extra or {}),
        }
    )
    loaded = load_settings(config_file, tmp_path / ".env")
    connection = connect(loaded.paths.db_file)
    for keyword, topic, increase in (
        ("근로장려금", "POLICY", 9.0),
        ("자녀장려금", "POLICY", 8.0),
        ("파킹통장", "FINANCE", 3.0),
    ):
        keyword_id = save_keyword(connection, keyword=keyword, topic=topic, exclusion_reason=None, now=NOW.isoformat())
        upsert_snapshot(
            connection, Snapshot(keyword_id, "2026-11-18", "SEED", 100, 200, "높음", 1.1, increase, False, {})
        )
    connection.close()
    return loaded


@pytest.fixture(autouse=True)
def reference_packs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    packs = tmp_path / "packs"
    monkeypatch.setattr(command, "STYLE_PACKS_DIR", packs)
    return packs


@pytest.fixture
def db(settings: Settings) -> Iterator[sqlite3.Connection]:
    opened = connect(settings.paths.db_file)
    yield opened
    opened.close()


def _run(
    settings: Settings,
    caller: FakeCaller,
    *,
    keyword: str | None = None,
    pick: int = 1,
    fmt: Any = None,
    dead: frozenset[str] = frozenset(),
    painter: FakePainter | None = None,
    driver: FakeDriver | None = None,
    rng: random.Random | None = None,
    api: Callable[[httpx.Request], httpx.Response] | None = None,
    photos: FakePhotoMaker | None = None,
) -> WriteOutcome:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404 if str(request.url) in dead else 200)

    def open_driver(_: Settings) -> contextlib.AbstractContextManager[PostDriver]:
        if driver is None:
            raise AssertionError("저장하지 않는 실행에서 브라우저를 열었습니다")
        driver.opened += 1
        return contextlib.nullcontext(driver)

    used_painter = painter or FakePainter()
    return run_write(
        settings,
        WriteRequest(keyword=keyword, pick=pick, fmt=fmt, tone=None, save=driver is not None),
        trigger_type="MANUAL",
        caller_factory=lambda connection, run_id, run_log: caller,
        painter_factory=lambda settings, connection: used_painter,
        photo_factory=lambda *_: photos or FakePhotoMaker(),
        driver_factory=open_driver,
        transport=httpx.MockTransport(respond),
        api_transport=None if api is None else httpx.MockTransport(api),
        now=lambda: NOW,
        rng=rng or random.Random(7),
    )


def _keyword_status(db: sqlite3.Connection, keyword: str) -> tuple[str, str | None]:
    row = db.execute("SELECT STATUS, STATUS_REASON FROM keywords WHERE KEYWORD = ?", (keyword,)).fetchone()
    return row["STATUS"], row["STATUS_REASON"]


def test_clean_draft_is_drafted_and_keyword_is_used(settings: Settings, db: sqlite3.Connection) -> None:
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    assert (outcome.exit_code, post.status, post.rewrites) == (0, "DRAFTED", 0)
    assert caller.steps() == ["SELECT", "RESEARCH", "WRITE", "FACTCHECK"]
    assert all(call[3] == post.post_id and call[2] == post.post_dir / "raw" for call in caller.calls[1:])
    assert _keyword_status(db, "근로장려금") == ("USED", None)
    assert (outcome.run_dir / "select.json").is_file()
    for name in ("research.json", "draft.json", "gate.json"):
        assert (post.post_dir / name).is_file()
    row = db.execute("SELECT STATUS, TITLE, FORMAT FROM posts WHERE ID = ?", (post.post_id,)).fetchone()
    assert tuple(row) == ("DRAFTED", "근로장려금 신청 정리", "POLICY")


def test_draft_missing_the_run_keyword_is_rewritten_with_the_keyword_reason(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [_draft(keyword="자녀장려금")],
            "FACTCHECK": [PASS, PASS],
        }
    )

    outcome = _run(settings, caller, keyword="자녀장려금")

    assert "키워드 「자녀장려금」가 본문에 0번입니다" in caller.prompts("REWRITE")[0]
    assert (outcome.posts[0].status, outcome.posts[0].rewrites) == ("DRAFTED", 1)


HUB_KEYS = "NAVER_CLIENT_ID=hub-id-0001\nNAVER_CLIENT_SECRET=hub-secret-0001\n"


def _blog_search(*items: tuple[str, str]) -> Callable[[httpx.Request], httpx.Response]:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/search/v1/blog":
            raise AssertionError(f"예상하지 못한 요청: {request.url}")
        found = [{"title": title, "bloggerlink": f"https://blog.naver.com/{blog}"} for title, blog in items]
        return httpx.Response(200, json={"items": found})

    return respond


def _gate(outcome: WriteOutcome) -> dict[str, Any]:
    return json.loads((outcome.posts[0].post_dir / "gate.json").read_text(encoding="utf-8"))


def test_title_close_to_a_top_blog_title_is_rewritten_without_sending_that_title(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    (tmp_path / ".env").write_text(HUB_KEYS, encoding="utf-8")
    settings = _settings(write_config, tmp_path)
    renamed = _draft().model_copy(update={"title": "근로장려금 받으려면 먼저 볼 것"})
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [renamed],
            "FACTCHECK": [PASS, PASS],
        }
    )

    outcome = _run(settings, caller, api=_blog_search(("근로장려금 신청 정리 꿀정보", "other_blog")))

    prompt = caller.prompts("REWRITE")[0]
    assert "검색 상위 글 제목과 너무 비슷합니다" in prompt
    assert "꿀정보" not in prompt
    assert (outcome.posts[0].status, outcome.posts[0].rewrites) == ("DRAFTED", 1)
    assert _gate(outcome)["title_search"] == {"compared": 1, "problem": None}


def test_title_of_a_post_written_earlier_in_the_same_run_is_compared(settings: Settings) -> None:
    shared = "장려금 신청 기간 한눈에 보기"
    first = _draft(keyword="근로장려금").model_copy(update={"title": shared})
    second = _draft(keyword="자녀장려금").model_copy(update={"title": shared})
    renamed = _draft(keyword="자녀장려금").model_copy(update={"title": "자녀장려금 받는 조건 먼저 확인"})
    caller = FakeCaller(
        {
            "SELECT": [_select("c1", "c2")],
            "RESEARCH": [_research(), _research()],
            "WRITE": [first, second],
            "REWRITE": [renamed],
            "FACTCHECK": [PASS, PASS, PASS],
        }
    )

    outcome = _run(settings, caller, pick=2)

    assert f"최근 내 글 2026-11-18 「{shared}」" in caller.prompts("REWRITE")[0]
    assert [post.rewrites for post in outcome.posts] == [0, 1]


def test_my_own_blog_posts_in_the_search_are_not_compared(write_config: WriteConfig, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(HUB_KEYS, encoding="utf-8")
    settings = _settings(write_config, tmp_path, {'blog_id = ""': 'blog_id = "my_blog"'})
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller, api=_blog_search(("근로장려금 신청 정리", "my_blog")))

    assert outcome.posts[0].rewrites == 0
    assert _gate(outcome)["title_search"] == {"compared": 0, "problem": None}


def test_without_hub_keys_the_post_is_written_and_the_skipped_search_is_recorded(settings: Settings) -> None:
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller)

    assert outcome.posts[0].status == "DRAFTED"
    assert _gate(outcome)["title_search"] == {"compared": 0, "problem": MISSING_KEYS}


def test_a_blog_search_api_failure_becomes_a_note_for_a_person(write_config: WriteConfig, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(HUB_KEYS, encoding="utf-8")
    settings = _settings(write_config, tmp_path)
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller, api=lambda _: httpx.Response(500, json={"errorMessage": "서버 오류"}))

    post = outcome.posts[0]
    assert post.status == "DRAFTED"
    assert [note for note in post.notes if note.startswith("블로그 검색 실패")] == [
        _gate(outcome)["title_search"]["problem"]
    ]


def test_banned_phrase_triggers_one_rewrite_with_the_reason(settings: Settings, db: sqlite3.Connection) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [BANNED_DRAFT],
            "REWRITE": [_draft()],
            "FACTCHECK": [PASS, PASS],
        }
    )

    outcome = _run(settings, caller)

    rewrite_prompt = caller.prompts("REWRITE")[0]
    assert caller.steps() == ["SELECT", "RESEARCH", "WRITE", "FACTCHECK", "REWRITE", "FACTCHECK"]
    assert "1인칭 경험을 지어낸 표현" in rewrite_prompt
    assert "「신청해 보니」" in rewrite_prompt
    assert "직접 신청해 보니" in rewrite_prompt
    assert (outcome.posts[0].status, outcome.posts[0].rewrites) == ("DRAFTED", 1)
    assert (outcome.posts[0].post_dir / "draft-rewrite-1.json").is_file()


def test_writing_date_as_basis_triggers_one_rewrite_with_the_reason(settings: Settings) -> None:
    checked_today = Fact(
        claim="지급액 안내는 오늘 확인", value=None, unit=None, as_of=NOW.date().isoformat(), source_ids=["s1"]
    )
    dated = _draft("근로장려금은 일하는 가구를 돕는 제도예요. 2026년 11월 18일 기준 최대 330만 원까지 받을 수 있어요.")
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research(facts=[*FACTS, checked_today])],
            "WRITE": [dated],
            "REWRITE": [_draft()],
            "FACTCHECK": [PASS, PASS],
        }
    )

    outcome = _run(settings, caller)

    rewrite_prompt = caller.prompts("REWRITE")[0]
    assert caller.steps() == ["SELECT", "RESEARCH", "WRITE", "FACTCHECK", "REWRITE", "FACTCHECK"]
    assert "쓴 날의 날짜를 기준일로 씀 1건: 「2026년 11월 18일 기준」" in rewrite_prompt
    assert (outcome.posts[0].status, outcome.posts[0].rewrites) == ("DRAFTED", 1)


def test_sentence_copied_from_reference_sample_triggers_rewrite(settings: Settings, reference_packs: Path) -> None:
    directory = samples_dir(reference_packs, "ref1")
    directory.mkdir(parents=True)
    line = SampleLine(text="근로장려금은 일하는 가구를 돕는 제도예요.", align="center", visual_lines=1)
    component = SampleComponent(type="text", classes="se-text", lines=[line], caption=None, sticker=None, links=[])
    sample = Sample(
        blog_id="b",
        log_no="1",
        url="u",
        title=None,
        published_at=None,
        category=None,
        extracted_at="t",
        viewport_width=390,
        font=None,
        components=[component],
    )
    write_sample(directory, sample, "")
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [_draft("일하는 가구를 위한 근로장려금, 최대 330만 원까지 받을 수 있어요.")],
            "FACTCHECK": [PASS, PASS],
        }
    )

    outcome = _run(settings, caller)

    rewrite_prompt = caller.prompts("REWRITE")[0]
    assert "참고 샘플 「ref1/1」" in rewrite_prompt
    assert "「근로장려금은 일하는 가구를 돕는 제도예요.」" in rewrite_prompt
    assert (outcome.posts[0].status, outcome.posts[0].rewrites) == ("DRAFTED", 1)


def test_long_line_is_a_note_not_a_rewrite(settings: Settings) -> None:
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft(LONG_LINE)], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller)

    assert (outcome.posts[0].status, outcome.posts[0].rewrites) == ("DRAFTED", 0)
    assert any(note.startswith("[가독성] 도입부") for note in outcome.posts[0].notes)


def test_must_fix_from_factcheck_triggers_rewrite(settings: Settings) -> None:
    finding = Finding(
        block_index=0, quote="최대 330만 원", kind="overclaim", severity="must_fix", reason="r", fix="기준 밝히기"
    )
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [_draft()],
            "FACTCHECK": [FactCheck(findings=[finding], number_reviews=[], verdict="fail"), PASS],
        }
    )

    outcome = _run(settings, caller)

    assert "[검증 · overclaim] 블록 0" in caller.prompts("REWRITE")[0]
    assert outcome.posts[0].status == "DRAFTED"


def _review_finding(quote: str = "최대 330만 원") -> FactCheck:
    finding = Finding(
        block_index=0, quote=quote, kind="misleading", severity="should_fix", reason="r", fix="기준 밝히기"
    )
    return FactCheck(findings=[finding], number_reviews=[], verdict="pass")


def test_review_item_triggers_one_rewrite_with_readability(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft(LONG_LINE)],
            "REWRITE": [_draft()],
            "FACTCHECK": [_review_finding(), PASS],
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    prompt = caller.prompts("REWRITE")[0]
    assert "[검증 · misleading] 블록 0" in prompt
    assert "[가독성] 도입부" in prompt
    assert (post.status, post.rewrites, post.revised_reviews) == ("DRAFTED", 1, 1)
    assert (post.fixed_findings, post.kept_reviews) == (0, 0)
    assert "FINALIZE" not in caller.steps()


def test_review_items_left_after_the_last_rewrite_are_finalized_by_ai(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [_draft()],
            "FACTCHECK": [_review_finding(), _review_finding("5월 1일부터")],
            "FINALIZE": [_final(FINAL_DRAFT, ("f1", "fixed"))],
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    gate = json.loads((post.post_dir / "gate.json").read_text(encoding="utf-8"))
    finalize_prompt = caller.prompts("FINALIZE")[0]
    assert caller.steps().count("REWRITE") == 1
    assert "이번이 마무리다" not in caller.prompts("REWRITE")[0]
    assert "이번이 마무리다" in finalize_prompt
    assert "[f1 · 검토 항목 · misleading] 블록 0: 「5월 1일부터」" in finalize_prompt
    assert (post.status, post.revised_reviews, post.fixed_findings, post.kept_reviews) == ("DRAFTED", 1, 1, 0)
    assert _package(outcome).blocks[0].text_lines() == FINAL_DRAFT.blocks[0].text_lines()
    assert gate["finalize"]["findings"][0].startswith("[f1 · 검토 항목")
    assert gate["finalize"]["rounds"][0]["decisions"][0]["verdict"] == "fixed"


def test_must_fix_left_after_the_last_rewrite_is_fixed_by_ai_finalize(
    settings: Settings, db: sqlite3.Connection
) -> None:
    must = FactCheck(
        findings=[
            Finding(block_index=0, quote="최대 330만 원", kind="overclaim", severity="must_fix", reason="r", fix="f")
        ],
        number_reviews=[],
        verdict="fail",
    )
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [_draft()],
            "FACTCHECK": [must, must],
            "FINALIZE": [_final(FINAL_DRAFT, ("f1", "fixed"))],
        }
    )

    outcome = _run(settings, caller)

    assert "[f1 · 반드시 고칠 것 · overclaim] 블록 0" in caller.prompts("FINALIZE")[0]
    assert outcome.posts[0].status == "DRAFTED"
    assert _keyword_status(db, "근로장려금")[0] == "USED"


def test_finalized_draft_failing_checks_is_fixed_again_only_for_those_reasons(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [_draft()],
            "FACTCHECK": [_review_finding(), _review_finding()],
            "FINALIZE": [_final(BANNED_DRAFT, ("f1", "fixed")), _final(FINAL_DRAFT)],
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    second = caller.prompts("FINALIZE")[1]
    gate = json.loads((post.post_dir / "gate.json").read_text(encoding="utf-8"))
    assert "1인칭 경험을 지어낸 표현" in second
    assert "[f1 · " not in second
    assert caller.steps().count("FACTCHECK") == 2
    assert (post.status, post.fixed_findings) == ("DRAFTED", 1)
    assert [bool(round_["problems"]) for round_ in gate["finalize"]["rounds"]] == [True, False]


@pytest.mark.parametrize(("passed", "status"), [(True, "DRAFTED"), (False, "SKIPPED")], ids=["passing", "failing"])
def test_finalize_call_failure_keeps_a_passing_draft(settings: Settings, passed: bool, status: str) -> None:
    severity = "should_fix" if passed else "must_fix"
    finding = Finding(block_index=0, quote="최대 330만 원", kind="misleading", severity=severity, reason="r", fix="f")
    left = FactCheck(findings=[finding], number_reviews=[], verdict="pass" if passed else "fail")
    failure = AgentStepError("FINALIZE", FailureKind.OTHER, "응답이 스키마와 맞지 않습니다")
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [_draft()],
            "FACTCHECK": [left, left],
            "FINALIZE": [failure] * 3,
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    assert post.status == status
    if passed:
        assert _package(outcome).blocks[0].text_lines() == _draft().blocks[0].text_lines()
        assert any("AI 마무리 호출 실패" in note for note in post.notes)


def test_number_dismissed_before_finalize_stays_dismissed(settings: Settings) -> None:
    draft = _draft("근로장려금은 24시간 언제든 신청할 수 있어요. 최대 330만 원까지 받을 수 있어요.")
    finding = Finding(block_index=0, quote="언제든", kind="misleading", severity="should_fix", reason="r", fix="f")
    idiom = NumberReview.model_validate({"id": "n1", "verdict": "idiom", "note": "메모"})
    review = FactCheck(findings=[finding], number_reviews=[idiom], verdict="pass")
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [draft],
            "REWRITE": [draft],
            "FACTCHECK": [review, review],
            "FINALIZE": [_final(draft, ("f1", "kept"))],
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    assert caller.steps().count("FINALIZE") == 1
    assert (post.status, post.kept_reviews) == ("DRAFTED", 1)


def test_review_rewrite_that_fails_checks_goes_back_to_the_earlier_draft_and_finalizes(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [BANNED_DRAFT],
            "FACTCHECK": [_review_finding(), PASS],
            "FINALIZE": [_final(FINAL_DRAFT, ("f1", "fixed"))],
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    gate = json.loads((post.post_dir / "gate.json").read_text(encoding="utf-8"))
    assert (post.status, post.rewrites) == ("DRAFTED", 1)
    assert "직접 신청해 보니" not in caller.prompts("FINALIZE")[0]
    assert gate["finalize"]["from_earlier_draft"] is True
    assert _package(outcome).blocks[0].text_lines() == FINAL_DRAFT.blocks[0].text_lines()
    assert not any("앞 원고" in note for note in post.notes)


def test_failed_check_rewrite_also_carries_review_items(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [BANNED_DRAFT],
            "REWRITE": [_draft()],
            "FACTCHECK": [_review_finding(), _review_finding("5월 1일부터")],
            "FINALIZE": [_final(_draft(), ("f1", "kept"))],
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    prompt = caller.prompts("REWRITE")[0]
    assert "직접 신청해 보니" in prompt
    assert "[검증 · misleading] 블록 0" in prompt
    assert caller.steps().count("REWRITE") == 1
    assert (post.status, post.kept_reviews) == ("DRAFTED", 1)


@pytest.mark.parametrize(
    ("factchecks", "rewrites", "finalized"),
    [(4, 3, True), (1, 1, False)],
    ids=["never_clean", "clean_after_first"],
)
def test_reviews_are_rewritten_until_clean_up_to_three_times(
    settings_three_rewrites: Settings, factchecks: int, rewrites: int, finalized: bool
) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [_draft()] * rewrites,
            "FACTCHECK": [*([_review_finding()] * factchecks), PASS],
            "FINALIZE": [_final(_draft(), ("f1", "fixed"))] if finalized else [],
        }
    )

    outcome = _run(settings_three_rewrites, caller)

    post = outcome.posts[0]
    assert not any("이번이 마무리다" in prompt for prompt in caller.prompts("REWRITE"))
    assert caller.steps().count("FINALIZE") == int(finalized)
    assert (post.status, post.rewrites, post.revised_reviews) == ("DRAFTED", rewrites, rewrites)


def test_still_failing_after_the_last_finalize_is_gate_failed_and_keyword_skipped(
    settings: Settings, db: sqlite3.Connection
) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [BANNED_DRAFT],
            "REWRITE": [BANNED_DRAFT],
            "FACTCHECK": [PASS, PASS],
            "FINALIZE": [_final(BANNED_DRAFT), _final(BANNED_DRAFT)],
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    status, reason = _keyword_status(db, "근로장려금")
    assert (post.status, post.failure, outcome.exit_code) == ("GATE_FAILED", FailureKind.QUALITY, 1)
    assert status == "SKIPPED" and reason is not None
    gate = json.loads((post.post_dir / "gate.json").read_text(encoding="utf-8"))
    assert [round_["passed"] for round_ in gate["rounds"]] == [False, False]
    assert len(gate["finalize"]["rounds"]) == 2


def test_two_factchecks_per_round_are_merged(settings_two_samples: Settings) -> None:
    must = FactCheck(
        findings=[
            Finding(block_index=0, quote="최대 330만 원", kind="overclaim", severity="must_fix", reason="r", fix="f")
        ],
        number_reviews=[],
        verdict="fail",
    )
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "REWRITE": [_draft()],
            "FACTCHECK": [PASS, must, PASS, PASS],
        }
    )

    outcome = _run(settings_two_samples, caller)

    post = outcome.posts[0]
    gate = json.loads((post.post_dir / "gate.json").read_text(encoding="utf-8"))
    assert caller.steps().count("FACTCHECK") == 4
    assert "[검증 · overclaim] 블록 0" in caller.prompts("REWRITE")[0]
    assert (post.status, post.rewrites) == ("DRAFTED", 1)
    assert len(gate["rounds"][0]["factchecks"]) == 2


def test_one_failed_factcheck_is_covered_by_the_other(settings_two_samples: Settings) -> None:
    failure = AgentStepError("FACTCHECK", FailureKind.OTHER, "응답이 스키마와 맞지 않습니다")
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "FACTCHECK": [failure, failure, failure, PASS],
        }
    )

    outcome = _run(settings_two_samples, caller)

    post = outcome.posts[0]
    gate = json.loads((post.post_dir / "gate.json").read_text(encoding="utf-8"))
    assert post.status == "DRAFTED"
    assert not any("AI 검증 실패" in note for note in post.notes)
    assert (len(gate["rounds"][0]["factcheck_errors"]), len(gate["rounds"][0]["factchecks"])) == (1, 1)


def test_limit_stops_the_remaining_posts_and_keeps_keyword_new(settings: Settings, db: sqlite3.Connection) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1", "c2")],
            "RESEARCH": [AgentStepError("RESEARCH", FailureKind.LIMIT, "You've hit your session limit")],
        }
    )

    outcome = _run(settings, caller, pick=2)

    assert [(post.status, post.failure) for post in outcome.posts] == [("SKIPPED", FailureKind.LIMIT)]
    assert outcome.not_started == ["자녀장려금"]
    assert _keyword_status(db, "근로장려금")[0] == "NEW"
    assert _keyword_status(db, "자녀장려금")[0] == "NEW"
    assert outcome.exit_code == 1


def test_written_posts_are_saved_after_writing_even_when_writing_stopped(
    settings: Settings, db: sqlite3.Connection
) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1", "c2")],
            "RESEARCH": [_research(), AgentStepError("RESEARCH", FailureKind.LIMIT, "You've hit your session limit")],
            "WRITE": [_draft()],
            "FACTCHECK": [PASS],
        }
    )
    driver = FakeDriver(caller)

    outcome = _run(settings, caller, pick=2, driver=driver)

    assert driver.opened == 1
    assert driver.saved == [("근로장려금 신청 정리", len(caller.calls))]
    assert outcome.saves is not None
    assert [saved.result for saved in outcome.saves.outcomes] == ["SAVED"]
    status = db.execute("SELECT STATUS FROM posts WHERE ID = ?", (outcome.posts[0].post_id,)).fetchone()[0]
    assert status == "SAVED"
    assert outcome.exit_code == 1


def test_save_failure_fails_the_run(settings: Settings, db: sqlite3.Connection) -> None:
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller, driver=FakeDriver(caller, fail=True))

    assert outcome.saves is not None
    assert [saved.result for saved in outcome.saves.outcomes] == ["FAILED"]
    status = db.execute("SELECT STATUS FROM posts WHERE ID = ?", (outcome.posts[0].post_id,)).fetchone()[0]
    assert status == "SAVE_FAILED"
    assert outcome.exit_code == 1


def test_no_save_does_not_open_the_browser(settings: Settings) -> None:
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller)

    assert outcome.saves is None
    assert outcome.exit_code == 0


def test_other_failure_is_retried_up_to_the_setting(settings: Settings) -> None:
    other = AgentStepError("RESEARCH", FailureKind.OTHER, "응답이 스키마와 맞지 않습니다")
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [other, other, _research()],
            "WRITE": [_draft()],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(settings, caller)

    assert caller.steps().count("RESEARCH") == 3
    assert outcome.posts[0].status == "DRAFTED"


def test_budget_failure_is_not_retried_and_skips_keyword(settings: Settings, db: sqlite3.Connection) -> None:
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [AgentStepError("RESEARCH", FailureKind.BUDGET, "budget")]}
    )

    outcome = _run(settings, caller)

    assert caller.steps().count("RESEARCH") == 1
    assert (outcome.posts[0].status, outcome.posts[0].failure) == ("SKIPPED", FailureKind.BUDGET)
    assert _keyword_status(db, "근로장려금")[0] == "SKIPPED"


def test_research_gate_failure_reruns_research_with_the_reasons(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research(queries=["근로장려금"]), _research()],
            "WRITE": [_draft()],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(settings, caller)

    second = caller.prompts("RESEARCH")[1]
    assert "다시 하는 리서치" in second
    assert "서로 다른 검색어가 1개" in second
    assert outcome.posts[0].status == "DRAFTED"


def test_dead_source_is_dropped_before_writing(settings: Settings) -> None:
    dead_url = "https://www.nts.go.kr/gone"
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research(sources=[*SOURCES, _source("s4", dead_url)])],
            "WRITE": [_draft()],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(settings, caller, dead=frozenset({dead_url}))

    post_dir = outcome.posts[0].post_dir
    research = json.loads((post_dir / "research.json").read_text(encoding="utf-8"))
    gate = json.loads((post_dir / "gate.json").read_text(encoding="utf-8"))
    assert [source["id"] for source in research["sources"]] == ["s1", "s2", "s3"]
    assert dead_url not in caller.prompts("WRITE")[0]
    assert "s4" in gate["research"][0]["dropped"][0]


@pytest.mark.parametrize("verdict", ["idiom", "unsupported"])
def test_flagged_number_goes_to_factcheck_and_only_idiom_passes(settings: Settings, verdict: str) -> None:
    draft = _draft("근로장려금은 24시간 언제든 신청할 수 있어요. 최대 330만 원까지 받을 수 있어요.")
    review = FactCheck(
        findings=[],
        number_reviews=[NumberReview.model_validate({"id": "n1", "verdict": verdict, "note": "메모"})],
        verdict="pass",
    )
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [draft],
            "REWRITE": [draft],
            "FACTCHECK": [review, review],
            "FINALIZE": [_final(_draft())],
        }
    )

    outcome = _run(settings, caller)

    assert '"id": "n1"' in caller.prompts("FACTCHECK")[0]
    assert '"text": "24"' in caller.prompts("FACTCHECK")[0]
    assert outcome.posts[0].status == "DRAFTED"
    gate = json.loads((outcome.posts[0].post_dir / "gate.json").read_text(encoding="utf-8"))
    assert bool(gate["rounds"][-1]["dismissed_numbers"]) is (verdict == "idiom")
    finalize_prompts = caller.prompts("FINALIZE")
    assert len(finalize_prompts) == (verdict == "unsupported")
    assert all("없는 숫자 「24」" in prompt for prompt in finalize_prompts)


def test_manual_keyword_new_to_db_is_added_with_the_fixed_format(settings: Settings, db: sqlite3.Connection) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1", fmt="economy")],
            "RESEARCH": [_research()],
            "WRITE": [_draft(finance=True, keyword="청년도약계좌")],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(settings, caller, keyword="청년도약계좌", fmt="finance")

    row = db.execute("SELECT TOPIC, STATUS FROM keywords WHERE KEYWORD = '청년도약계좌'").fetchone()
    assert "`finance` 로 정해져 있다" in caller.prompts("SELECT")[0]
    assert tuple(row) == ("FINANCE", "USED")
    assert outcome.posts[0].format == "finance"
    assert outcome.exit_code == 0


def _collecting_only(settings: Settings, *topics: Topic) -> Settings:
    return settings.model_copy(update={"collector": settings.collector.model_copy(update={"topics": topics})})


def test_collected_candidate_gets_only_a_collected_format(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1", fmt="economy")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(_collecting_only(settings, "policy"), caller)

    prompt = caller.prompts("SELECT")[0]
    assert "- policy:" in prompt and "- economy:" not in prompt
    assert outcome.posts[0].format == "policy"
    assert any("economy" in problem for problem in outcome.select_problems)


def test_manual_keyword_may_take_any_format(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1", fmt="economy")],
            "RESEARCH": [_research()],
            "WRITE": [_draft(keyword="청년도약계좌")],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(_collecting_only(settings, "policy"), caller, keyword="청년도약계좌")

    assert "- economy:" in caller.prompts("SELECT")[0]
    assert outcome.posts[0].format == "economy"


def test_manual_keyword_rejected_by_select_is_reported(settings: Settings, db: sqlite3.Connection) -> None:
    rejected = SelectResult.model_validate(
        {"selected": [], "rejected": [{"id": "c1", "reason": "policy", "note": "개별 종목"}]}
    )
    caller = FakeCaller({"SELECT": [rejected]})

    outcome = _run(settings, caller, keyword="삼성전자주가")

    assert outcome.posts == []
    assert outcome.error is not None and "policy — 개별 종목" in outcome.error
    assert outcome.exit_code == 1
    assert db.execute("SELECT COUNT(*) FROM keywords WHERE KEYWORD = '삼성전자주가'").fetchone()[0] == 0


def test_no_candidates_tells_to_collect_first(settings: Settings, db: sqlite3.Connection) -> None:
    db.execute("UPDATE keywords SET STATUS = 'USED'")
    caller = FakeCaller({})

    outcome = _run(settings, caller)

    assert caller.calls == []
    assert outcome.error is not None and "blog collect" in outcome.error


def test_run_row_and_log_are_finished(settings: Settings, db: sqlite3.Connection) -> None:
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller)

    row = db.execute("SELECT COMMAND, EXIT_CODE, FINISHED_AT, SUMMARY_JSON FROM runs").fetchone()
    log_lines = (outcome.run_dir / "run.jsonl").read_text(encoding="utf-8").splitlines()
    assert (row["COMMAND"], row["EXIT_CODE"]) == ("WRITE", 0)
    assert row["FINISHED_AT"] is not None
    assert len(json.loads(row["SUMMARY_JSON"])["posts"]) == 1
    assert json.loads(log_lines[-1])["event"] == "finish"


GOOD_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><rect width="10" height="10"/></svg>'
BAD_SVG = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def _with_image(kind: str, spec: str) -> PostDraft:
    draft = _draft()
    image = ImageBlock.model_validate(
        {"type": "image", "kind": kind, "spec": spec, "alt": "작성 쪽 설명", "caption": None}
    )
    return draft.model_copy(update={"blocks": [draft.blocks[0], image, *draft.blocks[1:]]})


def _package(outcome: WriteOutcome) -> PostPackage:
    return PostPackage.model_validate_json((outcome.posts[0].post_dir / "post.json").read_text(encoding="utf-8"))


def test_drafted_post_has_package_title_card_and_summary_card(settings: Settings) -> None:
    painter = FakePainter()
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller, painter=painter)

    package = _package(outcome)
    assert [source.id for source in package.sources] == ["s1", "s2"]
    assert package.images == {"title_card": "images/title-card.png", "4": "images/block-4-summary.png"}
    assert (package.format, package.search_intent, package.tone) == ("policy", "c1 신청 방법", settings.style.tone)
    assert package.variation
    assert package.thumbnail_lines == ["근로장려금", "신청 기간 정리"]
    assert painter.drawn == [
        ("title_card:근로장려금 / 신청 기간 정리:정책 · 지원금 · 세금:2026년 11월 기준", "title-card.png"),
        ("card:summary:한눈에 정리 / 최대 330만 원 / 5월 1일 ~ 31일 신청", "block-4-summary.png"),
    ]
    assert not (outcome.posts[0].post_dir / "preview.html").exists()
    assert painter.closed


AVOID_FOUR = {"title_card_avoid_recent_count = 3": "title_card_avoid_recent_count = 4"}


class FirstChoice(random.Random):
    def choice(self, seq: Any) -> Any:
        return seq[0]


def _clean_posts(*keywords: str) -> FakeCaller:
    return FakeCaller(
        {
            "SELECT": [_select(*(f"c{number}" for number in range(1, len(keywords) + 1)))],
            "RESEARCH": [_research() for _ in keywords],
            "WRITE": [_draft(keyword=keyword) for keyword in keywords],
            "FACTCHECK": [PASS for _ in keywords],
        }
    )


RELAX_REPEATS = {
    "similarity_max = 0.30": "similarity_max = 1.0",
    "title_similarity_max = 0.40": "title_similarity_max = 1.0",
}


def test_posts_in_one_run_get_different_title_card_backgrounds_recorded_in_their_packages(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path, AVOID_FOUR)
    painter = FakePainter()

    outcome = _run(settings, _clean_posts("근로장려금", "자녀장려금"), pick=2, painter=painter, rng=FirstChoice())

    packages = [
        PostPackage.model_validate_json((post.post_dir / "post.json").read_text(encoding="utf-8"))
        for post in outcome.posts
    ]
    assert [package.title_card_palette for package in packages] == painter.palettes
    assert len({palette.background for palette in painter.palettes}) == 2


def test_next_run_avoids_title_card_backgrounds_read_from_earlier_packages(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(write_config, tmp_path, {**AVOID_FOUR, **RELAX_REPEATS})
    earlier, later = FakePainter(), FakePainter()
    _run(settings, _clean_posts("근로장려금", "자녀장려금"), pick=2, painter=earlier, rng=FirstChoice())

    outcome = _run(settings, _clean_posts("청년도약계좌"), keyword="청년도약계좌", painter=later, rng=FirstChoice())

    assert outcome.posts[0].status == "DRAFTED"
    assert later.palettes[0].background not in {palette.background for palette in earlier.palettes}


def test_the_earlier_post_of_the_same_run_counts_before_posts_of_earlier_runs(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    settings = _settings(
        write_config,
        tmp_path,
        {"title_card_avoid_recent_count = 3": "title_card_avoid_recent_count = 1", **RELAX_REPEATS},
    )
    later = FakePainter()
    _run(settings, _clean_posts("근로장려금"), painter=FakePainter(), rng=FirstChoice())

    _run(settings, _clean_posts("자녀장려금", "파킹통장"), pick=2, painter=later, rng=FirstChoice())

    assert len(later.palettes) == 2
    assert later.palettes[1].background != later.palettes[0].background


def test_emphasis_is_kept_in_package_and_dropped_ones_are_recorded(settings: Settings) -> None:
    draft = _draft()
    blocks = list(draft.blocks)
    blocks[0] = blocks[0].model_copy(update={"emphasis": [Emphasis(text="330만 원", style="bold")]})
    blocks[2] = blocks[2].model_copy(update={"emphasis": [Emphasis(text="6월 30일", style="accent")]})
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [draft.model_copy(update={"blocks": blocks})],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    package = _package(outcome)
    gate = json.loads((post.post_dir / "gate.json").read_text(encoding="utf-8"))
    first, third = package.blocks[0], package.blocks[2]
    assert (post.status, post.rewrites) == ("DRAFTED", 0)
    assert isinstance(first, ParagraphBlock) and first.emphasis == [Emphasis(text="330만 원", style="bold")]
    assert isinstance(third, ParagraphBlock) and third.emphasis == []
    assert len(gate["emphasis_dropped"]) == 1


def test_illustration_is_drawn_with_its_own_alt(settings: Settings) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_with_image("illustration", "신청 절차 3단계")],
            "FACTCHECK": [PASS],
            "ILLUSTRATION": [Illustration(svg=GOOD_SVG, alt="신청 3단계 그림")],
        }
    )

    outcome = _run(settings, caller)

    package = _package(outcome)
    block = package.blocks[1]
    assert caller.steps().count("ILLUSTRATION") == 1
    assert package.images["1"] == "images/block-1-illustration.png"
    assert isinstance(block, ImageBlock) and block.alt == "신청 3단계 그림"
    assert (outcome.posts[0].post_dir / "images" / "block-1-illustration.svg").is_file()


@pytest.mark.parametrize(
    ("responses", "reason"),
    [
        ([Illustration(svg=BAD_SVG, alt="a")], "SVG 검사 실패"),
        ([AgentStepError("ILLUSTRATION", FailureKind.OTHER, "x")] * 3, "일러스트 호출 실패(other)"),
    ],
    ids=["unsafe_svg", "call_failed"],
)
def test_failed_illustration_block_is_omitted_and_reported(
    settings: Settings, responses: list[Response], reason: str
) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_with_image("illustration", "그림")],
            "FACTCHECK": [PASS],
            "ILLUSTRATION": list(responses),
        }
    )

    outcome = _run(settings, caller)

    post_dir = outcome.posts[0].post_dir
    package = _package(outcome)
    gate = json.loads((post_dir / "gate.json").read_text(encoding="utf-8"))
    assert outcome.posts[0].status == "DRAFTED"
    assert len(package.blocks) == len(_draft().blocks)
    assert not any(isinstance(block, ImageBlock) and block.kind == "illustration" for block in package.blocks)
    assert reason in gate["omitted"][0]


def test_chart_uses_collected_series(settings: Settings, db: sqlite3.Connection) -> None:
    upsert_points(
        db, "base_rate", [("202608", 3.0, "연%"), ("202609", 3.0, "연%"), ("202610", 3.0, "연%")], NOW.isoformat()
    )
    painter = FakePainter()
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [_with_image("chart", "base_rate")],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(settings, caller, painter=painter)

    assert '"series_id": "base_rate"' in caller.prompts("WRITE")[0]
    assert ("chart:base_rate", "block-1-chart.png") in painter.drawn
    assert _package(outcome).images["1"] == "images/block-1-chart.png"


def test_gate_failed_post_has_no_package(settings: Settings) -> None:
    painter = FakePainter()
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [BANNED_DRAFT],
            "REWRITE": [BANNED_DRAFT],
            "FACTCHECK": [PASS, PASS],
            "FINALIZE": [_final(BANNED_DRAFT), _final(BANNED_DRAFT)],
        }
    )

    outcome = _run(settings, caller, painter=painter)

    post_dir = outcome.posts[0].post_dir
    assert outcome.posts[0].status == "GATE_FAILED"
    assert not (post_dir / "post.json").exists()
    assert painter.drawn == []


SCENE = "a smiling Korean woman in her thirties opening a small gift box at a wooden kitchen table."


def _photo(tag: bytes = b"one", seed: int = 1) -> Photo:
    return Photo(data=b"\xff\xd8\xff" + tag, suffix=".jpg", account="a@example.com", neurons=2250.0, seed=seed)


def _verdict(*codes: str) -> PhotoCheck:
    problems = [PhotoProblem.model_validate({"code": code, "detail": "보임"}) for code in codes]
    return PhotoCheck(verdict="redo" if codes else "pass", problems=problems)


def _photo_caller(*checks: Response, draft: PostDraft | None = None) -> FakeCaller:
    return FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [draft or _with_image("photo", SCENE)],
            "FACTCHECK": [PASS],
            "PHOTO_CHECK": list(checks),
        }
    )


def test_photo_is_made_from_the_scene_checked_with_the_image_and_saved_under_its_block_number(
    settings: Settings,
) -> None:
    caller = _photo_caller(_verdict())
    photos = FakePhotoMaker([_photo(b"made")])

    outcome = _run(settings, caller, photos=photos)

    package = _package(outcome)
    post_dir = outcome.posts[0].post_dir
    assert package.images["1"] == "images/block-1-photo.jpg"
    assert (post_dir / "images" / "block-1-photo.jpg").read_bytes() == b"\xff\xd8\xffmade"
    assert photos.made[0][0].startswith(f"A candid documentary-style photograph of {SCENE} Shot on a 35mm lens")
    assert caller.images == [("PHOTO_CHECK", (post_dir / "images" / "photo-1-1.jpg",))]
    assert not [note for note in outcome.posts[0].notes if "생성 사진" in note]


def test_photo_that_fails_the_check_is_made_again_with_a_new_seed_and_the_passing_one_is_used(
    settings: Settings,
) -> None:
    caller = _photo_caller(_verdict("text"), _verdict())
    photos = FakePhotoMaker([_photo(b"first"), _photo(b"second")])

    outcome = _run(settings, caller, photos=photos)

    post_dir = outcome.posts[0].post_dir
    assert (post_dir / "images" / "block-1-photo.jpg").read_bytes() == b"\xff\xd8\xffsecond"
    assert photos.made[0][1] != photos.made[1][1]
    assert [len(entry["attempts"]) for entry in _gate(outcome)["photos"]] == [2]


def test_photo_failing_every_check_is_omitted_and_reported_where_it_was(settings: Settings) -> None:
    caller = _photo_caller(_verdict("text"), _verdict("text", "food"), _verdict("text"))
    photos = FakePhotoMaker([_photo(b"1"), _photo(b"2"), _photo(b"3")])

    outcome = _run(settings, caller, photos=photos)

    package = _package(outcome)
    assert outcome.posts[0].status == "DRAFTED"
    assert not any(isinstance(block, ImageBlock) and block.kind == "photo" for block in package.blocks)
    assert "생성 사진 1장 뺌(도입부) — 확인을 3번 통과하지 못함(글자 · 로고 · 음식 생김새)" in outcome.posts[0].notes
    assert _gate(outcome)["omitted"] == [
        "블록 1(image) 뺌 — 생성 사진 확인을 3번 통과하지 못함(글자 · 로고 · 음식 생김새)"
    ]


def test_photo_error_that_stops_the_run_omits_the_later_photos_without_trying_them(settings: Settings) -> None:
    draft = _with_image("photo", SCENE)
    second = draft.blocks[1].model_copy()
    blocks = [*draft.blocks[:4], second, *draft.blocks[4:]]
    caller = _photo_caller(draft=draft.model_copy(update={"blocks": blocks}))
    photos = FakePhotoMaker([PhotoError("오늘 쓸 수 있는 Cloudflare 계정이 없습니다", stops_run=True)])

    outcome = _run(settings, caller, photos=photos)

    package = _package(outcome)
    notes = [note for note in outcome.posts[0].notes if note.startswith("생성 사진")]
    assert len(photos.made) == 1
    assert not any(isinstance(block, ImageBlock) and block.kind == "photo" for block in package.blocks)
    assert len(notes) == 2
    assert all("오늘 쓸 수 있는 Cloudflare 계정이 없습니다" in note for note in notes)
    assert [note.split(") — ", 1)[1] for note in notes] == [
        "만들지 못함 — 오늘 쓸 수 있는 Cloudflare 계정이 없습니다"
    ] * 2


def test_a_post_skipped_after_a_photo_was_dropped_carries_no_photo_note(settings: Settings) -> None:
    draft = _with_image("photo", SCENE)
    blocks = [*draft.blocks[:4], draft.blocks[1].model_copy(), *draft.blocks[4:]]
    limit = AgentStepError("PHOTO_CHECK", FailureKind.LIMIT, "5-hour limit")
    caller = _photo_caller(*[_verdict("text")] * 3, limit, draft=draft.model_copy(update={"blocks": blocks}))
    photos = FakePhotoMaker([_photo(b"1"), _photo(b"2"), _photo(b"3"), _photo(b"4")])

    outcome = _run(settings, caller, photos=photos)

    assert outcome.posts[0].status == "SKIPPED"
    assert not [note for note in outcome.posts[0].notes if note.startswith("생성 사진")]


def test_photo_whose_check_cannot_run_is_kept_and_a_human_is_asked_to_look(settings: Settings) -> None:
    caller = _photo_caller(*[AgentStepError("PHOTO_CHECK", FailureKind.OTHER, "x")] * 3)
    photos = FakePhotoMaker([_photo(b"kept")])

    outcome = _run(settings, caller, photos=photos)

    assert _package(outcome).images["1"] == "images/block-1-photo.jpg"
    assert "생성 사진 1장은 확인하지 못했습니다(도입부) — 발행 전에 보세요" in outcome.posts[0].notes


def _first_post(settings: Settings) -> Path:
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )
    return _run(settings, caller).posts[0].post_dir


def _rewrite(
    settings: Settings, source: RewriteSource, caller: FakeCaller, *, keep_draft: bool = False
) -> WriteOutcome:
    return run_rewrite(
        settings,
        source,
        tone=None,
        save=False,
        keep_draft=keep_draft,
        caller_factory=lambda connection, run_id, run_log: caller,
        painter_factory=lambda settings, connection: FakePainter(),
        transport=httpx.MockTransport(lambda request: httpx.Response(200)),
        now=lambda: NOW,
        rng=random.Random(7),
    )


def test_rewrite_replays_select_and_research_and_leaves_out_the_original(settings: Settings) -> None:
    source = load_rewrite_source(_first_post(settings), settings.paths.runs_dir)
    caller = FakeCaller({"WRITE": [_draft()], "FACTCHECK": [PASS]})

    outcome = _rewrite(settings, source, caller)

    post = outcome.posts[0]
    assert caller.steps() == ["WRITE", "FACTCHECK"]
    assert (post.status, post.rewrites) == ("DRAFTED", 0)
    assert (post.keyword, _package(outcome).search_intent) == ("근로장려금", "c1 신청 방법")


def test_keep_draft_starts_from_the_saved_draft(settings: Settings) -> None:
    first = _first_post(settings)
    source = load_rewrite_source(first, settings.paths.runs_dir)
    caller = FakeCaller({"FACTCHECK": [PASS]})

    outcome = _rewrite(settings, source, caller, keep_draft=True)

    original = PostPackage.model_validate_json((first / "post.json").read_text(encoding="utf-8"))
    assert caller.steps() == ["FACTCHECK"]
    assert [block.text_lines() for block in _package(outcome).blocks] == [
        block.text_lines() for block in original.blocks
    ]


def _drama_post(settings: Settings) -> WriteOutcome:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1", fmt="release", theme="드라마")],
            "RESEARCH": [_research()],
            "WRITE": [_draft()],
            "FACTCHECK": [PASS],
        }
    )
    return _run(settings, caller, keyword="근로장려금")


def test_the_theme_the_selection_chose_is_written_into_the_package(settings: Settings) -> None:
    outcome = _drama_post(settings)

    package = _package(outcome)
    assert (package.format, package.theme) == ("release", "드라마")


def test_rewrite_keeps_the_theme_of_the_saved_package(settings: Settings) -> None:
    source = load_rewrite_source(_drama_post(settings).posts[0].post_dir, settings.paths.runs_dir)
    caller = FakeCaller({"WRITE": [_draft()], "FACTCHECK": [PASS]})

    outcome = _rewrite(settings, source, caller)

    assert (_package(outcome).theme, outcome.select_problems) == ("드라마", [])


def test_rewrite_of_a_package_from_before_themes_keeps_the_category_default(settings: Settings) -> None:
    post_dir = _drama_post(settings).posts[0].post_dir
    stored = json.loads((post_dir / "post.json").read_text(encoding="utf-8"))
    del stored["theme"]
    (post_dir / "post.json").write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
    source = load_rewrite_source(post_dir, settings.paths.runs_dir)
    caller = FakeCaller({"WRITE": [_draft()], "FACTCHECK": [PASS]})

    outcome = _rewrite(settings, source, caller)

    assert (_package(outcome).theme, outcome.select_problems) == (None, [])


def test_rewrite_needs_the_saved_research(settings: Settings) -> None:
    post_dir = _first_post(settings)
    (post_dir / "research.json").unlink()

    with pytest.raises(RewriteSourceError, match="research.json"):
        load_rewrite_source(post_dir, settings.paths.runs_dir)


LIMIT_ERROR = AgentStepError("FACTCHECK", FailureKind.LIMIT, "You've hit your session limit")


def _stopped_post(settings: Settings, responses: dict[str, list[Response]]) -> Path:
    outcome = _run(settings, FakeCaller({"SELECT": [_select("c1")], "RESEARCH": [_research()], **responses}))
    post = outcome.posts[0]
    assert (post.status, post.failure) == ("SKIPPED", FailureKind.LIMIT)
    assert not (post.post_dir / "post.json").exists()
    return post.post_dir


def test_rewrite_of_a_post_stopped_before_assembly_takes_the_topic_from_the_run_selection(settings: Settings) -> None:
    source = load_rewrite_source(
        _stopped_post(settings, {"WRITE": [_draft()], "FACTCHECK": [LIMIT_ERROR]}), settings.paths.runs_dir
    )
    caller = FakeCaller({"WRITE": [_draft()], "FACTCHECK": [PASS]})

    outcome = _rewrite(settings, source, caller)

    post = outcome.posts[0]
    assert caller.steps() == ["WRITE", "FACTCHECK"]
    assert post.status == "DRAFTED"
    assert (post.keyword, _package(outcome).search_intent) == ("근로장려금", "c1 신청 방법")


def test_keep_draft_of_a_stopped_post_starts_from_its_last_draft(settings: Settings) -> None:
    post_dir = _stopped_post(
        settings, {"WRITE": [BANNED_DRAFT], "FACTCHECK": [PASS, LIMIT_ERROR], "REWRITE": [_draft()]}
    )
    source = load_rewrite_source(post_dir, settings.paths.runs_dir)
    caller = FakeCaller({"FACTCHECK": [PASS]})

    outcome = _rewrite(settings, source, caller, keep_draft=True)

    assert caller.steps() == ["FACTCHECK"]
    assert [block.text_lines() for block in _package(outcome).blocks] == [
        block.text_lines() for block in _draft().blocks
    ]


def test_rewrite_of_a_stopped_post_refuses_a_folder_that_does_not_match_the_selection(settings: Settings) -> None:
    post_dir = _stopped_post(settings, {"WRITE": [_draft()], "FACTCHECK": [LIMIT_ERROR]})
    renamed = post_dir.rename(post_dir.with_name("post-01-k999"))

    with pytest.raises(RewriteSourceError, match="select.json"):
        load_rewrite_source(renamed, settings.paths.runs_dir)


def test_keep_draft_needs_a_draft(settings: Settings) -> None:
    source = load_rewrite_source(
        _stopped_post(settings, {"WRITE": [AgentStepError("WRITE", FailureKind.LIMIT, "limit")]}),
        settings.paths.runs_dir,
    )
    caller = FakeCaller({})

    with pytest.raises(RewriteSourceError, match="원고"):
        _rewrite(settings, source, caller, keep_draft=True)

    assert caller.steps() == []


@pytest.mark.parametrize(
    ("stop_step", "expected"),
    [("RESEARCH", None), ("WRITE", "research"), ("FACTCHECK", "draft")],
)
def test_stopped_post_tells_what_is_left_to_resume_from(
    settings: Settings, stop_step: str, expected: str | None
) -> None:
    responses: dict[str, list[Response]] = {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()]}
    responses[stop_step] = [AgentStepError(stop_step, FailureKind.LIMIT, "You've hit your session limit")]

    outcome = _run(settings, FakeCaller(responses))

    post = outcome.posts[0]
    assert (post.failure, post.resume_from) == (FailureKind.LIMIT, expected)


def _with_summary(*lines: str) -> PostDraft:
    draft = _draft()
    card = SUMMARY_CARD.model_copy(update={"spec": "\n".join(lines)})
    return draft.model_copy(update={"blocks": [card if block is SUMMARY_CARD else block for block in draft.blocks]})


@pytest.mark.parametrize(
    ("first", "phrase"),
    [
        (_with_summary("한눈에 정리", "직접 신청해 보니 쉬움", "최대 330만 원"), "직접 신청해 보니"),
        (_draft().model_copy(update={"blocks": _draft().blocks[:-1]}), "요약 카드(image kind summary)가 0개"),
        (_with_summary("한눈에 정리", "최대 330만 원", "8월 말 지급"), "본문 글에 없습니다"),
    ],
    ids=["banned_phrase_in_card", "no_summary_card", "card_number_not_in_body"],
)
def test_card_problems_trigger_a_rewrite(settings: Settings, first: PostDraft, phrase: str) -> None:
    caller = FakeCaller(
        {
            "SELECT": [_select("c1")],
            "RESEARCH": [_research()],
            "WRITE": [first],
            "REWRITE": [_draft()],
            "FACTCHECK": [PASS, PASS],
        }
    )

    outcome = _run(settings, caller)

    assert caller.steps() == ["SELECT", "RESEARCH", "WRITE", "FACTCHECK", "REWRITE", "FACTCHECK"]
    assert phrase in caller.prompts("REWRITE")[0]
    assert (outcome.posts[0].status, outcome.posts[0].rewrites) == ("DRAFTED", 1)


def test_a_season_pick_is_written_under_its_chosen_keyword_and_linked_to_its_event(
    settings: Settings, db: sqlite3.Connection
) -> None:
    event = SeasonEvent("festival", "2026 서울빛초롱축제", date(2026, 12, 5), date(2027, 1, 31), "청계천", "관광정보")
    upsert_events(db, [StoredEvent("FESTIVAL", "20261205-2026서울빛초롱축제", event)], now=NOW.isoformat())
    chosen = {
        "id": "s1",
        "format": "festival",
        "search_intent": "기간과 장소",
        "reason": "r",
        "keyword": "서울빛초롱축제",
        "theme": "국내여행",
    }
    caller = FakeCaller(
        {
            "SELECT": [SelectResult.model_validate({"selected": [chosen], "rejected": []})],
            "RESEARCH": [_research()],
            "WRITE": [_draft(keyword="서울빛초롱축제")],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(settings, caller)

    post = outcome.posts[0]
    assert '"s1"' in caller.prompts("SELECT")[0]
    assert (post.status, post.keyword, post.format) == ("DRAFTED", "서울빛초롱축제", "festival")
    row = db.execute("SELECT STATUS, SEASON_EVENT FROM keywords WHERE KEYWORD = ?", ("서울빛초롱축제",)).fetchone()
    assert tuple(row) == ("USED", event_signature(event))


def test_a_season_pick_stopped_by_a_usage_limit_does_not_mark_its_event_written_even_on_a_used_keyword(
    settings: Settings, db: sqlite3.Connection
) -> None:
    event = SeasonEvent("seasonal", "새해 해돋이", date(2026, 12, 5), date(2026, 12, 5), "", "연례 행사")
    upsert_events(db, [StoredEvent("ANNUAL", "new-year-sunrise-2026", event)], now=NOW.isoformat())
    save_keyword(db, keyword="새해 해돋이 명소", topic="SEASONAL", exclusion_reason=None, now=NOW.isoformat())
    db.execute("UPDATE keywords SET STATUS = 'USED' WHERE KEYWORD = '새해 해돋이 명소'")
    chosen = {
        "id": "s1",
        "format": "seasonal",
        "search_intent": "명소",
        "reason": "r",
        "keyword": "새해 해돋이 명소",
        "theme": "국내여행",
    }
    caller = FakeCaller(
        {
            "SELECT": [SelectResult.model_validate({"selected": [chosen], "rejected": []})],
            "RESEARCH": [AgentStepError("RESEARCH", FailureKind.LIMIT, "5시간 한도")],
        }
    )

    outcome = _run(settings, caller)

    assert outcome.posts[0].failure is FailureKind.LIMIT
    assert written_signatures(db) == set()
