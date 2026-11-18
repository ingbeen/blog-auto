"""P10 — 이미지 4종 렌더 (docs/POC.md P10).

표 이미지 · 제목 카드(960×540 · 1080×1080, 짧은 제목 · 긴 제목) · matplotlib 차트 ·
SVG 일러스트 3개(`claude -p`, 도구 없음)를 PNG 로.
렌더는 헤드리스 시스템 크롬 · 임시 프로필 — 로그인한 전용 프로필을 쓰지 않는다. 표 · 차트 값은 렌더 시험용 예시다.
일러스트는 SVG 검사를 먼저 하고, 통과한 것만 다시 직렬화해 렌더한다.
결과는 poc/out/images/p10-<시각>-* — 다시 돌려도 앞 결과가 남는다.

실행: uv run python poc/images_p10.py
"""

import json
import os
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_common import OUT_DIR, prepare
from images_common import (
    ChartSeries,
    Rendered,
    chart_font_file,
    check_svg,
    palette_roles,
    render_chart,
    renderer,
    title_font_size,
)
from writer_common import Illustration, call_metrics, render_prompt

from blog_auto.agent.invoke import AgentRequest, invoke
from blog_auto.config import Settings

IMAGES_DIR = OUT_DIR / "images"

ILLUSTRATIONS = (
    "온라인 신청 절차 3단계 흐름 — 누리집 접속 → 자격 확인 → 신청 완료. 화살표로 이어진 세 칸",
    "금리가 오르면 예금 이자는 늘고 대출 이자 부담도 함께 늘어나는 관계를 보여 주는 개념도",
    "소득이 늘수록 지원 금액이 단계적으로 줄어드는 구조를 계단 모양으로 표현한 개념도",
)
TITLES = {
    "short": "청년 월세 지원, 신청 자격과 기간 한눈에 보기",
    "long": "2026년 연말정산 미리보기, 언제부터 어디서 하고 무엇을 확인하면 되는지 정리했어요",
}
CARD_SIZES = ((960, 540), (1080, 1080))
SAMPLE_TABLE = {
    "headers": ["구분", "내용 (예시)"],
    "rows": [
        ["지원 대상", "만 19 ~ 34세 무주택 청년 (예시)"],
        ["지원 금액", "월 최대 20만 원, 최대 12개월 (예시)"],
        ["신청 기간", "상시 접수 — 예산 소진 시 마감 (예시)"],
        ["신청 방법", "온라인 신청 또는 주민센터 방문 (예시)"],
    ],
    "caption": "렌더 시험용 예시 표 — 실제 제도 내용이 아닙니다",
}
SAMPLE_CHART = ChartSeries(
    title="예시 지표 추이",
    unit="%",
    labels=[f"{month}월" for month in range(1, 13)],
    values=[3.5, 3.5, 3.5, 3.25, 3.25, 3.0, 3.0, 3.0, 2.75, 2.75, 2.75, 2.5],
    note="렌더 시험용 예시 데이터",
)

# 거부돼야 하는 SVG — 검사가 하나라도 통과시키면 렌더 전에 멈춤
NS = 'xmlns="http://www.w3.org/2000/svg"'
BAD_SVGS = {
    "script": f"<svg {NS}><script>alert(1)</script></svg>",
    "event": f'<svg {NS} onload="alert(1)"><rect width="1" height="1"/></svg>',
    "image": f'<svg {NS}><image href="https://example.com/a.png"/></svg>',
    "use-external": f'<svg {NS}><use href="https://example.com/a.svg#x"/></svg>',
    "url-external": f'<svg {NS}><rect fill="url(https://example.com/x)" width="1" height="1"/></svg>',
    "style-import": f"<svg {NS}><style>@import url(https://example.com/a.css);</style></svg>",
    "foreign-object": f"<svg {NS}><foreignObject><div>x</div></foreignObject></svg>",
    "entity": f'<!DOCTYPE svg [<!ENTITY a "aaaa">]><svg {NS}><text>&a;</text></svg>',
    "no-namespace": "<svg><rect width='1' height='1'/></svg>",
    "javascript-href": f'<svg {NS}><a href="javascript:alert(1)"><text>x</text></a></svg>',
    "animate-set": f'<svg {NS}><rect width="1" height="1"><set attributeName="fill" to="red"/></rect></svg>',
    "not-xml": f"<svg {NS}><rect></svg>",
}
GOOD_SVG = (
    f'<svg {NS} viewBox="0 0 960 540"><defs><linearGradient id="g"><stop offset="0" stop-color="#1F3A5F"/>'
    '</linearGradient></defs><rect width="960" height="540" fill="url(#g)"/>'
    '<text x="40" y="80" font-family="Pretendard">가나다</text></svg>'
)


