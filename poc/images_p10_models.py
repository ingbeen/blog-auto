"""P10 보강 — 일러스트 모델 비교 (opus · sonnet). P10 과 같은 설명 3개를 모델마다 한 번씩 그린다 (docs/POC.md P10).

effort 는 설정의 illustration 단계 그대로(medium).
모델 묶음 앞뒤에 싼 호출을 넣어 5시간 · 7일 사용률 차이로 묶음별 사용량을 잰다
— 호출 도중에 오는 사용률은 한 박자 늦어서 호출별로는 가르기 어렵다 (docs/POC.md P11).
결과는 poc/out/images/p10m-<시각>-<모델>-svg<번호>.(svg|png) — 다시 돌려도 앞 결과가 남는다.

실행: uv run python poc/images_p10_models.py
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_common import prepare
from e2e import PING_PROMPT, Calls, _cheap_step, _five_hour, _usage_line
from images_common import check_svg, renderer
from images_p10 import ILLUSTRATIONS, IMAGES_DIR
from writer_common import Illustration, Ping, render_prompt

MODELS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}
# opus 는 같은 출력에도 단가가 높아 설정의 폭주 감지 상한(0.5 USD)에 걸릴 수 있음 — 이 비교에서만 올림
BUDGET_USD = 1.0


def main() -> None:
    ctx = prepare()
    settings = ctx.settings
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    calls = Calls(ctx, IMAGES_DIR / "raw")
    calls.call(f"p10m-{stamp}-ping-start", _cheap_step(settings), PING_PROMPT, Ping)
    pings = {"start": calls.records[-1]}
    drawn: list[dict[str, Any]] = []
    for short, model in MODELS.items():
        step = settings.agent.steps.illustration.model_copy(update={"model": model, "budget_usd": BUDGET_USD})
        for index, description in enumerate(ILLUSTRATIONS, start=1):
            prompt = render_prompt(
                "illustration.md",
                description=description,
                width=settings.images.width,
                height=settings.images.height,
                palette=", ".join(settings.images.palette),
                font_family=settings.images.font_family,
            )
            result = calls.call(f"p10m-{stamp}-{short}-svg{index}", step, prompt, Illustration)
            # 호출 기록의 model(전체 ID)이 묶음 이름을 덮지 않게 뒤에 둠
            entry: dict[str, Any] = {**calls.records[-1], "model": short, "model_id": model, "index": index}
            if result.output is not None:
                svg_path = IMAGES_DIR / f"p10m-{stamp}-{short}-svg{index}.svg"
                svg_path.write_text(result.output.svg, encoding="utf-8")
                entry |= {"svg": str(svg_path), "alt": result.output.alt, "check": check_svg(result.output.svg)}
            print(f"{short} 일러스트 {index}: failure={result.failure} cost={result.total_cost_usd}", flush=True)
            drawn.append(entry)
        calls.call(f"p10m-{stamp}-ping-after-{short}", _cheap_step(settings), PING_PROMPT, Ping)
        pings[short] = calls.records[-1]

    with renderer(settings) as chrome_renderer:
        for entry in drawn:
            if entry.get("svg") and not entry["check"]:
                svg = Path(entry["svg"]).read_text(encoding="utf-8")
                out = IMAGES_DIR / f"p10m-{stamp}-{entry['model']}-svg{entry['index']}.png"
                entry["png"] = str(chrome_renderer.render_svg(svg, out).path)

    groups = {}
    previous = pings["start"]
    for short in MODELS:
        before, after = _five_hour(previous), _five_hour(pings[short])
        groups[short] = {
            "five_hour_delta": None if before is None or after is None else round(after - before, 4),
            "cost_usd": round(sum(e["total_cost_usd"] or 0 for e in drawn if e["model"] == short), 6),
        }
        previous = pings[short]
    path = IMAGES_DIR / f"p10m-{stamp}-summary.json"
    path.write_text(
        json.dumps({"groups": groups, "pings": pings, "drawn": drawn}, ensure_ascii=False, indent=2, default=str)
        + "\n",
        encoding="utf-8",
    )
    print(f"시작 — {_usage_line(pings['start'])}")
    for short in MODELS:
        print(f"{short} 3개 뒤 — {_usage_line(pings[short])} · 묶음 {groups[short]}")
    for entry in drawn:
        print(f"{entry['model']} {entry['index']}: 검사 {entry.get('check')} → {entry.get('png')}")
    print(f"요약: {path}")


if __name__ == "__main__":
    main()
