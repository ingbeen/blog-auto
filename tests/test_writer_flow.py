"""`blog write` 흐름 — 가짜 에이전트 · 가짜 그리는 쪽으로 선정 → 리서치 → 작성 → 검사 · 검증 → 재작성 → 조립과
실패 갈래 (DESIGN §7.2 · §7.5 · §9)."""

import contextlib
import json
import random
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.config import Settings, StepConfig, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.indicators import upsert_points
from blog_auto.db.keywords import Snapshot, save_keyword, upsert_snapshot
from blog_auto.models import (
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
    PostDraft,
    PostPackage,
    Research,
    SelectResult,
    Source,
)
from blog_auto.publisher.save import DriverResult, PostDriver, SaveStop, SaveTarget
from blog_auto.style.sample import Sample, SampleComponent, SampleLine, samples_dir, write_sample
from blog_auto.writer import command
from blog_auto.writer.command import WriteOutcome, WriteRequest, run_write
from blog_auto.writer.rewrite import RewriteSource, RewriteSourceError, load_rewrite_source, run_rewrite

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 11, 18, 9, 0, tzinfo=KST)
Response = BaseModel | AgentStepError


@dataclass
class FakeCaller:
    """단계마다 정해 둔 응답을 차례로 돌려주고, 받은 단계 · 프롬프트 · 원문 폴더 · 글 ID 를 기록한다."""

    responses: dict[str, list[Response]]
    calls: list[tuple[str, str, Path, int | None]] = field(default_factory=list)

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
        self.calls.append((step_name, prompt, raw_dir, post_id))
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
class FakePainter:
    """크롬 · matplotlib 대신 작은 PNG 표시만 쓰고, 무엇을 그렸는지 기록한다."""

    drawn: list[tuple[str, str]] = field(default_factory=list)
    closed: bool = False

    def title_card(self, *, lines: Sequence[str], label: str, footnote: str, out: Path) -> None:
        self._png(out, f"title_card:{' / '.join(lines)}:{label}:{footnote}")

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
    """전용 크롬 대신 — 저장할 때 그때까지 불린 에이전트 단계 수와 제목을 기록하고, 정한 대로 저장 · 실패한다."""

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


# ---------------------------------------------------------------- 응답 재료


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


def _draft(
    first: str = "근로장려금은 일하는 가구를 돕는 제도예요. 최대 330만 원까지 받을 수 있어요.", *, finance: bool = False
) -> PostDraft:
    blocks: list[Any] = [
        ParagraphBlock(type="paragraph", text=first, align="left", source_ids=["s1"], emphasis=[]),
        HeadingBlock(type="heading", text="신청 기간"),
        ParagraphBlock(
            type="paragraph", text="정기 신청은 5월 1일부터 31일까지예요.", align="left", source_ids=["s2"], emphasis=[]
        ),
        ParagraphBlock(
            type="paragraph", text="2026년 11월 기준으로 정리했어요.", align="left", source_ids=[], emphasis=[]
        ),
    ]
    if finance:
        blocks.append(DisclaimerBlock(type="disclaimer", text="특정 상품의 가입을 권유하지 않습니다."))
    return PostDraft(
        title="근로장려금 신청 정리",
        title_candidates=["근로장려금 정리", "근로장려금 신청", "근로장려금 기간"],
        thumbnail_lines=["근로장려금", "신청 기간 정리"],
        tags=["근로장려금"],
        summary="근로장려금 신청 기간과 금액을 정리했어요.",
        blocks=blocks,
    )


BANNED_DRAFT = _draft("근로장려금은 일하는 가구를 돕는 제도예요. 직접 신청해 보니 최대 330만 원까지 받을 수 있어요.")
PASS = FactCheck(findings=[], number_reviews=[], verdict="pass")
# 한 줄이 가독성 상한(50자)을 넘는 문단
LONG_LINE = "근로장려금은 일하는 가구를 돕는 제도이고 최대 330만 원까지 받을 수 있으며 정기 신청은 5월에 해요."
# AI 마무리가 고친 원고 — 첫 문단만 다르다
FINAL_DRAFT = _draft("근로장려금은 일하는 가구를 돕는 제도예요. 국세청 안내로는 최대 330만 원까지 받을 수 있어요.")


def _final(draft: PostDraft, *decisions: tuple[str, str]) -> FinalDraft:
    """AI 마무리 응답 — decisions 는 (id, verdict) 쌍."""
    made = [{"id": item_id, "verdict": verdict, "note": "메모"} for item_id, verdict in decisions]
    return FinalDraft.model_validate({**draft.model_dump(mode="json"), "decisions": made})


