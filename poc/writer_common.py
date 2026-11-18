"""PoC 공용 (05 단계 P10 · E2E) — 프롬프트 채우기 · 에이전트 응답 모델 · 금지 표현 · 구성 변주 · 호출 사용량 정리.

운영 코드가 아니다 — 07 단계에서 `src/blog_auto/writer/` · `models.py` · `gates/` 로 다시 쓴다.
"""

import json
import random
import re
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel, HttpUrl

from blog_auto.agent.invoke import AgentResult, RunOutput, parse_response, run_subprocess
from blog_auto.config import REPO_ROOT, StepConfig

PROMPTS_DIR = REPO_ROOT / "agent" / "prompts"
BANNED_FILE = REPO_ROOT / "agent" / "rules" / "banned_phrases.toml"
# 변수 하나라도 빠지면 빈칸으로 넘어가지 않고 멈추게 (StrictUndefined)
_prompt_env = Environment(
    loader=FileSystemLoader(PROMPTS_DIR), undefined=StrictUndefined, keep_trailing_newline=True, autoescape=False
)


def render_prompt(name: str, **variables: Any) -> str:
    return _prompt_env.get_template(name).render(**variables)


# ---------------------------------------------------------------- 응답 모델 (DESIGN §8)


class Illustration(BaseModel):
    svg: str
    alt: str


class Source(BaseModel):
    id: str
    url: HttpUrl
    title: str
    publisher: str
    published_at: str | None
    is_official: bool


class Fact(BaseModel):
    claim: str
    value: str | None
    unit: str | None
    as_of: str | None
    source_ids: list[str]


class Research(BaseModel):
    queries: list[str]
    sources: list[Source]
    facts: list[Fact]
    reader_questions: list[str]
    conflicts: list[str]
    unverified: list[str]


class HeadingBlock(BaseModel):
    type: Literal["heading"]
    text: str


class ParagraphBlock(BaseModel):
    type: Literal["paragraph"]
    text: str
    align: Literal["left", "center"]
    source_ids: list[str]


class ListBlock(BaseModel):
    type: Literal["list"]
    items: list[str]
    ordered: bool
    # DESIGN §8 초안에는 없음 — 조건 · 금액을 목록으로 쓰므로 숫자 출처 검사에 필요
    source_ids: list[str]


class QuoteBlock(BaseModel):
    type: Literal["quote"]
    text: str
    source_ids: list[str]


class DividerBlock(BaseModel):
    type: Literal["divider"]


class TableBlock(BaseModel):
    type: Literal["table"]
    headers: list[str]
    rows: list[list[str]]
    caption: str | None
    render: Literal["native", "image"]
    source_ids: list[str]


class ImageBlock(BaseModel):
    type: Literal["image"]
    kind: Literal["chart", "illustration"]
    spec: str
    alt: str
    caption: str | None


class StickerBlock(BaseModel):
    type: Literal["sticker"]
    emotion: str


class DisclaimerBlock(BaseModel):
    type: Literal["disclaimer"]
    text: str


# 일반 유니온(anyOf) — Field(discriminator=) 는 스키마에 discriminator 키워드를 넣어
# CLI 가 「strict mode: unknown keyword」로 거부함 (`[실측] 2026-11-18` e2e smoke).
# type 이 Literal 이라 검증은 한 갈래로만 맞음
Block = (
    HeadingBlock
    | ParagraphBlock
    | ListBlock
    | QuoteBlock
    | DividerBlock
    | TableBlock
    | ImageBlock
    | StickerBlock
    | DisclaimerBlock
)


class PostDraft(BaseModel):
    title: str
    title_candidates: list[str]
    tags: list[str]
    summary: str
    blocks: list[Block]
    sources: list[Source]


class Ping(BaseModel):
    ok: bool


class Finding(BaseModel):
    block_index: int
    quote: str
    kind: Literal["unsupported", "mismatch", "overclaim", "wrong_source", "policy", "misleading"]
    severity: Literal["must_fix", "should_fix"]
    reason: str
    fix: str


class FactCheck(BaseModel):
    findings: list[Finding]
    verdict: Literal["pass", "fail"]


# ---------------------------------------------------------------- 금지 표현 (프롬프트와 검사가 같이 읽는다)


def load_banned() -> dict[str, Any]:
    return tomllib.loads(BANNED_FILE.read_text(encoding="utf-8"))


def banned_md(rules: Mapping[str, Any]) -> str:
    lines = []
    for section in rules.values():
        if section["severity"] == "fail":
            patterns = ", ".join(f"`{pattern}`" for pattern in section["patterns"])
            lines.append(f"- {section['description']} — 1건이라도 있으면 실패. 걸리는 꼴(정규식): {patterns}")
        elif section["severity"] == "count":
            phrases = ", ".join(section["phrases"])
            lines.append(f"- {section['description']} — 글 전체에서 {section['max_count']}개를 넘으면 실패: {phrases}")
        else:
            raise ValueError(f"banned_phrases.toml 의 모르는 severity: {section['severity']!r}")
    return "\n".join(lines)


