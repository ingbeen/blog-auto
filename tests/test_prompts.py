"""프롬프트 파일 머리의 변수 목록 · 템플릿이 실제로 쓰는 변수 · 코드가 넘기는 변수가 서로 맞는다 (DESIGN §7.2)."""

import re
from datetime import date
from typing import Any

import pytest
from jinja2 import Environment, meta

from blog_auto.agent.prompts import PROMPTS_DIR, render_prompt
from blog_auto.config import REPO_ROOT, WriterConfig, load_settings
from blog_auto.gates.numbers import NumberFlag
from blog_auto.models import Fact, ParagraphBlock, PostDraft, Research
from blog_auto.writer.assemble import illustration_variables
from blog_auto.writer.drafting import ChartSeriesInfo, Style, write_variables
from blog_auto.writer.research import research_variables
from blog_auto.writer.review import factcheck_variables, number_ids
from blog_auto.writer.select import Candidate, select_variables

HEADER = re.compile(r"\{#\s*변수:(?P<body>.*?)출력:", re.DOTALL)
TODAY = date(2026, 11, 18)
PROMPTS_WITH_HEADER = sorted(path.name for path in PROMPTS_DIR.glob("*.md") if path.name != "system.md")


def header_names(name: str) -> set[str]:
    match = HEADER.search((PROMPTS_DIR / name).read_text(encoding="utf-8"))
    assert match is not None, f"{name} 에 변수 목록 머리가 없습니다"
    names: set[str] = set()
    for line in match.group("body").splitlines():
        # 「이름[, 이름]  설명」 — 두 칸 이상 띄운 앞쪽이 이름
        head = re.split(r"\s{2,}", line.strip())[0]
        names |= {part.strip() for part in head.split(",") if part.strip()}
    return names


def template_names(name: str) -> set[str]:
    source = (PROMPTS_DIR / name).read_text(encoding="utf-8")
    return set(meta.find_undeclared_variables(Environment().parse(source)))


@pytest.mark.parametrize("name", PROMPTS_WITH_HEADER)
def test_header_lists_exactly_the_template_variables(name: str) -> None:
    """프롬프트 머리의 변수 목록은 템플릿이 쓰는 변수와 같다 — 문서만 남은 변수 · 문서에 없는 변수가 없게.

    Given: agent/prompts 의 프롬프트 파일 (system.md 제외)
    When: 머리의 목록과 템플릿의 변수를 비교하면
    Then: 같다
    """
    assert header_names(name) == template_names(name)


RESEARCH = Research(
    queries=["q"],
    sources=[],
    facts=[Fact(claim="c", value=None, unit=None, as_of=None, source_ids=[])],
    reader_questions=[],
    conflicts=[],
    unverified=[],
)
DRAFT = PostDraft(
    title="t",
    title_candidates=[],
    thumbnail_lines=["가", "나"],
    tags=[],
    summary="s",
    blocks=[ParagraphBlock(type="paragraph", text="문단", align="left", source_ids=[], emphasis=[])],
)
STYLE = Style(tone="default", tone_md="말투", format_pack="default", sticker_emotions=())


def _builders() -> dict[str, dict[str, Any]]:
    settings = load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", REPO_ROOT / "config" / "missing.env")
    return {
        "illustration.md": illustration_variables("신청 절차 3단계", settings),
        "select.md": select_variables(
            [Candidate("c1", 1, "근로장려금", "policy", 100, 10, 1.2, 3.0)],
            count=1,
            today=TODAY,
            recent=[],
            topic_policy="정책",
            fixed_format=None,
        ),
        "research.md": research_variables(
            today=TODAY,
            keyword="근로장려금",
            fmt="policy",
            search_intent="의도",
            official_domains=["korea.kr"],
            retry_feedback=[],
        ),
        "write.md": write_variables(
            today=TODAY,
            keyword="근로장려금",
            fmt="policy",
            search_intent="의도",
            research=RESEARCH,
            style=STYLE,
            variation={"도입": "결론부터"},
            recent_patterns="없음",
            charts=[ChartSeriesInfo("base_rate", "기준금리", "연%", "202312", "202610", 35)],
            banned_md="- 금지",
            writer=WriterConfig(
                length_min=1500,
                length_max=3500,
                illustration_max=1,
                line_chars_max=50,
                block_lines_max=5,
                thumbnail_line_chars_max=10,
                emphasis_bold_max=5,
                emphasis_accent_max=2,
                emphasis_accent_chars_max=25,
                table_columns_max=3,
                table_cell_chars_max=8,
                official_domains=("korea.kr",),
                select_candidate_days=7,
                select_recent_days=90,
                avoid_recent_count=5,
            ),
        ),
        "factcheck.md": factcheck_variables(
            today=TODAY,
            keyword="근로장려금",
            fmt="policy",
            search_intent="의도",
            research=RESEARCH,
            draft=DRAFT,
            topic_policy="정책",
            flagged=number_ids([NumberFlag("블록 0(paragraph)", "13", "13일")]),
        ),
    }


@pytest.mark.parametrize("name", ["select.md", "research.md", "write.md", "factcheck.md", "illustration.md"])
def test_code_passes_exactly_the_header_variables(name: str) -> None:
    """코드가 넘기는 변수는 프롬프트 머리의 목록과 같고, 그대로 렌더된다 (StrictUndefined).

    Given: 단계마다 변수를 만드는 함수
    When: 만든 변수의 키를 머리와 비교하고 렌더하면
    Then: 같고, 렌더 결과에 변수 목록 머리가 남지 않는다
    """
    variables = _builders()[name]

    assert set(variables) == header_names(name)
    assert "변수:" not in render_prompt(name, **variables)


def test_select_format_rule_appears_only_when_fixed() -> None:
    """--format 으로 형식을 정하면 선정 프롬프트에 그 지시가 실리고, 정하지 않으면 없다.

    Given: 같은 후보, 형식 고정 finance · 고정 없음
    When: 선정 프롬프트를 렌더하면
    Then: 고정한 쪽에만 「`finance` 로 정해져 있다」
    """
    candidate = [Candidate("c1", None, "청년도약계좌", None, None, None, None, None)]
    common: dict[str, Any] = {"count": 1, "today": TODAY, "recent": [], "topic_policy": "정책"}

    fixed = render_prompt("select.md", **select_variables(candidate, fixed_format="finance", **common))
    free = render_prompt("select.md", **select_variables(candidate, fixed_format=None, **common))

    assert "`finance` 로 정해져 있다" in fixed
    assert "정해져 있다" not in free