def _select(*ids: str, fmt: str = "policy") -> SelectResult:
    return SelectResult.model_validate(
        {
            "selected": [{"id": i, "format": fmt, "search_intent": f"{i} 신청 방법", "reason": "r"} for i in ids],
            "rejected": [],
        }
    )


# ---------------------------------------------------------------- 실행 준비


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    return _settings(write_config, tmp_path)


@pytest.fixture
def settings_three_rewrites(write_config: WriteConfig, tmp_path: Path) -> Settings:
    # 운영 설정의 재작성 상한 (D131) — 테스트 설정은 1
    return _settings(write_config, tmp_path, {"max_rewrites = 1": "max_rewrites = 3"})


@pytest.fixture
def settings_two_samples(write_config: WriteConfig, tmp_path: Path) -> Settings:
    # 운영 설정의 검사 회차마다 AI 검증 횟수 (D135) — 테스트 설정은 1
    return _settings(write_config, tmp_path, {"factcheck_samples = 1": "factcheck_samples = 2"})


def _settings(write_config: WriteConfig, tmp_path: Path, extra: dict[str, str] | None = None) -> Settings:
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
            "length_min = 1500": "length_min = 20",
            **(extra or {}),
        }
    )
    loaded = load_settings(config_file, tmp_path / ".env")
    connection = connect(loaded.paths.db_file)
    for keyword, topic, score in (
        ("근로장려금", "POLICY", 9.0),
        ("자녀장려금", "POLICY", 8.0),
        ("파킹통장", "FINANCE", 3.0),
    ):
        keyword_id = save_keyword(connection, keyword=keyword, topic=topic, exclusion_reason=None, now=NOW.isoformat())
        upsert_snapshot(connection, Snapshot(keyword_id, "2026-11-18", "SEED", 100, 200, "높음", 10, 1.1, score, {}))
    connection.close()
    return loaded


@pytest.fixture(autouse=True)
def reference_packs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # 참고 샘플은 git 제외 로컬 파일 — 실제 style_packs/*/samples/ 를 읽지 않게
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
        driver_factory=open_driver,
        transport=httpx.MockTransport(respond),
        now=lambda: NOW,
        rng=random.Random(7),
    )


def _keyword_status(db: sqlite3.Connection, keyword: str) -> tuple[str, str | None]:
    row = db.execute("SELECT STATUS, STATUS_REASON FROM keywords WHERE KEYWORD = ?", (keyword,)).fetchone()
    return row["STATUS"], row["STATUS_REASON"]


# ---------------------------------------------------------------- 흐름


def test_clean_draft_is_drafted_and_keyword_is_used(settings: Settings, db: sqlite3.Connection) -> None:
    """검사 · 검증을 한 번에 통과한 글은 DRAFTED, 키워드는 USED, 실행 폴더에 단계별 결과가 남는다.

    Given: 근로장려금을 고르는 선정, 정상 리서치, 깨끗한 초안, 통과 검증
    When: blog write --pick 1
    Then: 종료 코드 0, 호출은 선정 → 리서치 → 작성 → 검증, 글 단계 호출은 글 ID 와 글 폴더 raw/,
          select.json · research.json · draft.json · gate.json
    """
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


def test_banned_phrase_triggers_one_rewrite_with_the_reason(settings: Settings, db: sqlite3.Connection) -> None:
    """금지 표현(경험 꾸며내기)이 든 초안은 재작성 1회로 가고, 재작성 프롬프트에 사유와 앞 초안이 실린다 (07 완료 기준).

    Given: 첫 초안에 「신청해 보니」, 재작성은 깨끗한 초안, 검증은 두 번 다 통과
    When: blog write --pick 1
    Then: 호출은 … 작성 → 검증 → 재작성 → 검증, 재작성 프롬프트에 사유 · 걸린 글자 · 앞 초안, DRAFTED · 재작성 1
    """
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
    assert "직접 신청해 보니" in rewrite_prompt  # 고칠 앞 초안
    assert (outcome.posts[0].status, outcome.posts[0].rewrites) == ("DRAFTED", 1)
    assert (outcome.posts[0].post_dir / "draft-rewrite-1.json").is_file()


