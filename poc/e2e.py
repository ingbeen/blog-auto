"""P11 — 1편 E2E (docs/POC.md P11). 운영 코드가 아니다 — 07 · 08 단계에서 다시 쓴다.

  usage     지금 5시간 · 7일 한도 사용률과 초기화 시각 — 싼 호출 1번(sonnet · low)의 rate_limit_event 로 읽는다
  smoke     스키마 점검 — 리서치 · 작성 모델의 스키마를 CLI 가 받는지 싼 호출(sonnet · low · 도구 없음)로 본다
  generate  리서치 1회 → 같은 리서치로 작성 2회(effort high · xhigh 를 A · B 로 가림) → 검사 → (재작성 1회)
            → 일러스트 → 이미지 → 조립. 앞뒤에 usage 와 같은 호출을 넣어 실행 전후 사용률을 남긴다.
            결과는 poc/out/e2e-<시각>/
  reveal    A · B 가 어느 effort 인지와 호출별 사용량 · 한도 사용률 (사람이 비교를 마친 뒤)
  factcheck 글마다 리서치와 맞는지 검증(opus · xhigh, 도구 없음) — 찾은 항목과 사용률을 post-<A|B>/factcheck.json 에
  build     post-<A|B>/post.json 을 에디터에 쓰고 대조 · 스크린샷 → 멈춤 (전용 크롬은 editor_session.py start 로 미리)
  shots     승인용 — 에디터 상자를 위에서부터 나눠 찍는다
  save      (사람 승인 뒤) 다시 대조해 같을 때만 「저장」 → 글 수 · 목록 확인
  verify    새 탭에서 임시저장 목록의 글을 불러와 다시 대조

호출은 stream-json 으로 받아 호출마다 5시간 · 7일 한도 사용률(rate_limit_event)을 남긴다.
에디터: 모든 클릭은 safe_click · safe_click_text. 크롬 창을 앞으로 가져오지 않는다.
이어쓰기 팝업이 뜨면 누르지 않고 멈춘다 (D65).

실행: uv run python poc/e2e.py <명령> ...   (명령별 인자는 -h)
"""

import argparse
import html
import json
import os
import random
import re
import time
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypeGuard
from zoneinfo import ZoneInfo

import httpx
from agent_common import OUT_DIR, PocContext, prepare
from editor_common import Recorder, pause
from editor_p6_try import BODY_PLACEHOLDER, paste_html, paste_image, press, type_text
from editor_p7_save import READ_JS, SAVE_WAIT_SECONDS, SCROLLER_JS, TEXT_COMPONENTS, _draft_count, _open_editor
from images_common import Renderer, check_svg, palette_roles, renderer, title_font_size, write_bytes_atomic
from jinja2 import Environment
from playwright.sync_api import BrowserContext, Dialog, Page, sync_playwright
from pydantic import BaseModel
from writer_common import (
    Block,
    DisclaimerBlock,
    DividerBlock,
    FactCheck,
    HeadingBlock,
    Illustration,
    ImageBlock,
    ListBlock,
    ParagraphBlock,
    Ping,
    PostDraft,
    QuoteBlock,
    Research,
    StickerBlock,
    TableBlock,
    banned_md,
    banned_reasons,
    call_metrics,
    load_banned,
    pick_variation,
    render_prompt,
    stream_json_runner,
    variation_md,
)

from blog_auto.agent.invoke import AgentRequest, AgentResult, invoke
from blog_auto.browser import chrome
from blog_auto.config import REPO_ROOT, Settings, StepConfig, load_settings
from blog_auto.publisher.guard import safe_click, safe_click_text

KST = ZoneInfo("Asia/Seoul")
EFFORTS = ("high", "xhigh")
# xhigh 는 생각을 더 써서 폭주 감지 상한(설정 write 2.0 USD)에 걸릴 수 있음 — 이 비교에서만 올림
XHIGH_BUDGET_USD = 4.0
TITLE_CARD_SIZE = 1080  # D47
TITLE_SHRINK_TRIES = 5
FORMAT_LABELS = {"policy": "정책 정보", "economy": "경제 정보", "finance": "재테크 정보"}
LINK_CHECK_AGENT = "blog-auto-linkcheck/0.1"
TABLE_BORDER = "border:1px solid #333"
HEADING_WAIT_SECONDS = 1
DIGIT = re.compile(r"\d")


def _today() -> str:
    return datetime.now(KST).date().isoformat()


def _stamp() -> str:
    return datetime.now(KST).strftime("%Y%m%d-%H%M%S")


def _write_text(path: Path, text: str) -> None:
    write_bytes_atomic(path, text.encode("utf-8"))