def banned_reasons(text: str, rules: Mapping[str, Any]) -> list[str]:
    reasons = []
    for section in rules.values():
        if section["severity"] == "fail":
            hits = [match.group(0) for pattern in section["patterns"] for match in re.finditer(pattern, text)]
            if hits:
                reasons.append(f"{section['description']}: {hits}")
        elif section["severity"] == "count":
            hits = [phrase for phrase in section["phrases"] for _ in range(text.count(phrase))]
            if len(hits) > section["max_count"]:
                reasons.append(f"{section['description']} {len(hits)}개 (상한 {section['max_count']}): {hits}")
    return reasons


# ---------------------------------------------------------------- 구성 변주 (D34)


def pick_variation(path: Path, rng: random.Random) -> dict[str, str]:
    axes = tomllib.loads(path.read_text(encoding="utf-8")).get("axes")
    if not isinstance(axes, list) or not axes:
        raise ValueError(f"{path} 에 [[axes]] 가 없습니다")
    picked: dict[str, str] = {}
    for axis in axes:
        name, options = axis.get("name"), axis.get("options")
        if not isinstance(name, str) or not isinstance(options, list) or not options:
            raise ValueError(f"{path} 의 축에 name 이나 options 가 없습니다: {axis}")
        picked[name] = str(rng.choice(options))
    return picked


def variation_md(variation: Mapping[str, str]) -> str:
    return "\n".join(f"- {name}: {choice}" for name, choice in variation.items())


# ---------------------------------------------------------------- 실행 · 사용량


def stream_json_runner(
    args: Sequence[str], *, env: Mapping[str, str], stdin: str, cwd: Path, timeout_seconds: int
) -> RunOutput:
    """invoke() 는 json 출력으로 부른다 — 한도 사용률(rate_limit_event)은 stream-json 에만 나와 형식만 바꿔 실행한다.

    원문(raw)의 args 는 바꾸기 전 값이다. 응답은 마지막 줄의 result 메시지를 invoke() 가 그대로 읽는다.
    """
    patched = list(args)
    index = patched.index("--output-format")
    patched[index + 1] = "stream-json"
    # -p 의 stream-json 은 --verbose 없이 거부됨 (02 P1 실측)
    patched.append("--verbose")
    return run_subprocess(patched, env=env, stdin=stdin, cwd=cwd, timeout_seconds=timeout_seconds)


def rate_limit_events(stdout: str) -> list[dict[str, Any]]:
    events = []
    for line in stdout.splitlines():
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(message, dict) and message.get("type") == "rate_limit_event":
            info = message.get("rate_limit_info")
            if isinstance(info, dict):
                events.append(info)
    return events


def utilization(stdout: str) -> dict[str, Any] | None:
    """호출이 끝날 때의 5시간 · 7일 한도 사용률 (0 ~ 1) — 계정 전체 값이라 같은 시간의 다른 사용도 들어 있다."""
    events = rate_limit_events(stdout)
    if not events:
        return None
    windows = events[-1].get("unifiedWindows")
    if not isinstance(windows, dict):
        return None
    result: dict[str, Any] = {"events": len(events)}
    for name in ("five_hour", "seven_day"):
        window = windows.get(name)
        if isinstance(window, dict):
            result[name] = window.get("utilization")
            result[f"{name}_resets_at"] = window.get("resetsAt")
    return result


MODEL_USAGE_KEYS = (
    "inputTokens",
    "outputTokens",
    "cacheReadInputTokens",
    "cacheCreationInputTokens",
    "webSearchRequests",
    "costUSD",
)


def call_metrics(step_name: str, step: StepConfig, result: AgentResult[Any]) -> dict[str, Any]:
    """단계별 표(P11)에 넣을 값 — 사용량은 modelUsage 가 기준이다 (DESIGN §4.2)."""
    record = json.loads(result.raw_path.read_text(encoding="utf-8"))
    stdout = record["stdout"] or ""
    envelope = parse_response(stdout).envelope or {}
    server_tools = result.usage.get("server_tool_use")
    return {
        "step": step_name,
        "model": step.model,
        "effort": step.effort,
        "failure": result.failure,
        "detail": result.detail,
        "duration_seconds": record["duration_seconds"],
        "num_turns": envelope.get("num_turns"),
        "total_cost_usd": result.total_cost_usd,
        "model_usage": {
            model: {key: usage.get(key) for key in MODEL_USAGE_KEYS}
            for model, usage in result.model_usage.items()
            if isinstance(usage, dict)
        },
        "web_fetch_requests": server_tools.get("web_fetch_requests") if isinstance(server_tools, dict) else None,
        "rate_limit": utilization(stdout),
        "raw": str(result.raw_path),
    }