def test_sentence_copied_from_reference_sample_triggers_rewrite(settings: Settings, reference_packs: Path) -> None:
    """참고 샘플(남의 글)의 문장을 그대로 옮긴 초안은 재작성으로 간다 — 사유에 샘플 이름과 겹친 조각 (D53).

    Given: 참고 샘플 「ref1/1」에 첫 초안의 첫 문장이 있음, 재작성은 다른 문장
    When: blog write --pick 1
    Then: 재작성 프롬프트에 「ref1/1」과 겹친 조각, DRAFTED · 재작성 1
    """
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
    """문단 한 줄이 상한(예시 설정 50자)을 넘으면 알림만 붙고 재작성으로 가지 않는다 (D37).

    Given: 첫 문단이 한 줄 60자 넘는 초안, 검증 통과
    When: blog write --pick 1
    Then: 재작성 없이 DRAFTED, 알림에 「[가독성] 도입부」(첫 소제목 앞 문단, D116)
    """
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft(LONG_LINE)], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller)

    assert (outcome.posts[0].status, outcome.posts[0].rewrites) == ("DRAFTED", 0)
    assert any(note.startswith("[가독성] 도입부") for note in outcome.posts[0].notes)


def test_must_fix_from_factcheck_triggers_rewrite(settings: Settings) -> None:
    """AI 검증의 must_fix 는 재작성 사유가 된다 — 기계 검사를 통과한 글이어도.

    Given: 깨끗한 초안, 첫 검증에 must_fix 1건, 재작성 뒤 통과
    When: blog write --pick 1
    Then: 재작성 프롬프트에 「[검증 · overclaim]」과 고칠 방향
    """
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
    """검토 항목(should_fix)은 재작성 사유가 된다 — 가독성 알림도 함께 넘긴다 (D120).

    Given: 검사는 통과하지만 첫 검증에 검토 항목 1건, 첫 문단 한 줄이 상한을 넘는 초안, 재작성 뒤 검증 통과
    When: blog write --pick 1
    Then: 재작성 1번 — 프롬프트에 「[검증 · misleading] 블록 0」(재작성 AI 용 꼴)과 「[가독성]」,
          DRAFTED, 재작성에 넘긴 검토 1건, 깨끗해져 AI 마무리 없음
    """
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
    """재작성 상한 뒤에도 남은 검토 항목은 사람에게 가지 않고 AI 마무리가 id 별로 판정해 최종본을 쓴다 (D136).

    「끝내라」 지시는 마지막 재작성이 아니라 마무리에만 붙는다.

    Given: 재작성 상한 1, 첫 검증 · 재작성 뒤 검증 모두 검토 항목 1건, 마무리는 고친 원고와 f1 fixed
    When: blog write --pick 1
    Then: 재작성 1번(「마무리」 지시 없음) 뒤 마무리 1번 — 그 프롬프트에 「마무리」 지시와
          「[f1 · 검토 항목 · misleading]」, DRAFTED, 글 패키지는 마무리 원고, 고친 지적 1건,
          gate.json 에 넘긴 지적과 판정
    """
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
    """재작성 상한 뒤에도 남은 반드시 고칠 것은 실패가 아니라 AI 마무리가 다듬어 고친다 (D136).

    Given: 재작성 상한 1, 첫 검증 · 재작성 뒤 검증 모두 must_fix 1건, 마무리는 고친 원고
    When: blog write --pick 1
    Then: 마무리 프롬프트에 「[f1 · 반드시 고칠 것 · overclaim]」, DRAFTED, 키워드 USED
    """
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
    """마무리 원고는 AI 검증 없이 자동 검사만 다시 보고, 걸리면 그 사유만 넘겨 다시 마무리한다 (D136).

    Given: 남은 검토 1건, 첫 마무리는 금지 표현이 든 원고, 둘째 마무리는 깨끗한 원고
    When: blog write --pick 1
    Then: 마무리 2번 — 둘째 프롬프트에는 금지 표현 사유만(지적 id 없음), DRAFTED, 검증은 처음 두 회차뿐,
          gate.json 마무리 기록 2회차(첫째에 자동 검사 사유), 고친 지적 수는 첫 마무리의 판정
    """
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
    """마무리 호출이 실패하면(한도 · 인증이 아닌 이유) 검사를 통과한 원고는 버리지 않고 그대로 저장한다 —
    반드시 고칠 것이 남은 원고는 다른 단계의 호출 실패와 같이 SKIPPED (D120 · D136).

    Given: 남은 지적이 검토 항목(passing) 또는 반드시 고칠 것(failing), 마무리는 other 로 재시도까지 모두 실패
    When: blog write --pick 1
    Then: passing 이면 DRAFTED · 패키지는 마무리 전 원고 · 알림에 「AI 마무리 호출 실패」, failing 이면 SKIPPED
    """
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
    """마무리 뒤에는 AI 숫자 판정을 다시 받지 않는다 — 앞 검증이 관용 표현으로 넘긴 숫자는 같은 문맥이면 이어받는다.

    Given: 「24시간」(리서치에 없음 · 검증은 idiom)이 든 원고와 검토 항목 1건, 마무리는 그 문단을 그대로 둔 원고
    When: blog write --pick 1
    Then: 마무리 1번으로 DRAFTED — 「24」가 자동 검사 사유로 되살아나지 않는다
    """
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
    """검토 항목을 고친 재작성이 자동 검사에 걸리면 통과했던 앞 원고로 돌아가 그 원고를 마무리한다 — 멀쩡한 글을
    버리지 않게 (D120 · D136). 사람에게 알리지 않고 gate.json 에만 남긴다.

    Given: 첫 원고는 검사 통과 · 검토 항목 1건, 재작성은 금지 표현이 든 원고, 마무리는 고친 원고
    When: blog write --pick 1
    Then: DRAFTED, 마무리에 넘긴 원고는 첫 원고(금지 표현 없음), gate.json 에 앞 원고로 돌아감, 알림 없음
    """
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
    """첫 원고가 자동 검사에 걸려 재작성할 때 검토 항목도 함께 넘긴다 — 재작성은 그 한 번뿐이다.

    Given: 첫 원고에 금지 표현과 검토 항목 1건, 재작성은 깨끗하지만 검토 항목 1건이 또 나옴, 마무리는 f1 을 그대로 둠
    When: blog write --pick 1
    Then: 재작성 프롬프트에 금지 표현 사유와 검토 항목, 재작성 1번만, DRAFTED, 그대로 둔 검토 1건
    """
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
    """검토 항목이 없어질 때까지 재작성한다 — 운영 상한 3번, 그래도 남으면 AI 마무리 (D131 · D136).

    Given: 재작성 상한 3, 검증이 factchecks 번 연달아 검토 항목 1건을 내고 그다음은 통과
    When: blog write --pick 1
    Then: 재작성 rewrites 번(어느 재작성에도 「마무리」 지시 없음), 넘긴 검토는 회차를 합친 수,
          마무리는 finalized 일 때만
    """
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
    """AI 마무리를 상한(테스트 설정 2번)까지 해도 자동 검사에 걸리면 GATE_FAILED, 키워드는 SKIPPED — 금지 표현이 든
    글을 저장하지 않게. 폭주를 막는 상한이고 정상 흐름에서는 생기지 않는다 (D136).

    Given: 첫 초안 · 재작성 · 두 번의 마무리 모두 금지 표현
    When: blog write --pick 1
    Then: GATE_FAILED, 실패 갈래 quality, 키워드 SKIPPED(사유 있음), 종료 코드 1, gate.json 에 두 회차 · 마무리 두 번
    """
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
    """검사 회차마다 AI 검증을 설정 횟수만큼 돌려 지적을 합친다 — 한쪽만 찾은 지적도 재작성 사유 (D135).

    Given: 검증 2번 설정, 첫 회차는 통과 · must_fix 1건, 재작성 뒤 회차는 둘 다 통과
    When: blog write --pick 1
    Then: 검증 4번, 재작성 1번(프롬프트에 「[검증 · overclaim]」), DRAFTED, gate.json 첫 회차에 응답 2개
    """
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
    """검증 한 번이 실패해도(한도 · 인증이 아닌 이유) 나머지 검증으로 판정한다 — 사람에게 경고하지 않고 gate.json 에만.

    Given: 검증 2번 설정, 첫 검증은 other 로 재시도까지 모두 실패, 둘째 검증은 통과
    When: blog write --pick 1
    Then: DRAFTED, 알림에 「AI 검증 실패」 없음, gate.json 첫 회차에 실패 1건 · 응답 1개
    """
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
    """사용 한도에 닿으면 그 글은 SKIPPED, 남은 글은 시작하지 않고, 키워드는 키워드 탓이 아니라 NEW 그대로다 (§9).

    Given: 두 편을 고른 선정, 첫 글 리서치에서 한도 실패
    When: blog write --pick 2
    Then: 글 1편(SKIPPED · limit), 시작 못 한 키워드 [자녀장려금], 두 키워드 모두 NEW, 종료 코드 1
    """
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
    """임시저장은 글을 다 쓴 뒤 한 번에 — 쓰기가 한도로 멈춰도 이미 완성된 글은 저장한다 (D102).

    Given: 두 편을 고른 선정, 첫 글은 통과, 둘째 글 리서치에서 한도 실패, 저장하는 실행
    When: blog write --pick 2
    Then: 브라우저는 모든 에이전트 호출이 끝난 뒤 한 번 열려 첫 글만 저장, posts SAVED, 둘째 글을 못 써 종료 코드 1
    """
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
    """글은 썼지만 임시저장에 실패하면 종료 코드 1, 글은 SAVE_FAILED 로 남는다 (blog save 로 다시).

    Given: 통과하는 글 한 편, 대조 불일치로 멈추는 드라이버
    When: blog write --pick 1
    Then: 저장 결과 FAILED, posts SAVE_FAILED, 종료 코드 1
    """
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
    """--no-save 면 브라우저를 열지 않고 저장 결과도 없다 — 글 패키지만으로 종료 코드 0.

    Given: 통과하는 글 한 편, 저장하지 않는 실행
    When: blog write --pick 1 --no-save
    Then: 저장 결과 없음, 종료 코드 0 (브라우저를 열면 가짜가 실패시킴)
    """
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller)

    assert outcome.saves is None
    assert outcome.exit_code == 0