def self_check_svg() -> dict[str, list[str]]:
    results = {name: check_svg(svg) for name, svg in BAD_SVGS.items()}
    passed = [name for name, reasons in results.items() if not reasons]
    if passed:
        raise SystemExit(f"SVG 검사가 나쁜 SVG 를 통과시켰습니다: {passed} — 렌더하지 않고 멈춥니다")
    good = check_svg(GOOD_SVG)
    if good:
        raise SystemExit(f"SVG 검사가 정상 SVG 를 거부했습니다: {good}")
    return results


def draw_illustrations(settings: Settings, stamp: str, secrets: tuple[str, ...]) -> list[dict[str, Any]]:
    step = settings.agent.steps.illustration
    drawn: list[dict[str, Any]] = []
    for index, description in enumerate(ILLUSTRATIONS, start=1):
        session_id = uuid.uuid4()
        prompt = render_prompt(
            "illustration.md",
            description=description,
            width=settings.images.width,
            height=settings.images.height,
            palette=", ".join(settings.images.palette),
            font_family=settings.images.font_family,
        )
        result = invoke(
            AgentRequest(
                prompt=prompt,
                step=step,
                session_id=session_id,
                raw_path=IMAGES_DIR / "raw" / f"p10-{stamp}-svg{index}-{session_id}.json",
            ),
            Illustration,
            agent=settings.agent,
            environ=os.environ,
            known_secrets=secrets,
        )
        metrics = call_metrics("illustration", step, result)
        entry: dict[str, Any] = {"index": index, "description": description, **metrics}
        if result.output is not None:
            svg_path = IMAGES_DIR / f"p10-{stamp}-svg{index}.svg"
            svg_path.write_text(result.output.svg, encoding="utf-8")
            entry |= {"alt": result.output.alt, "svg": str(svg_path), "svg_bytes": len(result.output.svg.encode())}
            entry["check"] = check_svg(result.output.svg)
        print(f"일러스트 {index}: failure={result.failure} cost={result.total_cost_usd}", flush=True)
        drawn.append(entry)
    return drawn


def _describe(rendered: Rendered) -> dict[str, Any]:
    return asdict(rendered) | {"path": str(rendered.path)}


def main() -> None:
    ctx = prepare()
    settings = ctx.settings
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {"stamp": stamp, "svg_self_check": self_check_svg()}
    print("SVG 검사 점검: 나쁜 SVG 모두 거부, 정상 SVG 통과", flush=True)

    summary["illustrations"] = draw_illustrations(settings, stamp, ctx.secrets)
    colors = palette_roles(settings)
    rendered: dict[str, Any] = {}
    with renderer(settings) as chrome:
        rendered["table"] = _describe(
            chrome.render_template(
                "table.html",
                IMAGES_DIR / f"p10-{stamp}-table.png",
                width=settings.images.width,
                height=settings.images.height,
                colors=colors,
                **SAMPLE_TABLE,
            )
        )
        for key, title in TITLES.items():
            for width, height in CARD_SIZES:
                name = f"title-{key}-{width}x{height}"
                rendered[name] = _describe(
                    chrome.render_template(
                        "title_card.html",
                        IMAGES_DIR / f"p10-{stamp}-{name}.png",
                        width=width,
                        height=height,
                        title=title,
                        title_size=title_font_size(title, width),
                        label="정책 정보",
                        footnote="2026년 11월 기준",
                        colors=colors,
                    )
                )
        for entry in summary["illustrations"]:
            if entry.get("svg") and not entry["check"]:
                svg = Path(entry["svg"]).read_text(encoding="utf-8")
                name = f"svg{entry['index']}"
                rendered[name] = _describe(chrome.render_svg(svg, IMAGES_DIR / f"p10-{stamp}-{name}.png"))
    rendered["chart"] = _describe(render_chart(settings, SAMPLE_CHART, IMAGES_DIR / f"p10-{stamp}-chart.png"))
    summary["chart_font_file"] = str(chart_font_file(settings))
    summary["rendered"] = rendered
    path = IMAGES_DIR / f"p10-{stamp}-summary.json"
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, info in rendered.items():
        print(f"{name}: {info['width']}x{info['height']} overflow={info['overflow']} → {info['path']}")
    print(f"요약: {path}")


if __name__ == "__main__":
    main()
