"""P4 — launchd 가 실행하는 작업 (docs/POC.md P4). 운영 경로 `invoke()` 로 짧은 요청 1번.

launchd 환경(로그인 셸 없음)에서 과금 가드 · claude 찾기 · 토큰 읽기 · 호출이 되는지 본다.
결과는 poc/out/p4-<label>-result.json. 환경변수는 이름만 남긴다.

실행: launchd 가 `<repo>/.venv/bin/python poc/agent_p4_job.py <label>` 로 부른다 (poc/agent_p4_launchd.py)
"""

import json
import os
import shutil
import sys
import uuid
from pathlib import Path

from pydantic import BaseModel

from blog_auto.agent.invoke import AgentRequest, invoke
from blog_auto.config import REPO_ROOT, load_settings
from blog_auto.masking import mask_secrets

OUT_DIR = REPO_ROOT / "poc" / "out"


class Ack(BaseModel):
    ok: bool
    today: str


PROMPT = "ok 는 true 로, today 는 오늘 날짜(YYYY-MM-DD)로 답하라."


def main() -> None:
    label = sys.argv[1]
    settings = load_settings()
    agent = settings.agent
    session_id = uuid.uuid4()
    raw_path = OUT_DIR / f"p4-{label}-{session_id}.json"
    result = invoke(
        AgentRequest(prompt=PROMPT, step=agent.steps.select, session_id=session_id, raw_path=raw_path),
        Ack,
        agent=agent,
        environ=os.environ,
        known_secrets=settings.secret_values(),
    )
    summary = {
        "label": label,
        "cwd": os.getcwd(),
        "environ_names": sorted(os.environ),
        "PATH": os.environ.get("PATH"),
        "claude_found": shutil.which(Path(agent.claude_bin).expanduser(), path=os.environ.get("PATH", "")),
        "failure": result.failure,
        "detail": result.detail,
        "output": result.output.model_dump() if result.output else None,
        "total_cost_usd": result.total_cost_usd,
        "raw": str(raw_path),
    }
    text = mask_secrets(json.dumps(summary, ensure_ascii=False, indent=2), settings.secret_values())
    (OUT_DIR / f"p4-{label}-result.json").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