def test_other_failure_is_retried_up_to_the_setting(settings: Settings) -> None:
    """기타 실패(other)는 설정 횟수까지 다시 부른다 — 예산 초과는 다시 불러도 같아 바로 실패.

    Given: 리서치가 other 로 두 번 실패한 뒤 성공 (other_max_retries 2)
    When: blog write --pick 1
    Then: 리서치 호출 3번, DRAFTED
    """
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
    """예산 초과는 다시 부르지 않고 그 글을 건너뛴다 — 같은 키워드가 또 폭주하지 않게 키워드도 SKIPPED.

    Given: 리서치가 예산 초과
    When: blog write --pick 1
    Then: 리서치 호출 1번, SKIPPED · budget, 키워드 SKIPPED
    """
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [AgentStepError("RESEARCH", FailureKind.BUDGET, "budget")]}
    )

    outcome = _run(settings, caller)

    assert caller.steps().count("RESEARCH") == 1
    assert (outcome.posts[0].status, outcome.posts[0].failure) == ("SKIPPED", FailureKind.BUDGET)
    assert _keyword_status(db, "근로장려금")[0] == "SKIPPED"


def test_research_gate_failure_reruns_research_with_the_reasons(settings: Settings) -> None:
    """리서치 검사에 걸리면 사유를 넣어 리서치를 다시 한다 — 두 번째가 통과하면 계속 쓴다.

    Given: 첫 리서치는 검색어 1개, 두 번째는 정상
    When: blog write --pick 1
    Then: 두 번째 리서치 프롬프트에 「검색어」 사유, DRAFTED
    """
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
    """열리지 않는(404) 출처는 작성에 넘기기 전에 뺀다 — 출처가 모자라지 않으면 그대로 진행.

    Given: 출처 4개 중 s4 가 404
    When: blog write --pick 1
    Then: research.json 에 s4 가 없고, 작성 프롬프트에도 s4 의 주소가 없다, gate.json 에 뺀 기록
    """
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
    """리서치에 없는 숫자는 검증 AI 에 id 와 함께 넘어가고, 관용 표현 판정이면 넘어가며 근거 없음이면 재작성 ·
    AI 마무리의 고칠 사유다 — 마무리는 판정 없이 고친다 (D38 · D136).

    Given: 첫 문단에 「24시간」(리서치에 없음)이 든 초안 — 재작성도 같은 초안, 검증은 n1 을 두 번 같은 판정,
           마무리는 그 숫자를 뺀 원고
    When: blog write --pick 1
    Then: 검증 프롬프트에 n1 · 「24」, idiom 이면 마무리 없이 DRAFTED(넘긴 숫자 기록),
          unsupported 면 마무리 프롬프트에 「24」 사유 · DRAFTED
    """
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
    """DB 에 없는 --keyword 는 선정이 고른 뒤 정한 형식으로 keywords 에 넣고, 글이 되면 USED.

    Given: --keyword 청년도약계좌 --format finance, 선정이 c1 을 economy 로 돌려줌, 고지문이 있는 초안
    When: blog write
    Then: 선정 프롬프트에 형식 고정 지시, 키워드는 FINANCE · USED, 글 형식 FINANCE
    """
    caller = FakeCaller(
        {
            "SELECT": [_select("c1", fmt="economy")],
            "RESEARCH": [_research()],
            "WRITE": [_draft(finance=True)],
            "FACTCHECK": [PASS],
        }
    )

    outcome = _run(settings, caller, keyword="청년도약계좌", fmt="finance")

    row = db.execute("SELECT TOPIC, STATUS FROM keywords WHERE KEYWORD = '청년도약계좌'").fetchone()
    assert "`finance` 로 정해져 있다" in caller.prompts("SELECT")[0]
    assert tuple(row) == ("FINANCE", "USED")
    assert outcome.posts[0].format == "finance"
    assert outcome.exit_code == 0


