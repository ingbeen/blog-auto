"""P2 — 시스템 프롬프트 append vs replace (docs/POC.md P2). 운영 경로 `invoke()` 로 research 단계 설정 그대로 호출한다.

같은 짧은 리서치 요청을 방식마다 2번, 번갈아 돌린다. 결과 원문은 poc/out/p2-<시각>-*.

실행: uv run python poc/agent_p2_system_prompt.py
"""

import json
import os
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from agent_common import OUT_DIR, prepare
from pydantic import BaseModel

from blog_auto.agent.invoke import AgentRequest, invoke, parse_response

MODES = ("append", "replace")
REPEATS = 2


class MiniSource(BaseModel):
    url: str
    title: str
    publisher: str
    is_official: bool


class MiniFact(BaseModel):
    claim: str
    value: str | None
    as_of: str | None
    source_urls: list[str]


class MiniResearch(BaseModel):
    queries: list[str]
    sources: list[MiniSource]
    facts: list[MiniFact]
    unverified: list[str]


PROMPT_TEMPLATE = """오늘 날짜: {today} (한국 시간)
주제: 한국은행 기준금리 — 현재 수준과 가장 최근 결정(결정일 · 변동 여부)

- 서로 다른 검색어를 3개 이상 써서 찾고, 쓴 검색어를 queries 에 전부 적는다
- 공식 출처(한국은행 등 공공기관) 페이지를 1개 이상 직접 열어 확인한다
- 사실은 3 ~ 5개. 각 사실에 기준일(as_of)과 근거 URL(source_urls — sources 에 있는 것만)을 붙인다
- 확인하지 못한 것은 unverified 에 적는다
"""


def _is_official(url: str, official_domains: tuple[str, ...]) -> bool:
    host = urlparse(url).hostname or ""
    return any(host.endswith(domain.lstrip(".")) for domain in official_domains)


def main() -> None:
    ctx = prepare()
    agent = ctx.settings.agent
    step = agent.steps.research
    official_domains = ctx.settings.writer.official_domains
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    stamp = now.strftime("%Y%m%d-%H%M%S")
    prompt = PROMPT_TEMPLATE.format(today=now.date().isoformat())
    runs: list[dict[str, Any]] = []
    for repeat in range(1, REPEATS + 1):
        for mode in MODES:
            session_id = uuid.uuid4()
            raw_path = OUT_DIR / f"p2-{stamp}-{mode}-{repeat}-{session_id}.json"
            result = invoke(
                AgentRequest(prompt=prompt, step=step, session_id=session_id, raw_path=raw_path),
                MiniResearch,
                agent=agent.model_copy(update={"system_prompt_mode": mode}),
                environ=os.environ,
                known_secrets=ctx.settings.secret_values(),
            )
            record = json.loads(raw_path.read_text(encoding="utf-8"))
            envelope = parse_response(record["stdout"] or "").envelope or {}
            output = result.output
            server_tools = result.usage.get("server_tool_use") or {}
            runs.append(
                {
                    "mode": mode,
                    "repeat": repeat,
                    "failure": result.failure,
                    "detail": result.detail,
                    "duration_seconds": record["duration_seconds"],
                    "num_turns": envelope.get("num_turns"),
                    "usage": {
                        key: result.usage.get(key)
                        for key in (
                            "input_tokens",
                            "output_tokens",
                            "cache_creation_input_tokens",
                            "cache_read_input_tokens",
                        )
                    },
                    "web_search_requests": server_tools.get("web_search_requests"),
                    "web_fetch_requests": server_tools.get("web_fetch_requests"),
                    "total_cost_usd": result.total_cost_usd,
                    "queries": len(output.queries) if output else None,
                    "distinct_queries": len(set(output.queries)) if output else None,
                    "sources": len(output.sources) if output else None,
                    "official_sources_by_domain": (
                        sum(_is_official(s.url, official_domains) for s in output.sources) if output else None
                    ),
                    "facts": len(output.facts) if output else None,
                    "unverified": len(output.unverified) if output else None,
                    "output": output.model_dump() if output else None,
                    "raw": str(raw_path),
                }
            )
            print(f"{mode} #{repeat}: failure={result.failure} cost={result.total_cost_usd}", flush=True)
    path = ctx.save_json(f"p2-{stamp}-summary.json", {"prompt": prompt, "step": step.model_dump(), "runs": runs})
    print(f"저장: {path}")


if __name__ == "__main__":
    main()
