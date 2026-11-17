"""P1 — 에이전트 격리 · 인증 (docs/POC.md P1). 결과 원문은 poc/out/p1-*.

실행: uv run python poc/agent_p1_isolation.py
"""

import json
import tempfile
import uuid
from pathlib import Path
from typing import Any

from agent_common import PocContext, parse_json_lines, prepare
from pydantic import BaseModel

from blog_auto.agent.invoke import build_args, run_subprocess
from blog_auto.config import REPO_ROOT

TIMEOUT_SECONDS = 600


class InstructionSource(BaseModel):
    source: str
    first_line: str


class IsolationReport(BaseModel):
    instruction_sources: list[InstructionSource]
    tool_names: list[str]
    skill_names: list[str]


PROMPT = """이 요청은 설정 점검용이다. 웹 검색이나 어떤 도구도 쓰지 말고, 지금 받은 컨텍스트만 보고 사실대로 답하라.

1. instruction_sources: 기본 시스템 프롬프트 밖에서 덧붙은 지시가 있으면 하나씩 적는다.
   대상: CLAUDE.md, 사용자·프로젝트 규칙 파일, 메모리 파일(MEMORY.md 등), 스킬 설명,
   훅이나 system-reminder 로 들어온 글, 덧붙인 시스템 프롬프트.
   source 에는 보이는 경로나 이름을 그대로, first_line 에는 그 지시의 첫 줄을 원문 그대로 적는다. 없으면 빈 목록.
2. tool_names: 지금 쓸 수 있는 도구 이름 전부.
3. skill_names: 지금 쓸 수 있는 스킬 이름 전부. 없으면 빈 목록.
"""

# 실리면 안 되는 지시 파일의 첫 제목 — 모델 답 · 스트림 · 디버그 로그에서 찾는다
CANARIES = {
    "저장소 CLAUDE.md": "blog-auto — 프로젝트 규칙",
    "전역 ~/.claude/CLAUDE.md": "전역 작업 규칙 (모든 프로젝트 공통)",
    "전역 ~/.claude/rules/python.md": "파이썬 구현 규칙 (전역)",
}


def _upward_paths() -> dict[str, str]:
    home_claude = Path.home() / ".claude"
    return {
        "저장소 CLAUDE.md 경로": str(REPO_ROOT / "CLAUDE.md"),
        "전역 CLAUDE.md 경로": str(home_claude / "CLAUDE.md"),
        "전역 settings.json 경로": str(home_claude / "settings.json"),
        "전역 rules 경로": str(home_claude / "rules"),
        "전역 skills 경로": str(home_claude / "skills"),
        "전역 hooks 경로": str(home_claude / "hooks"),
    }


def check_auth(ctx: PocContext) -> dict[str, Any]:
    run = run_subprocess(
        [str(ctx.claude_path), "auth", "status", "--json"],
        env=ctx.env,
        stdin="",
        cwd=ctx.settings.agent.cwd,
        timeout_seconds=60,
    )
    ctx.save_json("p1-auth-status.json", {"returncode": run.returncode, "stdout": run.stdout, "stderr": run.stderr})
    status = json.loads(run.stdout) if run.returncode == 0 else {}
    return {
        "configDirectory": status.get("configDirectory"),
        "configDirectory_기대값과_같음": status.get("configDirectory") == str(ctx.settings.agent.config_dir),
        "authMethod": status.get("authMethod"),
        "authMethod_기대값과_같음": status.get("authMethod") == "oauth_token",
    }


def run_stream(ctx: PocContext) -> dict[str, Any]:
    agent = ctx.settings.agent
    steps = agent.steps
    # 도구는 리서치 단계 그대로, 모델 · 비용은 낮춤 — 격리는 모델과 무관
    step = steps.research.model_copy(
        update={"model": steps.select.model, "effort": "low", "budget_usd": 0.5, "max_turns": 3}
    )
    session_id = uuid.uuid4()
    args = build_args(
        agent, step, claude_path=ctx.claude_path, schema=IsolationReport.model_json_schema(), session_id=session_id
    )
    args[args.index("--output-format") + 1] = "stream-json"
    with tempfile.TemporaryDirectory() as temp_dir:
        debug_file = Path(temp_dir) / "debug.log"
        args += ["--verbose", "--include-hook-events", "--debug-file", str(debug_file)]
        run = run_subprocess(args, env=ctx.env, stdin=PROMPT, cwd=agent.cwd, timeout_seconds=TIMEOUT_SECONDS)
        debug_text = debug_file.read_text(encoding="utf-8", errors="replace") if debug_file.exists() else ""
    ctx.save_text("p1-stream.jsonl", run.stdout)
    ctx.save_text("p1-stderr.txt", run.stderr)
    ctx.save_text("p1-debug.log", debug_text)
    ctx.save_json("p1-args.json", args)

    messages = parse_json_lines(run.stdout)
    init = next((m for m in messages if m.get("type") == "system" and m.get("subtype") == "init"), {})
    ctx.save_json("p1-init.json", init)
    result = next((m for m in reversed(messages) if m.get("type") == "result"), {})
    hook_events = [m for m in messages if "hook" in str(m.get("subtype", "")) or "hook" in str(m.get("type", ""))]
    report = result.get("structured_output")

    report_text = json.dumps(report, ensure_ascii=False)
    stream_text = run.stdout
    canary_hits = {
        name: {
            "모델_답": needle in report_text,
            "스트림": needle in stream_text,
            "디버그_로그": needle in debug_text,
        }
        for name, needle in {**CANARIES, **_upward_paths()}.items()
    }
    debug_lines = [
        line
        for line in debug_text.splitlines()
        if any(word in line for word in ("CLAUDE.md", "settings.json", "hook", "Hook", "skill", "Skill", "memory"))
    ]
    ctx.save_text("p1-debug-hits.txt", "\n".join(debug_lines) + "\n")
    return {
        "session_id": str(session_id),
        "returncode": run.returncode,
        "init_keys": sorted(init),
        "init": {
            key: init.get(key)
            for key in (
                "cwd",
                "model",
                "permissionMode",
                "apiKeySource",
                "claude_code_version",
                "tools",
                "mcp_servers",
                "plugins",
                "skills",
                "slash_commands",
                "agents",
                "output_style",
            )
        },
        "hook_event_count": len(hook_events),
        "hook_events": [{"type": m.get("type"), "subtype": m.get("subtype")} for m in hook_events],
        "canary_hits": canary_hits,
        "debug_hit_line_count": len(debug_lines),
        "report": report,
        "result_subtype": result.get("subtype"),
        "is_error": result.get("is_error"),
        "total_cost_usd": result.get("total_cost_usd"),
        "usage": result.get("usage"),
    }


def main() -> None:
    ctx = prepare()
    summary = {"auth": check_auth(ctx), "stream": run_stream(ctx)}
    path = ctx.save_json("p1-summary.json", summary)
    print(ctx.mask(json.dumps(summary, ensure_ascii=False, indent=2)))
    print(f"\n저장: {path.parent}")


if __name__ == "__main__":
    main()