def test_manual_keyword_rejected_by_select_is_reported(settings: Settings, db: sqlite3.Connection) -> None:
    """선정이 --keyword 를 주제 정책으로 고르지 않으면 글을 쓰지 않고 그 사유를 알린다 — DB 에도 넣지 않는다.

    Given: --keyword 삼성전자주가, 선정이 policy 사유로 제외
    When: blog write
    Then: 글 없음, 오류에 사유 코드와 메모, 종료 코드 1, keywords 에 없음
    """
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
    """경계: 볼 일수 안에 NEW 후보가 없으면 선정을 부르지 않고 수집하라고 알린다.

    Given: 모든 키워드를 USED 로 바꾼 DB
    When: blog write --pick 1
    Then: 호출 없음, 오류에 「blog collect」
    """
    db.execute("UPDATE keywords SET STATUS = 'USED'")
    caller = FakeCaller({})

    outcome = _run(settings, caller)

    assert caller.calls == []
    assert outcome.error is not None and "blog collect" in outcome.error


def test_run_row_and_log_are_finished(settings: Settings, db: sqlite3.Connection) -> None:
    """실행은 runs 에 WRITE 로 남고 끝 시각 · 종료 코드 · 요약이 채워진다 — 끝이 없으면 중단된 실행.

    Given: 정상 흐름
    When: blog write --pick 1
    Then: runs 의 COMMAND WRITE · EXIT_CODE 0 · 요약에 글 1편, run.jsonl 에 finish
    """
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


