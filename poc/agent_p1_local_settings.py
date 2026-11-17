"""P1 보충 — `--setting-sources user,project` 가 git 루트의 .claude/settings.local.json 을 무시하는지 (POC.md P1).

임시 git 저장소의 루트 settings.local.json 에 표식(outputStyle)을 두고, 플래그가 있을 때 · 없을 때의
system/init 을 비교한다. init 만 받고 프로세스를 끊는다. 결과 원문은 poc/out/p1-local-settings.json.

실행: uv run python poc/agent_p1_local_settings.py
"""

import json
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from agent_common import PocContext, prepare
from pydantic import BaseModel

from blog_auto.agent.invoke import build_args

MARKER_STYLE = "Explanatory"
INIT_TIMEOUT_SECONDS = 60


class Ack(BaseModel):
    ok: bool


def read_init(ctx: PocContext, args: list[str], cwd: Path) -> dict[str, Any]:
    process = subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=ctx.env,
        cwd=cwd,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    timer = threading.Timer(INIT_TIMEOUT_SECONDS, process.kill)
    timer.start()
    init: dict[str, Any] = {}
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write("ok 만 true 로 답하라")
        process.stdin.close()
        for line in process.stdout:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if message.get("type") == "system" and message.get("subtype") == "init":
                init = message
                break
    finally:
        process.kill()
        process.wait()
        timer.cancel()
    return init


def main() -> None:
    ctx = prepare()
    agent = ctx.settings.agent
    step = agent.steps.select.model_copy(update={"effort": "low", "budget_usd": 0.05, "max_turns": 1})
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        (root / ".claude").mkdir()
        (root / ".claude" / "settings.local.json").write_text(
            json.dumps({"outputStyle": MARKER_STYLE}), encoding="utf-8"
        )
        cwd = root / "agent"
        cwd.mkdir()
        results: dict[str, Any] = {}
        for label, keep_sources in (("플래그_있음", True), ("플래그_없음_대조군", False)):
            args = build_args(
                agent, step, claude_path=ctx.claude_path, schema=Ack.model_json_schema(), session_id=uuid.uuid4()
            )
            args[args.index("--output-format") + 1] = "stream-json"
            args.append("--verbose")
            if not keep_sources:
                index = args.index("--setting-sources")
                del args[index : index + 2]
            init = read_init(ctx, args, cwd)
            results[label] = {"output_style": init.get("output_style"), "init_received": bool(init)}
    summary = {"marker_output_style": MARKER_STYLE, **results}
    ctx.save_json("p1-local-settings.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
