"""P3 — JSON 스키마 응답 · 사용량 · 예산 초과 (docs/POC.md P3). 운영 경로 `invoke()` 로 호출한다.

- schema: select 단계 설정(도구 없음) + 중첩 모델($defs · $ref) 왕복
- budget: 같은 요청을 --max-budget-usd 0.0001 로 — 예산 초과 응답 원문
결과 원문은 poc/out/p3-<시각>-*.

실행: uv run python poc/agent_p3_schema.py
"""

import json
import os
import uuid
from datetime import datetime
from typing import Any, Literal

from agent_common import OUT_DIR, prepare
from pydantic import BaseModel

from blog_auto.agent.invoke import AgentRequest, invoke, parse_response

TINY_BUDGET_USD = 0.0001


class Item(BaseModel):
    keyword: str
    topic: Literal["policy", "economy", "finance"]
    score: int
    note: str | None


class Classification(BaseModel):
    items: list[Item]
    summary: str


PROMPT = """다음 키워드 3개를 policy · economy · finance 중 하나로 분류하고,
정보성 블로그 글감으로서 1 ~ 10 점을 매겨라. note 는 덧붙일 말이 없으면 null 로 둔다. summary 는 한 문장.

- 청년 월세 지원
- 기준금리
- ISA 계좌
"""


def main() -> None:
    ctx = prepare()
    agent = ctx.settings.agent
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    cases = {
        "schema": agent.steps.select,
        "budget": agent.steps.select.model_copy(update={"budget_usd": TINY_BUDGET_USD}),
    }
    summary: dict[str, Any] = {}
    for label, step in cases.items():
        session_id = uuid.uuid4()
        raw_path = OUT_DIR / f"p3-{stamp}-{label}-{session_id}.json"
        result = invoke(
            AgentRequest(prompt=PROMPT, step=step, session_id=session_id, raw_path=raw_path),
            Classification,
            agent=agent,
            environ=os.environ,
            known_secrets=ctx.settings.secret_values(),
        )
        record = json.loads(raw_path.read_text(encoding="utf-8"))
        envelope = parse_response(record["stdout"] or "").envelope or {}
        summary[label] = {
            "budget_usd": step.budget_usd,
            "failure": result.failure,
            "detail": result.detail,
            "output": result.output.model_dump() if result.output else None,
            "returncode": record["returncode"],
            "duration_seconds": record["duration_seconds"],
            "stderr": record["stderr"],
            "envelope_keys": sorted(envelope),
            "subtype": envelope.get("subtype"),
            "is_error": envelope.get("is_error"),
            "num_turns": envelope.get("num_turns"),
            "structured_output_present": "structured_output" in envelope,
            "result_text": envelope.get("result"),
            "usage": result.usage,
            "total_cost_usd": result.total_cost_usd,
            "modelUsage": envelope.get("modelUsage"),
            "raw": str(raw_path),
        }
    path = ctx.save_json(f"p3-{stamp}-summary.json", summary)
    print(ctx.mask(json.dumps(summary, ensure_ascii=False, indent=2)))
    print(f"\n저장: {path}")


if __name__ == "__main__":
    main()