# ---------------------------------------------------------------- 조립


GOOD_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><rect width="10" height="10"/></svg>'
BAD_SVG = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def _with_image(kind: str, spec: str) -> PostDraft:
    draft = _draft()
    image = ImageBlock.model_validate(
        {"type": "image", "kind": kind, "spec": spec, "alt": "작성 쪽 설명", "caption": None}
    )
    # 왼쪽 정렬 문단 바로 뒤 (블록 0 뒤 = 블록 1)
    return draft.model_copy(update={"blocks": [draft.blocks[0], image, *draft.blocks[1:]]})


def _package(outcome: WriteOutcome) -> PostPackage:
    return PostPackage.model_validate_json((outcome.posts[0].post_dir / "post.json").read_text(encoding="utf-8"))


def test_drafted_post_has_package_and_title_card(settings: Settings) -> None:
    """검사를 통과한 글은 post.json · 제목 카드가 생기고, 패키지에는 블록이 가리킨 출처만 담긴다.
    미리보기는 만들지 않는다 — 사람은 에디터에서 본다 (D120).

    Given: s1 · s2 만 가리키는 초안 (리서치 출처는 s1 · s2 · s3)
    When: blog write --pick 1
    Then: 패키지 출처 s1 · s2, 이미지에 title_card, 구성 변주 · 형식 · 검색 의도 · 썸네일 문구, 제목 카드에
          썸네일 문구 · 카테고리 이름 꼬리표 · 「2026년 11월 기준」 (D127), preview.html 없음, 그리는 쪽은 닫힘
    """
    painter = FakePainter()
    caller = FakeCaller(
        {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()], "FACTCHECK": [PASS]}
    )

    outcome = _run(settings, caller, painter=painter)

    package = _package(outcome)
    assert [source.id for source in package.sources] == ["s1", "s2"]
    assert package.images == {"title_card": "images/title-card.png"}
    assert (package.format, package.search_intent, package.tone) == ("policy", "c1 신청 방법", settings.style.tone)
    assert package.variation
    assert package.thumbnail_lines == ["근로장려금", "신청 기간 정리"]
    assert painter.drawn[0] == (
        "title_card:근로장려금 / 신청 기간 정리:정책 · 지원금 · 세금:2026년 11월 기준",
        "title-card.png",
    )
    assert not (outcome.posts[0].post_dir / "preview.html").exists()
    assert painter.closed