def _write_json(path: Path, value: Any) -> None:
    _write_text(path, json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")


def _normalize(line: str) -> str:
    return " ".join(line.split())


# ---------------------------------------------------------------- 에이전트 호출


@dataclass
class Calls:
    ctx: PocContext
    raw_dir: Path
    records: list[dict[str, Any]] = field(default_factory=list)

    def call[T: BaseModel](
        self, name: str, step: StepConfig, prompt: str, output_model: type[T], *, label: str | None = None
    ) -> AgentResult[T]:
        session_id = uuid.uuid4()
        result = invoke(
            AgentRequest(
                prompt=prompt, step=step, session_id=session_id, raw_path=self.raw_dir / f"{name}-{session_id}.json"
            ),
            output_model,
            agent=self.ctx.settings.agent,
            environ=os.environ,
            known_secrets=self.ctx.secrets,
            runner=stream_json_runner,
        )
        self.records.append(call_metrics(name, step, result) | {"label": label})
        return result


def _cheap_step(settings: Settings) -> StepConfig:
    return settings.agent.steps.select.model_copy(
        update={"effort": "low", "tools": (), "budget_usd": 0.5, "max_turns": 3}
    )


def _five_hour(record: dict[str, Any]) -> float | None:
    rate = record.get("rate_limit") or {}
    value = rate.get("five_hour")
    return float(value) if isinstance(value, int | float) else None


USAGE_DIR = OUT_DIR / "usage"
PING_PROMPT = "ok 를 true 로 답한다."


def _percent(value: Any) -> str:
    return f"{round(value * 100)}%" if isinstance(value, int | float) else "?"


def _kst_time(epoch: Any) -> str:
    return datetime.fromtimestamp(epoch, KST).strftime("%m-%d %H:%M") if isinstance(epoch, int | float) else "?"


def _usage_line(record: dict[str, Any]) -> str:
    rate = record.get("rate_limit")
    if not rate:
        return f"사용률을 받지 못했습니다 (실패 {record['failure']}) — 원문 {record['raw']}"
    return (
        f"5시간 {_percent(rate.get('five_hour'))} (초기화 {_kst_time(rate.get('five_hour_resets_at'))}) · "
        f"7일 {_percent(rate.get('seven_day'))} (초기화 {_kst_time(rate.get('seven_day_resets_at'))})"
    )


def usage() -> None:
    ctx = prepare()
    calls = Calls(ctx, USAGE_DIR)
    calls.call("usage", _cheap_step(ctx.settings), PING_PROMPT, Ping)
    print(f"지금 — {_usage_line(calls.records[-1])}")


# ---------------------------------------------------------------- smoke


SMOKE_PROMPTS = {
    "research": (
        "아래 JSON 스키마에 맞는 예시 객체 하나를 만든다. "
        "스키마 점검용이라 내용은 짧은 가짜 예시면 되고 웹을 찾지 않는다. "
        "sources 2개(url 은 https://www.example.com/a, https://www.example.com/b), facts 2개, 나머지 목록은 1개씩."
    ),
    "write": (
        "아래 JSON 스키마에 맞는 예시 객체 하나를 만든다. 스키마 점검용이라 내용은 짧은 가짜 예시면 된다. "
        "blocks 에는 heading, paragraph, list, quote, divider, table, image, sticker, disclaimer 를 "
        "이 순서로 하나씩 모두 넣는다. "
        "sources 1개(url 은 https://www.example.com/a)."
    ),
}
ALL_BLOCK_TYPES = {"heading", "paragraph", "list", "quote", "divider", "table", "image", "sticker", "disclaimer"}


def smoke() -> None:
    ctx = prepare()
    run_dir = OUT_DIR / f"e2e-smoke-{_stamp()}"
    calls = Calls(ctx, run_dir / "raw")
    step = _cheap_step(ctx.settings)
    research = calls.call("smoke-research", step, SMOKE_PROMPTS["research"], Research)
    draft = calls.call("smoke-write", step, SMOKE_PROMPTS["write"], PostDraft)
    found = {block.type for block in draft.output.blocks} if draft.output else set()
    summary = {
        "research_ok": research.output is not None,
        "write_ok": draft.output is not None,
        "block_types_missing": sorted(ALL_BLOCK_TYPES - found),
        "calls": calls.records,
    }
    _write_json(run_dir / "summary.json", summary)
    for record in calls.records:
        print(f"{record['step']}: failure={record['failure']} detail={record['detail'][:300]!r}")
        print(f"  한도 사용률: {record['rate_limit']}")
    print(f"작성 모델의 블록 종류 중 빠진 것: {summary['block_types_missing']}")
    print(f"요약: {run_dir / 'summary.json'}")


# ---------------------------------------------------------------- 검사 (최소 — 운영 게이트는 07)


def check_urls(urls: Sequence[str], timeout: float, cache: dict[str, str]) -> dict[str, str]:
    with httpx.Client(follow_redirects=True, timeout=timeout, headers={"User-Agent": LINK_CHECK_AGENT}) as client:
        for url in urls:
            if url not in cache:
                cache[url] = _url_status(client, url)
    return {url: cache[url] for url in urls}


def _url_status(client: httpx.Client, url: str) -> str:
    try:
        response = client.head(url)
        if response.status_code < 400:
            return "ok"
        # HEAD 를 받지 않는 서버가 있어 GET 으로 다시 본다 (DESIGN §7.3)
        with client.stream("GET", url) as streamed:
            code = streamed.status_code
    except httpx.ConnectError as exc:
        return f"unreachable: {exc}"
    except httpx.HTTPError as exc:
        return f"warn: {type(exc).__name__}: {exc}"
    if code < 400:
        return "ok"
    if code in (404, 410):
        return f"missing: HTTP {code}"
    # 401 · 403 · 429 · 5xx — 봇을 막는 공공 누리집이 있어 있는 페이지로 본다
    return f"warn: HTTP {code}"


def block_lines(block: Block) -> list[str]:
    """에디터에 글자로 보여야 할 줄 — 대조 기준이자 금지 표현 · 길이 검사 대상."""
    if isinstance(block, ParagraphBlock | DisclaimerBlock):
        lines = block.text.split("\n")
    elif isinstance(block, HeadingBlock | QuoteBlock):
        lines = [block.text]
    elif isinstance(block, ListBlock):
        lines = list(block.items)
    elif isinstance(block, TableBlock) and block.render == "native":
        lines = [*block.headers, *(cell for row in block.rows for cell in row)]
    else:
        lines = []
    return [normalized for line in lines if (normalized := _normalize(line))]


def body_length(draft: PostDraft) -> int:
    # 표 · 이미지 제외, 공백 포함
    return sum(len(line) for block in draft.blocks if not isinstance(block, TableBlock) for line in block_lines(block))


def _same_url(url: str) -> str:
    return url.rstrip("/")


def gate_draft(
    draft: PostDraft,
    research: Research,
    settings: Settings,
    fmt: str,
    rules: dict[str, Any],
    url_cache: dict[str, str],
) -> dict[str, Any]:
    failures: list[str] = []
    warnings: list[str] = []
    all_text = "\n".join([draft.title, *(line for block in draft.blocks for line in block_lines(block))])
    failures += banned_reasons(all_text, rules)

    research_urls = {_same_url(str(source.url)) for source in research.sources}
    statuses = check_urls([str(source.url) for source in draft.sources], settings.gates.url_timeout_seconds, url_cache)
    source_ids = {source.id for source in draft.sources}
    for source in draft.sources:
        url = str(source.url)
        if _same_url(url) not in research_urls:
            failures.append(f"리서치에 없는 출처를 넣었습니다: {source.id} {url} — 리서치의 출처만 쓰세요")
        status = statuses[url]
        if status.startswith(("missing", "unreachable")):
            failures.append(
                f"출처 {source.id} 를 열 수 없습니다({status}) — 이 출처와 그 출처에만 기댄 내용을 빼세요: {url}"
            )
        elif status != "ok":
            warnings.append(f"출처 {source.id} 확인 보류({status}): {url}")

    for index, block in enumerate(draft.blocks):
        ids = getattr(block, "source_ids", None)
        if isinstance(ids, list):
            unknown = [source_id for source_id in ids if source_id not in source_ids]
            if unknown:
                failures.append(f"블록 {index}({block.type}): sources 에 없는 source_ids {unknown}")
            if not ids and any(DIGIT.search(line) for line in block_lines(block)):
                warnings.append(f"블록 {index}({block.type}): 숫자가 있는데 source_ids 가 비어 있습니다")
        if isinstance(block, ImageBlock) and block.kind == "chart":
            failures.append(f"블록 {index}: 쓸 수 있는 차트 데이터가 없는데 chart 이미지를 넣었습니다 — 빼세요")
    illustrations = sum(isinstance(block, ImageBlock) and block.kind == "illustration" for block in draft.blocks)
    if illustrations > settings.writer.illustration_max:
        failures.append(f"일러스트가 {illustrations}개 — 최대 {settings.writer.illustration_max}개")
    if fmt == "finance" and not (draft.blocks and isinstance(draft.blocks[-1], DisclaimerBlock)):
        failures.append("finance 형식은 마지막 블록이 disclaimer 여야 합니다")
    failures += [f"블록 순서: {reason}" for reason in editor_plan(draft.blocks, set()).reasons]

    length = body_length(draft)
    if not settings.writer.length_min <= length <= settings.writer.length_max:
        warnings.append(f"본문 {length}자 — 범위 {settings.writer.length_min} ~ {settings.writer.length_max} 밖")
    return {"failures": failures, "warnings": warnings, "body_length": length, "url_status": statuses}


# ---------------------------------------------------------------- 에디터 동작 계획 (브라우저 전에 모양을 본다)


@dataclass(frozen=True)
class Paste:
    html: str
    text: str
    enter_before: bool
    left_first: bool
    heading_last: bool  # 붙여넣은 뒤 마지막 문단을 「소제목」으로


@dataclass(frozen=True)
class TypeHeading:
    text: str
    enter_before: bool
    left_first: bool


@dataclass(frozen=True)
class PasteImage:
    key: str  # post.json 의 images 키 — "title_card" 또는 블록 번호


Action = Paste | TypeHeading | PasteImage
Cursor = Literal["fresh", "text", "heading", "center"]


@dataclass(frozen=True)
class EditorPlan:
    actions: list[Action]
    reasons: list[str]


def _paragraph_html(block: ParagraphBlock | DisclaimerBlock) -> str:
    center = isinstance(block, ParagraphBlock) and block.align == "center"
    style = ' style="text-align:center"' if center else ""
    return "".join(f"<p{style}>{html.escape(line)}</p>" for line in block_lines(block))


def _structural_html(block: ListBlock | QuoteBlock | TableBlock) -> str:
    if isinstance(block, ListBlock):
        tag = "ol" if block.ordered else "ul"
        return f"<{tag}>" + "".join(f"<li>{html.escape(item)}</li>" for item in block.items) + f"</{tag}>"
    if isinstance(block, QuoteBlock):
        return f"<blockquote>{html.escape(block.text)}</blockquote>"
    # 셀마다 테두리 inline style 이 있어야 테두리가 보임 (03 P6)
    cell = f'style="{TABLE_BORDER}"'
    head = "<tr>" + "".join(f"<th {cell}>{html.escape(header)}</th>" for header in block.headers) + "</tr>"
    rows = "".join(
        "<tr>" + "".join(f"<td {cell}>{html.escape(value)}</td>" for value in row) + "</tr>" for row in block.rows
    )
    return f'<table style="border-collapse:collapse;{TABLE_BORDER}">{head}{rows}</table>'


def _left_paragraph(block: Block | None) -> TypeGuard[ParagraphBlock | DisclaimerBlock]:
    if isinstance(block, DisclaimerBlock):
        return True
    return isinstance(block, ParagraphBlock) and block.align == "left"


def editor_plan(blocks: Sequence[Block], skip: set[int]) -> EditorPlan:
    """블록 → 에디터 동작. 03 에서 시험한 모양만 만들고, 아니면 사유를 모은다 (DESIGN §7.6, poc/editor_notes.md).

    시험한 모양: 문단 붙여넣기 · (목록 | 인용구 | 표) + 뒤 문단 · 문단 + 구분선 + 문단 · 키 입력 뒤 「소제목」 ·
    가운데 정렬 뒤 새 문단은 Ctrl+⌥+L · 이미지는 문단 뒤에 앞뒤 Enter 없이. 첫 동작(제목 카드) 뒤 커서는 빈 문단이다.
    """
    items = [(index, block) for index, block in enumerate(blocks) if index not in skip]
    actions: list[Action] = []
    reasons: list[str] = []
    cursor: Cursor = "fresh"
    position = 0
    while position < len(items):
        index, block = items[position]
        if isinstance(block, StickerBlock):
            reasons.append(f"블록 {index}: 스티커 — sticker_map 이 비어 넣을 수 없습니다")
            position += 1
            continue
        if isinstance(block, ImageBlock) or (isinstance(block, TableBlock) and block.render == "image"):
            if cursor != "text":
                reasons.append(f"블록 {index}({block.type}): 이미지는 왼쪽 정렬 문단 바로 뒤에만")
            actions.append(PasteImage(str(index)))
            cursor = "fresh"
            position += 1
            continue
        if isinstance(block, DividerBlock):
            reasons.append(f"블록 {index}: divider 는 왼쪽 정렬 문단 바로 뒤에만")
            position += 1
            continue
        enter_before, left_first = cursor != "fresh", cursor == "center"
        if isinstance(block, HeadingBlock):
            actions.append(TypeHeading(block.text, enter_before, left_first))
            cursor = "heading"
            position += 1
            continue

        parts: list[str] = []
        lines: list[str] = []
        heading_last = False
        center = False
        if isinstance(block, ListBlock | QuoteBlock | TableBlock):
            parts.append(_structural_html(block))
            lines += block_lines(block)
            position += 1
            following = items[position][1] if position < len(items) else None
            if not _left_paragraph(following):
                reasons.append(f"블록 {index}({block.type}) 바로 뒤가 왼쪽 정렬 문단이 아닙니다")
            else:
                parts.append(_paragraph_html(following))
                lines += block_lines(following)
                position += 1
        elif isinstance(block, ParagraphBlock | DisclaimerBlock):
            if not block_lines(block):
                reasons.append(f"블록 {index}: 빈 문단")
            parts.append(_paragraph_html(block))
            lines += block_lines(block)
            center = isinstance(block, ParagraphBlock) and block.align == "center"
            position += 1
        else:
            raise RuntimeError(f"내부 불변조건 위반 — 처리하지 않은 블록 종류: {block.type!r}")

        # 구분선은 앞 문단 · 뒤 문단(또는 소제목)과 한 번에 — 시험한 모양 「<p>앞</p><hr><p>뒤</p>」
        while not center and position < len(items) and isinstance(items[position][1], DividerBlock):
            divider_index = items[position][0]
            following = items[position + 1][1] if position + 1 < len(items) else None
            if isinstance(following, HeadingBlock):
                parts += ["<hr>", f"<p>{html.escape(following.text)}</p>"]
                lines.append(_normalize(following.text))
                heading_last = True
                position += 2
                break
            if _left_paragraph(following):
                parts += ["<hr>", _paragraph_html(following)]
                lines += block_lines(following)
                position += 2
                continue
            reasons.append(f"블록 {divider_index}: divider 바로 뒤가 왼쪽 정렬 문단 · 소제목이 아닙니다")
            position += 1
            break
        actions.append(Paste("".join(parts), "\n".join(lines), enter_before, left_first, heading_last))
        cursor = "heading" if heading_last else "center" if center else "text"
    return EditorPlan(actions, reasons)


def expected_body(blocks: Sequence[Block], skip: set[int]) -> dict[str, Any]:
    kept = [block for index, block in enumerate(blocks) if index not in skip]
    images = 1 + sum(
        isinstance(block, ImageBlock) or (isinstance(block, TableBlock) and block.render == "image") for block in kept
    )
    return {
        "lines": [line for block in kept for line in block_lines(block)],
        "components": {
            "se-sectionTitle": sum(isinstance(block, HeadingBlock) for block in kept),
            "se-quotation": sum(isinstance(block, QuoteBlock) for block in kept),
            "se-horizontalLine": sum(isinstance(block, DividerBlock) for block in kept),
            "se-table": sum(isinstance(block, TableBlock) and block.render == "native" for block in kept),
            "se-image": images,
            "se-sticker": 0,
        },
    }


# ---------------------------------------------------------------- generate


@dataclass(frozen=True)
class Topic:
    keyword: str
    fmt: str
    intent: str


def _write_variables(
    settings: Settings, topic: Topic, research: Research, variation: dict[str, str], rules: dict[str, Any]
) -> dict[str, Any]:
    packs = REPO_ROOT / "style_packs"
    sticker_map = json.loads((packs / settings.style.tone / "sticker_map.json").read_text(encoding="utf-8"))
    # 매핑이 있는 감정만 — 없으면 쓰지 못함 (sticker_missing = "skip")
    emotions = [emotion for emotion in sticker_map["emotions"] if sticker_map["map"].get(emotion)]
    return {
        "today": _today(),
        "keyword": topic.keyword,
        "format": topic.fmt,
        "search_intent": topic.intent,
        "research_json": research.model_dump_json(indent=2),
        "tone_md": (packs / settings.style.tone / "tone.md").read_text(encoding="utf-8"),
        "format_md": (packs / settings.style.format_pack / "formats" / f"{topic.fmt}.md").read_text(encoding="utf-8"),
        "variation": variation_md(variation),
        "sticker_emotions": json.dumps(emotions, ensure_ascii=False),
        # 수집(06) · ECOS 전이라 차트 데이터가 없다
        "chart_data_json": "[]",
        "table_render": settings.images.table_render,
        "illustration_max": settings.writer.illustration_max,
        "banned_md": banned_md(rules),
        "length_min": settings.writer.length_min,
        "length_max": settings.writer.length_max,
        "rewrite_feedback": "",
        "previous_draft_json": "",
    }


def _research(calls: Calls, settings: Settings, topic: Topic, run_dir: Path) -> Research:
    prompt = render_prompt(
        "research.md",
        today=_today(),
        keyword=topic.keyword,
        format=topic.fmt,
        search_intent=topic.intent,
        official_domains=", ".join(settings.writer.official_domains),
    )
    result = calls.call("research", settings.agent.steps.research, prompt, Research)
    if result.output is None:
        raise SystemExit(f"리서치 실패({result.failure}) — {result.detail} · 원문 {result.raw_path}")
    _write_json(run_dir / "research.json", result.output.model_dump(mode="json"))
    return result.output


def _research_notes(research: Research, settings: Settings, url_cache: dict[str, str]) -> dict[str, Any]:
    official = [
        str(source.url)
        for source in research.sources
        if any((source.url.host or "").endswith(domain.lstrip(".")) for domain in settings.writer.official_domains)
    ]
    return {
        "distinct_queries": len(set(research.queries)),
        "sources": len(research.sources),
        "official_by_domain": len(official),
        "facts": len(research.facts),
        "unverified": len(research.unverified),
        "conflicts": len(research.conflicts),
        "url_status": check_urls(
            [str(source.url) for source in research.sources], settings.gates.url_timeout_seconds, url_cache
        ),
    }


def _draw(
    calls: Calls, settings: Settings, label: str, draft: PostDraft, post_dir: Path
) -> tuple[dict[str, str], dict[int, str]]:
    """일러스트 블록마다 SVG 를 받아 검사 → 통과한 것만 남긴다. 실패한 블록은 생략한다 (DESIGN §7.3)."""
    svgs: dict[str, str] = {}
    skipped: dict[int, str] = {}
    for index, block in enumerate(draft.blocks):
        if isinstance(block, ImageBlock) and block.kind == "chart":
            skipped[index] = "차트 데이터 없음"
        if not (isinstance(block, ImageBlock) and block.kind == "illustration"):
            continue
        prompt = render_prompt(
            "illustration.md",
            description=block.spec,
            width=settings.images.width,
            height=settings.images.height,
            palette=", ".join(settings.images.palette),
            font_family=settings.images.font_family,
        )
        result = calls.call(
            f"illustration-{label}-{index}", settings.agent.steps.illustration, prompt, Illustration, label=label
        )
        if result.output is None:
            skipped[index] = f"일러스트 실패({result.failure})"
            continue
        _write_text(post_dir / "images" / f"block-{index}-illustration.svg", result.output.svg)
        reasons = check_svg(result.output.svg)
        if reasons:
            skipped[index] = f"SVG 검사 실패: {reasons}"
            continue
        svgs[str(index)] = result.output.svg
    return svgs, skipped


def _render(
    chrome_renderer: Renderer,
    settings: Settings,
    topic: Topic,
    draft: PostDraft,
    svgs: dict[str, str],
    post_dir: Path,
) -> dict[str, str]:
    colors = palette_roles(settings)
    images_dir = post_dir / "images"
    now = datetime.now(KST)
    title_size = title_font_size(draft.title, TITLE_CARD_SIZE)
    # 제목이 길어 넘치면 글자를 줄여 다시 그림 — 끝내 넘치면 멈춤 (잘린 대표 이미지로 저장하지 않게)
    for _ in range(TITLE_SHRINK_TRIES):
        card = chrome_renderer.render_template(
            "title_card.html",
            images_dir / "title-card.png",
            width=TITLE_CARD_SIZE,
            height=TITLE_CARD_SIZE,
            title=draft.title,
            title_size=title_size,
            label=FORMAT_LABELS[topic.fmt],
            footnote=f"{now.year}년 {now.month}월 기준",
            colors=colors,
        )
        if not card.overflow:
            break
        title_size = round(title_size * 0.9)
    else:
        raise SystemExit(f"제목이 제목 카드 밖으로 넘칩니다(글자 {title_size}px 까지 줄임) — {images_dir}")
    images = {"title_card": "images/title-card.png"}
    for key, svg in svgs.items():
        rendered = chrome_renderer.render_svg(svg, images_dir / f"block-{key}-illustration.png")
        images[key] = str(rendered.path.relative_to(post_dir))
    for index, block in enumerate(draft.blocks):
        if isinstance(block, TableBlock) and block.render == "image":
            rendered = chrome_renderer.render_template(
                "table.html",
                images_dir / f"block-{index}-table.png",
                width=settings.images.width,
                height=settings.images.height,
                headers=block.headers,
                rows=block.rows,
                caption=block.caption or "",
                colors=colors,
            )
            images[str(index)] = str(rendered.path.relative_to(post_dir))
    return images


PREVIEW = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>미리보기 {{ label }} — {{ post.title }}</title>
<style>
body { max-width: 720px; margin: 40px auto; padding: 0 16px; color: #222; line-height: 1.8;
       font-family: -apple-system, "Apple SD Gothic Neo", sans-serif; }
img { max-width: 100%; display: block; margin: 16px auto; }
table { border-collapse: collapse; width: 100%; } th, td { border: 1px solid #333; padding: 6px 10px; }
blockquote { border-left: 4px solid #ccc; margin: 16px 0; padding: 4px 16px; color: #555; }
h2 { margin-top: 40px; } .center { text-align: center; } hr { margin: 32px 0; }
.meta { background: #f5f5f5; padding: 12px 16px; border-radius: 8px; font-size: 14px; color: #555; }
.skipped { color: #b00; font-size: 13px; } .disclaimer { color: #777; font-size: 14px; }
</style></head><body>
<p class="meta">미리보기 {{ label }} · {{ post.keyword }} · {{ post.format }} · 검색 의도: {{ post.search_intent }}</p>
<h1>{{ post.title }}</h1>
<img src="{{ post.images.title_card }}" alt="제목 카드">
{% for block in draft.blocks %}{% set key = loop.index0 | string %}
{% if loop.index0 in skipped %}<p class="skipped">[생략된 블록 {{ loop.index0 }} — {{ skipped[loop.index0] }}]</p>
{% elif block.type == "heading" %}<h2>{{ block.text }}</h2>
{% elif block.type == "paragraph" %}
  {% for line in block.text.split("\\n") if line.strip() %}
  <p{% if block.align == "center" %} class="center"{% endif %}>{{ line }}</p>
  {% endfor %}
{% elif block.type == "list" %}
  {% set tag = "ol" if block.ordered else "ul" %}
  <{{ tag }}>{% for item in block.items %}<li>{{ item }}</li>{% endfor %}</{{ tag }}>
{% elif block.type == "quote" %}<blockquote>{{ block.text }}</blockquote>
{% elif block.type == "divider" %}<hr>
{% elif block.type == "table" and key in post.images %}<img src="{{ post.images[key] }}" alt="표">
{% elif block.type == "table" %}
  <table><tr>{% for h in block.headers %}<th>{{ h }}</th>{% endfor %}</tr>
  {% for row in block.rows %}<tr>{% for c in row %}<td>{{ c }}</td>{% endfor %}</tr>{% endfor %}</table>
{% elif block.type == "image" %}<img src="{{ post.images[key] }}" alt="{{ block.alt }}">
{% elif block.type == "disclaimer" %}
  {% for line in block.text.split("\\n") if line.strip() %}<p class="disclaimer">{{ line }}</p>{% endfor %}
{% endif %}{% endfor %}
<div class="meta">
<p><b>요약</b> {{ post.summary }}</p>
<p><b>태그</b> {{ post.tags | join(", ") }}</p>
<p><b>제목 후보</b> {{ post.title_candidates | join(" / ") }}</p>
<p><b>구성 변주</b><br>{% for name, choice in post.variation.items() %}{{ name }}: {{ choice }}<br>{% endfor %}</p>
<p><b>검사 경고</b><br>{% for warning in gate.warnings %}{{ warning }}<br>{% else %}없음{% endfor %}</p>
</div>
</body></html>
"""


def _assemble(
    post_dir: Path,
    label: str,
    topic: Topic,
    settings: Settings,
    draft: PostDraft,
    variation: dict[str, str],
    images: dict[str, str],
    skipped: dict[int, str],
    gate: dict[str, Any],
) -> None:
    post = draft.model_dump(mode="json") | {
        "keyword": topic.keyword,
        "format": topic.fmt,
        "search_intent": topic.intent,
        "tone": settings.style.tone,
        "variation": variation,
        "images": images,
        "skipped_blocks": {str(index): reason for index, reason in skipped.items()},
        "created_at": datetime.now(KST).isoformat(timespec="seconds"),
    }
    _write_json(post_dir / "post.json", post)
    page = (
        Environment(autoescape=True)
        .from_string(PREVIEW)
        .render(label=label, post=post, draft=draft, skipped=skipped, gate=gate)
    )
    _write_text(post_dir / "preview.html", page)


def _write_and_check(
    calls: Calls,
    settings: Settings,
    topic: Topic,
    research: Research,
    variables: dict[str, Any],
    label: str,
    effort: str,
    rules: dict[str, Any],
    url_cache: dict[str, str],
    post_dir: Path,
) -> tuple[PostDraft | None, dict[str, Any]]:
    base = settings.agent.steps.write
    step = base.model_copy(
        update={"effort": effort, "budget_usd": XHIGH_BUDGET_USD if effort == "xhigh" else base.budget_usd}
    )
    result = calls.call(f"write-{label}", step, render_prompt("write.md", **variables), PostDraft, label=label)
    if result.output is None:
        return None, {"write_failure": f"{result.failure} — {result.detail}"}
    draft = result.output
    _write_json(post_dir / "draft.json", draft.model_dump(mode="json"))
    gate = gate_draft(draft, research, settings, topic.fmt, rules, url_cache)
    record: dict[str, Any] = {"first": gate}
    if gate["failures"]:
        # 재작성은 비교를 위해 같은 effort 로 (설정의 rewrite 단계 대신)
        feedback = "\n".join(f"- {reason}" for reason in gate["failures"])
        prompt = render_prompt(
            "write.md",
            **(variables | {"rewrite_feedback": feedback, "previous_draft_json": draft.model_dump_json(indent=2)}),
        )
        rewritten = calls.call(f"rewrite-{label}", step, prompt, PostDraft, label=label)
        if rewritten.output is None:
            record["rewrite_failure"] = f"{rewritten.failure} — {rewritten.detail}"
            return None, record
        draft = rewritten.output
        _write_json(post_dir / "draft-rewrite.json", draft.model_dump(mode="json"))
        record["rewrite"] = gate_draft(draft, research, settings, topic.fmt, rules, url_cache)
    return draft, record


def generate(topic: Topic) -> None:
    ctx = prepare()
    settings = ctx.settings
    run_dir = OUT_DIR / f"e2e-{_stamp()}"
    calls = Calls(ctx, run_dir / "raw")
    rules = load_banned()
    url_cache: dict[str, str] = {}

    calls.call("before", _cheap_step(settings), PING_PROMPT, Ping)
    before = calls.records[-1]
    print(f"실행 전 — {_usage_line(before)}", flush=True)
    research = _research(calls, settings, topic, run_dir)
    notes = _research_notes(research, settings, url_cache)
    print(f"리서치 끝 — {json.dumps({k: v for k, v in notes.items() if k != 'url_status'}, ensure_ascii=False)}")

    variation = pick_variation(
        REPO_ROOT / "style_packs" / settings.style.format_pack / "formats" / "variations.toml", random.Random()
    )
    variables = _write_variables(settings, topic, research, variation, rules)
    efforts = list(EFFORTS)
    random.SystemRandom().shuffle(efforts)
    key = dict(zip(("A", "B"), efforts, strict=True))

    labels: dict[str, Any] = {}
    for label, effort in key.items():
        post_dir = run_dir / f"post-{label}"
        print(f"작성 {label} …", flush=True)
        draft, gates = _write_and_check(
            calls, settings, topic, research, variables, label, effort, rules, url_cache, post_dir
        )
        final_gate = gates.get("rewrite", gates.get("first", {}))
        labels[label] = {"gates": gates}
        if draft is None or final_gate.get("failures"):
            print(f"작성 {label}: 검사를 통과하지 못했습니다 — {post_dir}", flush=True)
            _write_json(post_dir / "gate.json", gates)
            continue
        svgs, skipped = _draw(calls, settings, label, draft, post_dir)
        with renderer(settings) as chrome_renderer:
            images = _render(chrome_renderer, settings, topic, draft, svgs, post_dir)
        _assemble(post_dir, label, topic, settings, draft, variation, images, skipped, final_gate)
        _write_json(post_dir / "gate.json", gates)
        labels[label] |= {"preview": str(post_dir / "preview.html"), "skipped": skipped}
        rewritten = "재작성 1회 뒤 " if "rewrite" in gates else ""
        print(f"작성 {label}: {rewritten}검사 통과, 경고 {len(final_gate['warnings'])}건 — {post_dir / 'preview.html'}")

    # 마지막 호출의 rate_limit_event 는 그 호출 도중에 와서 끝까지 쓴 양이 덜 들어갈 수 있음 → 따로 한 번 더
    calls.call("after", _cheap_step(settings), PING_PROMPT, Ping)
    after = calls.records[-1]
    unblinded = [record for record in calls.records if record["label"] is None]
    _write_json(
        run_dir / "summary.json",
        {
            "topic": asdict(topic),
            "variation": variation,
            "research": notes,
            "labels": labels,
            "usage": {"before": before["rate_limit"], "after": after["rate_limit"]},
            "calls": unblinded,
        },
    )
    # 비교를 마칠 때까지 열지 않는다 — 작성 호출의 사용량으로도 effort 가 드러남
    _write_json(run_dir / "blind-key.json", {"key": key, "calls": calls.records})
    print(f"실행 전 — {_usage_line(before)}")
    print(f"실행 후 — {_usage_line(after)}")
    print("A · B 가 어느 effort 인지와 작성 단계 사용량은 비교를 마친 뒤 reveal 로 봅니다")
    print(f"결과: {run_dir}")


def reveal(run_dir: Path) -> None:
    blind = json.loads((run_dir / "blind-key.json").read_text(encoding="utf-8"))
    print(f"A = {blind['key']['A']}, B = {blind['key']['B']}")
    previous: float | None = None
    for record in blind["calls"]:
        five = _five_hour(record)
        delta = None if five is None or previous is None else round(five - previous, 4)
        usage = {
            model: (values.get("inputTokens"), values.get("outputTokens"), values.get("cacheReadInputTokens"))
            for model, values in record["model_usage"].items()
        }
        print(
            f"{record['step']:<22} {record['model']} · {record['effort']:<6} "
            f"{record['duration_seconds'] or 0:7.1f}초  5시간 {five} (증가 {delta})  "
            f"7일 {(record.get('rate_limit') or {}).get('seven_day')}  "
            f"비용 {record['total_cost_usd']}  토큰(입력 · 출력 · 캐시 읽기) {usage}  실패 {record['failure']}"
        )
        previous = five if five is not None else previous


FACTCHECK_EFFORT = "xhigh"


def factcheck(run_dir: Path) -> None:
    """작성 단계와 다른 세션에서 글을 리서치와 맞대 본다 — 앞뒤 싼 호출의 사용률 차이로 글마다 사용량을 잰다."""
    ctx = prepare()
    settings = ctx.settings
    research = Research.model_validate_json((run_dir / "research.json").read_text(encoding="utf-8"))
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    topic = Topic(**summary["topic"])
    topic_policy = (REPO_ROOT / "agent" / "rules" / "topic_policy.md").read_text(encoding="utf-8")
    step = settings.agent.steps.write.model_copy(update={"effort": FACTCHECK_EFFORT, "budget_usd": XHIGH_BUDGET_USD})
    calls = Calls(ctx, run_dir / "raw")
    calls.call("factcheck-ping-start", _cheap_step(settings), PING_PROMPT, Ping)
    previous = calls.records[-1]
    for post_dir in sorted(run_dir.glob("post-*")):
        label = post_dir.name.removeprefix("post-")
        draft = PostDraft.model_validate_json((post_dir / "post.json").read_text(encoding="utf-8"))
        # 모델이 블록 번호를 직접 세다 틀리지 않게 번호를 붙여 넘김
        numbered = draft.model_dump(mode="json")
        numbered["blocks"] = [{"index": index, **block} for index, block in enumerate(numbered["blocks"])]
        prompt = render_prompt(
            "factcheck.md",
            today=_today(),
            keyword=topic.keyword,
            format=topic.fmt,
            search_intent=topic.intent,
            research_json=research.model_dump_json(indent=2),
            draft_json=json.dumps(numbered, ensure_ascii=False, indent=2),
            topic_policy=topic_policy,
        )
        result = calls.call(f"factcheck-{label}", step, prompt, FactCheck, label=label)
        checked = calls.records[-1]
        calls.call(f"factcheck-ping-after-{label}", _cheap_step(settings), PING_PROMPT, Ping)
        after = calls.records[-1]
        before_five, after_five = _five_hour(previous), _five_hour(after)
        delta = None if before_five is None or after_five is None else round(after_five - before_five, 4)
        _write_json(
            post_dir / "factcheck.json",
            {
                "result": result.output.model_dump(mode="json") if result.output else None,
                "call": checked,
                "five_hour_delta": delta,
                "usage_after": after["rate_limit"],
            },
        )
        print(
            f"{label}: failure={result.failure} 5시간 증가 {delta} 비용 {checked['total_cost_usd']} "
            f"시간 {checked['duration_seconds'] or 0:.0f}초"
        )
        if result.output is not None:
            print(f"  판정 {result.output.verdict} — {len(result.output.findings)}건")
            for finding in result.output.findings:
                print(f"  [{finding.severity} · {finding.kind} · 블록 {finding.block_index}] {finding.quote}")
                print(f"      이유: {finding.reason}")
                print(f"      고칠 방향: {finding.fix}")
        previous = after
    print(f"끝 — {_usage_line(previous)}")


# ---------------------------------------------------------------- 에디터 (build · shots · save · verify)


@dataclass(frozen=True)
class LoadedPost:
    post_dir: Path
    draft: PostDraft
    images: dict[str, Path]
    skip: set[int]
    plan: EditorPlan
    expected: dict[str, Any]


def _load_post(post_dir: Path) -> LoadedPost:
    post = json.loads((post_dir / "post.json").read_text(encoding="utf-8"))
    draft = PostDraft.model_validate(post)
    skip = {int(index) for index in post["skipped_blocks"]}
    images = {key: post_dir / relative for key, relative in post["images"].items()}
    missing = [str(path) for path in images.values() if not path.is_file()]
    if missing:
        raise SystemExit(f"이미지 파일이 없습니다: {missing}")
    return LoadedPost(post_dir, draft, images, skip, editor_plan(draft.blocks, skip), expected_body(draft.blocks, skip))


def _make_heading(page: Page, settings: Settings) -> None:
    pause(settings)
    safe_click(page, "문단 서식 변경", settings.publisher)
    time.sleep(HEADING_WAIT_SECONDS)
    pause(settings)
    safe_click(page, "소제목", settings.publisher)


def _run_action(page: Page, settings: Settings, action: Action, images: dict[str, Path]) -> None:
    if isinstance(action, PasteImage):
        paste_image(page, settings, images[action.key])
        return
    if action.enter_before:
        press(page, settings, "Enter")
    if action.left_first:
        # 가운데 정렬은 다음 문단으로 이어지고 붙여넣기로는 안 되돌아감 (03 P6)
        press(page, settings, "Control+Alt+KeyL")
    if isinstance(action, TypeHeading):
        type_text(page, settings, action.text)
        _make_heading(page, settings)
        return
    paste_html(page, settings, action.html, action.text)
    if action.heading_last:
        _make_heading(page, settings)


def compare(page: Page, title: str, expected: dict[str, Any]) -> dict[str, Any]:
    components: list[dict[str, Any]] = page.evaluate(READ_JS)
    actual_title = next((c["text"].strip() for c in components if c["kind"] == "se-documentTitle"), None)
    lines = [
        _normalize(line)
        for c in components
        if c["kind"] in TEXT_COMPONENTS and c["kind"] != "se-documentTitle"
        for line in c["text"].splitlines()
        if line.strip()
    ]
    counts = {kind: sum(1 for c in components if c["kind"] == kind) for kind in expected["components"]}
    first_diff = next(
        (
            {"index": i, "expected": e, "actual": a}
            for i, (e, a) in enumerate(zip(expected["lines"], lines, strict=False))
            if e != a
        ),
        None,
    )
    return {
        "title": {"expected": title, "actual": actual_title, "same": actual_title == title},
        "lines": {
            "same": lines == expected["lines"],
            "expected_count": len(expected["lines"]),
            "actual_count": len(lines),
            "first_diff": first_diff,
            "expected": expected["lines"],
            "actual": lines,
        },
        "components": {"expected": expected["components"], "actual": counts, "same": counts == expected["components"]},
        "order": [c["kind"] for c in components],
        "align": {i: c["align"] for i, c in enumerate(components) if c["align"]},
    }


def _all_same(result: dict[str, Any]) -> bool:
    return all(result[key]["same"] for key in ("title", "lines", "components"))


def _post_page(context: BrowserContext, title: str) -> Page:
    found = [
        page
        for page in context.pages
        if "/postwrite" in page.url
        and any(c["kind"] == "se-documentTitle" and c["text"].strip() == title for c in page.evaluate(READ_JS))
    ]
    if len(found) != 1:
        raise SystemExit(f"제목이 「{title}」인 글쓰기 탭이 {len(found)}개 — 멈춥니다")
    return found[0]


AI_SETTING = re.compile("AI 활용")
ATTRIBUTES_JS = """el => ({
  text: el.innerText,
  attributes: Object.fromEntries([...el.attributes].map(a => [a.name, a.value])),
})"""


def _inspect_ai_setting(page: Page) -> list[dict[str, Any]]:
    # 누르지 않고 읽기만 — 토글인지 메뉴인지 (aria-pressed · aria-expanded · aria-haspopup)
    buttons = page.get_by_role("button", name=AI_SETTING)
    return [buttons.nth(index).evaluate(ATTRIBUTES_JS) for index in range(buttons.count())]


def build(post_dir: Path) -> None:
    settings = load_settings()
    loaded = _load_post(post_dir)
    if loaded.plan.reasons:
        raise SystemExit(f"03 에서 시험하지 않은 모양 — 브라우저를 열지 않고 멈춥니다: {loaded.plan.reasons}")
    save_dir = post_dir / "save"
    with sync_playwright() as playwright:
        context = chrome.connect(playwright, settings.browser).contexts[0]
        open_tabs = [page.url for page in context.pages if "/postwrite" in page.url]
        if open_tabs:
            # 저장하지 않은 탭을 닫으면 다음 진입에 이어쓰기 팝업이 뜸 (03 P7)
            raise SystemExit(f"이미 열린 글쓰기 탭이 있어 멈춥니다 — 사람이 확인하세요: {open_tabs}")
        page, popup = _open_editor(context, settings, Recorder("e2e-build"), "open")
        if popup:
            raise SystemExit("이어쓰기 팝업이 떴습니다 — 누르지 않고 멈춥니다 (D65)")
        before = _draft_count(page)
        safe_click_text(page, "제목", settings.publisher)
        type_text(page, settings, loaded.draft.title)
        safe_click_text(page, BODY_PLACEHOLDER, settings.publisher)
        for action in [PasteImage("title_card"), *loaded.plan.actions]:
            _run_action(page, settings, action, loaded.images)
        time.sleep(2)
        result: dict[str, Any] = compare(page, loaded.draft.title, loaded.expected) | {"draft_count": before}
        _write_json(save_dir / "build-compare.json", result)
        _write_json(save_dir / "build-ai-setting.json", _inspect_ai_setting(page))
        _write_text(
            save_dir / "build-article.html",
            page.locator("article.se-components-wrap").evaluate("el => el.outerHTML"),
        )
        write_bytes_atomic(save_dir / "build-screen.png", page.screenshot())
    print(json.dumps({key: result[key] for key in ("title", "components")}, ensure_ascii=False, indent=2))
    print(f"본문 줄: 같음={result['lines']['same']} 첫 차이={result['lines']['first_diff']}")
    print(f"대조 {'일치' if _all_same(result) else '불일치'} — {save_dir}")


def shots(post_dir: Path) -> None:
    settings = load_settings()
    loaded = _load_post(post_dir)
    with sync_playwright() as playwright:
        page = _post_page(chrome.connect(playwright, settings.browser).contexts[0], loaded.draft.title)
        step = 0
        while True:
            position = page.evaluate(SCROLLER_JS, step)
            if position is None:
                raise SystemExit("에디터 스크롤 상자를 찾지 못했습니다")
            time.sleep(0.5)
            path = post_dir / "save" / f"shot-{step}.png"
            write_bytes_atomic(path, page.screenshot())
            print(path)
            if position["top"] + position["view"] >= position["height"] or step > 20:
                break
            step += 1
        page.evaluate(SCROLLER_JS, -1)


def save(post_dir: Path) -> None:
    settings = load_settings()
    loaded = _load_post(post_dir)
    save_dir = post_dir / "save"
    with sync_playwright() as playwright:
        page = _post_page(chrome.connect(playwright, settings.browser).contexts[0], loaded.draft.title)
        result = compare(page, loaded.draft.title, loaded.expected)
        if not _all_same(result):
            _write_json(save_dir / "save-compare.json", result)
            raise SystemExit("저장 직전 대조가 다릅니다 — 누르지 않고 멈춥니다")
        before = _draft_count(page)
        pause(settings)
        safe_click(page, "저장", settings.publisher)
        time.sleep(SAVE_WAIT_SECONDS)
        after = _draft_count(page)
        write_bytes_atomic(save_dir / "save-after.png", page.screenshot())
        pause(settings)
        safe_click(page, f"임시저장된 글 보기, {after}개", settings.publisher)
        time.sleep(2)
        _write_text(save_dir / "save-draft-list-aria.yaml", page.locator("body").aria_snapshot())
        write_bytes_atomic(save_dir / "save-draft-list.png", page.screenshot())
        _write_json(save_dir / "save-summary.json", {"before": before, "after": after, "compare": result})
    print(f"임시저장 글 수 {before} → {after} — {save_dir}")


def verify(post_dir: Path) -> None:
    settings = load_settings()
    loaded = _load_post(post_dir)
    title = loaded.draft.title
    save_dir = post_dir / "save"
    dialogs: list[str] = []
    entry = re.compile(r'button "(' + re.escape(title) + r' \d{4}\.\d{2}\.\d{2} \d{2}:\d{2})"')
    with sync_playwright() as playwright:
        context = chrome.connect(playwright, settings.browser).contexts[0]
        _post_page(context, title).close(run_before_unload=False)  # 임시저장한 직후라 이어쓰기 보관 내용이 없음 (03 P7)
        page, popup = _open_editor(context, settings, Recorder("e2e-verify"), "reopen")
        if popup:
            raise SystemExit("이어쓰기 팝업이 떴습니다 — 누르지 않고 멈춥니다 (D65)")

        # 확인창은 문구만 남기고 닫는다 — 무엇을 묻는지 모른 채 수락하지 않음
        def record_and_dismiss(dialog: Dialog) -> None:
            dialogs.append(f"{dialog.type}: {dialog.message}")
            dialog.dismiss()

        page.on("dialog", record_and_dismiss)
        count = _draft_count(page)
        pause(settings)
        safe_click(page, f"임시저장된 글 보기, {count}개", settings.publisher)
        time.sleep(2)
        entries = entry.findall(page.locator("body").aria_snapshot())
        if len(entries) != 1:
            raise SystemExit(f"목록에서 「{title}」 항목이 {len(entries)}개 — 멈춥니다")
        pause(settings)
        safe_click(page, entries[0], settings.publisher)
        time.sleep(4)
        result: dict[str, Any] = compare(page, title, loaded.expected) | {"draft_count": count, "dialogs": dialogs}
        _write_json(save_dir / "verify-compare.json", result)
        write_bytes_atomic(save_dir / "verify-loaded.png", page.screenshot())
    print(f"불러온 글 대조 {'일치' if _all_same(result) else '불일치'} — {save_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="P11 — 1편 E2E")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("usage")
    commands.add_parser("smoke")
    gen = commands.add_parser("generate")
    gen.add_argument("--keyword", required=True)
    gen.add_argument("--format", required=True, choices=sorted(FORMAT_LABELS))
    gen.add_argument("--intent", required=True, help="검색 의도 — 독자의 검색 질문 하나")
    for name in ("reveal", "factcheck"):
        commands.add_parser(name).add_argument("run_dir", type=Path)
    for name in ("build", "shots", "save", "verify"):
        commands.add_parser(name).add_argument("post_dir", type=Path)
    args = parser.parse_args()
    if args.command == "usage":
        usage()
    elif args.command == "smoke":
        smoke()
    elif args.command == "generate":
        generate(Topic(args.keyword, args.format, args.intent))
    elif args.command == "reveal":
        reveal(args.run_dir)
    elif args.command == "factcheck":
        factcheck(args.run_dir)
    elif args.command in ("build", "shots", "save", "verify"):
        {"build": build, "shots": shots, "save": save, "verify": verify}[args.command](args.post_dir)
    else:
        raise RuntimeError(f"내부 불변조건 위반 — 처리하지 않은 명령: {args.command!r}")


if __name__ == "__main__":
    main()