def test_emphasis_is_kept_in_package_and_dropped_ones_are_recorded(settings: Settings) -> None:
    """맞는 강조 조각은 글 패키지에 남고, 맞지 않는 조각은 재작성 없이 빼고 gate.json 에 남긴다 (D125).

    Given: 첫 문단에 본문에 있는 굵게 조각, 셋째 문단에 본문에 없는 강조색 조각
    When: blog write --pick 1
    Then: 재작성 없이 DRAFTED, 패키지 첫 문단에 굵게가 남고 셋째 문단은 비고, gate.json 의 emphasis_dropped 1개
    """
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
    """일러스트 블록은 일러스트 단계가 그린 SVG 를 검사해 PNG 로 넣고, 대체 텍스트는 그림 쪽 설명으로 바꾼다.

    Given: 블록 1 이 일러스트인 초안, 일러스트 단계는 정상 SVG 와 설명 「신청 3단계 그림」
    When: blog write --pick 1
    Then: 일러스트 호출 1번, 이미지 1 → block-1-illustration.png, 블록 1 의 대체 텍스트가 바뀜, SVG 원문이 남음
    """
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
    """일러스트는 선택이라 검사에 걸리거나 호출이 끝내 실패하면 그 블록만 빼고 조립한다 — 사람에게 알린다.

    Given: 블록 1 이 일러스트인 초안, 일러스트 단계가 위험한 SVG 를 주거나 other 로 세 번 실패 (재시도 2)
    When: blog write --pick 1
    Then: DRAFTED, 패키지 블록은 하나 적고 이미지 블록이 없음, gate.json 에 사유
    """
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
    assert not any(isinstance(block, ImageBlock) for block in package.blocks)
    assert reason in gate["omitted"][0]


def test_chart_uses_collected_series(settings: Settings, db: sqlite3.Connection) -> None:
    """차트는 수집한 ECOS 지표만 — 작성 프롬프트에 그 목록이 실리고, 고른 series_id 로 그린다.

    Given: base_rate 지표 3개가 쌓인 DB, 블록 1 이 base_rate 차트인 초안
    When: blog write --pick 1
    Then: 작성 프롬프트에 base_rate, 그리는 쪽이 chart:base_rate, 이미지 1 → block-1-chart.png
    """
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
    """검사에 끝내 걸린 글은 패키지를 만들지 않는다 — 임시저장 입력이 생기지 않게.

    Given: 첫 초안 · 재작성 · 두 번의 마무리 모두 금지 표현
    When: blog write --pick 1
    Then: GATE_FAILED, post.json 없음, 그린 것 없음
    """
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


# ---------------------------------------------------------------- 다시 쓰기 (blog rewrite)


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
    """다시 쓰기는 선정 · 리서치를 부르지 않고 저장된 값으로 작성부터 한다 — 원래 글은 최근 글 대조에서 빠진다 (D123).

    Given: 먼저 쓴 글(DRAFTED)의 글 폴더, 그 글과 똑같은 초안을 내는 작성 · 통과 검증
    When: 그 글 폴더로 다시 쓰면
    Then: 호출은 작성 → 검증뿐, 새 글은 재작성 없이 DRAFTED(원래 글과 같아도 유사도에 걸리지 않음),
          키워드 · 검색 의도는 원래 글의 것
    """
    source = load_rewrite_source(_first_post(settings), settings.paths.runs_dir)
    caller = FakeCaller({"WRITE": [_draft()], "FACTCHECK": [PASS]})

    outcome = _rewrite(settings, source, caller)

    post = outcome.posts[0]
    assert caller.steps() == ["WRITE", "FACTCHECK"]
    assert (post.status, post.rewrites) == ("DRAFTED", 0)
    assert (post.keyword, _package(outcome).search_intent) == ("근로장려금", "c1 신청 방법")


def test_keep_draft_starts_from_the_saved_draft(settings: Settings) -> None:
    """--keep-draft 는 저장된 원고에서 출발한다 — 선정 · 리서치 · 작성을 부르지 않고 검증부터 (D131).

    Given: 먼저 쓴 글의 글 폴더, 검증 통과
    When: 그 글 폴더로 원고를 둔 채 다시 쓰면
    Then: 호출은 검증 하나뿐, 새 글 패키지의 블록 글자가 원래 글과 같다
    """
    first = _first_post(settings)
    source = load_rewrite_source(first, settings.paths.runs_dir)
    caller = FakeCaller({"FACTCHECK": [PASS]})

    outcome = _rewrite(settings, source, caller, keep_draft=True)

    original = PostPackage.model_validate_json((first / "post.json").read_text(encoding="utf-8"))
    assert caller.steps() == ["FACTCHECK"]
    assert [block.text_lines() for block in _package(outcome).blocks] == [
        block.text_lines() for block in original.blocks
    ]


def test_rewrite_needs_the_saved_research(settings: Settings) -> None:
    """경계: 리서치가 남지 않은 글 폴더는 다시 쓸 수 없다 — 무엇이 없는지 알린다.

    Given: research.json 을 지운 글 폴더
    When: 다시 쓸 글로 읽으면
    Then: RewriteSourceError 에 research.json
    """
    post_dir = _first_post(settings)
    (post_dir / "research.json").unlink()

    with pytest.raises(RewriteSourceError, match="research.json"):
        load_rewrite_source(post_dir, settings.paths.runs_dir)


LIMIT_ERROR = AgentStepError("FACTCHECK", FailureKind.LIMIT, "You've hit your session limit")


def _stopped_post(settings: Settings, responses: dict[str, list[Response]]) -> Path:
    """선정 · 리서치 뒤 한도로 멈춘 글 — 조립 전이라 post.json 이 없다."""
    outcome = _run(settings, FakeCaller({"SELECT": [_select("c1")], "RESEARCH": [_research()], **responses}))
    post = outcome.posts[0]
    assert (post.status, post.failure) == ("SKIPPED", FailureKind.LIMIT)
    assert not (post.post_dir / "post.json").exists()
    return post.post_dir


def test_rewrite_of_a_post_stopped_before_assembly_takes_the_topic_from_the_run_selection(settings: Settings) -> None:
    """조립 전에 멈춘 글도 남은 리서치로 다시 쓴다 — 키워드 · 형식 · 검색 의도는 그 실행의 select.json 에서 (D141).

    Given: 작성 뒤 첫 검증이 한도로 멈춘 글 폴더(post.json 없음)
    When: 그 글 폴더로 다시 쓰면
    Then: 호출은 작성 → 검증뿐, 새 글은 DRAFTED, 키워드 · 검색 의도는 원래 선정의 것
    """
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
    """조립 전에 멈춘 글의 --keep-draft 는 흐름이 남긴 마지막 원고에서 출발한다 — 첫 원고가 아니라 재작성본 (D141).

    Given: 금지 표현 원고 → 재작성 1번 → 그 재작성본의 검증이 한도로 멈춘 글 폴더 (draft.json · draft-rewrite-1.json)
    When: 그 글 폴더로 원고를 둔 채 다시 쓰면
    Then: 호출은 검증 하나뿐, 새 글 패키지의 블록 글자가 재작성본과 같다
    """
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
    """경계: 글 폴더 이름의 키워드 ID 가 그 번호의 선정과 다르면 다른 글의 선정을 쓰지 않고 거부한다.

    Given: 조립 전에 멈춘 글 폴더의 이름을 다른 키워드 ID(k999)로 바꿈
    When: 다시 쓸 글로 읽으면
    Then: RewriteSourceError 에 select.json
    """
    post_dir = _stopped_post(settings, {"WRITE": [_draft()], "FACTCHECK": [LIMIT_ERROR]})
    renamed = post_dir.rename(post_dir.with_name("post-01-k999"))

    with pytest.raises(RewriteSourceError, match="select.json"):
        load_rewrite_source(renamed, settings.paths.runs_dir)


def test_keep_draft_needs_a_draft(settings: Settings) -> None:
    """경계: 작성 전에 멈춘 글은 원고가 없어 --keep-draft 로 다시 쓸 수 없다 — 실행 기록을 만들기 전에 거부한다.

    Given: 리서치 뒤 작성이 한도로 멈춘 글 폴더 (research.json 만)
    When: 원고를 둔 채 다시 쓰면
    Then: RewriteSourceError 에 「원고」, 부른 단계 없음
    """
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
    """한도로 멈춘 글은 이어 쓸 자리를 알린다 — 검사를 통과한 리서치가 남았는지, 그 위에 원고까지 남았는지.

    Given: 리서치 · 작성 · 검증 중 한 단계에서 한도로 멈추는 호출
    When: 글을 쓰면
    Then: 리서치에서 멈추면 None, 작성에서 멈추면 research, 검증에서 멈추면 draft
    """
    responses: dict[str, list[Response]] = {"SELECT": [_select("c1")], "RESEARCH": [_research()], "WRITE": [_draft()]}
    responses[stop_step] = [AgentStepError(stop_step, FailureKind.LIMIT, "You've hit your session limit")]

    outcome = _run(settings, FakeCaller(responses))

    post = outcome.posts[0]
    assert (post.failure, post.resume_from) == (FailureKind.LIMIT, expected)
