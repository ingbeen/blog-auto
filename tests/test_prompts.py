import re
from datetime import date
from typing import Any, get_args

import pytest
from jinja2 import Environment, meta

from blog_auto.agent.prompts import PROMPTS_DIR, render_prompt
from blog_auto.commenter.drafting import PostText, comment_variables
from blog_auto.config import REPO_ROOT, Topic, WriterConfig, load_settings
from blog_auto.gates.numbers import NumberFlag
from blog_auto.models import Fact, ParagraphBlock, PostDraft, Research
from blog_auto.season.annual import LastYearEvent, annual_variables
from blog_auto.season.events import SeasonEvent
from blog_auto.season.schedules import NewsInput, schedule_variables
from blog_auto.season.terms import TermInput, terms_variables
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
        head = re.split(r"\s{2,}", line.strip())[0]
        names |= {part.strip() for part in head.split(",") if part.strip()}
    return names


def template_names(name: str) -> set[str]:
    source = (PROMPTS_DIR / name).read_text(encoding="utf-8")
    return set(meta.find_undeclared_variables(Environment().parse(source)))


@pytest.mark.parametrize("name", PROMPTS_WITH_HEADER)
def test_header_lists_exactly_the_template_variables(name: str) -> None:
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
            [Candidate("c1", 1, "근로장려금", "policy", 100, 1.2, 3000.0, True)],
            count=1,
            today=TODAY,
            recent=[],
            topic_policy="정책",
            formats=settings.formats,
            themes=settings.blog.themes,
            fixed_format=None,
            choosable=settings.collector.topics,
            season_max=1,
            money_max=1,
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
                length_max=2000,
                keyword_count_min=3,
                keyword_count_max=5,
                illustration_max=1,
                photo_min=2,
                photo_max=3,
                photo_offset_max=0.2,
                line_chars_max=50,
                block_lines_max=5,
                thumbnail_line_chars_max=10,
                card_lines_min=2,
                card_lines_max=4,
                card_line_chars_max=18,
                emphasis_bold_max=5,
                emphasis_accent_max=2,
                emphasis_accent_chars_max=25,
                emphasis_accent_color="#1B6B50",
                table_columns_max=3,
                table_cell_chars_max=8,
                official_domains=("korea.kr",),
                select_candidate_days=7,
                select_recent_days=90,
                avoid_recent_count=5,
                max_rewrites=1,
                factcheck_samples=1,
                finalize_max_rounds=2,
                max_research_reruns=1,
                other_max_retries=2,
                candidate_multiplier=3,
                season_posts_max=1,
                money_posts_max=1,
                evergreen_topics=("policy",),
                evergreen_skip_terms=("계산기", "조회"),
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
        "comment.md": comment_variables(
            PostText(title="제목", body="본문"),
            recent=["앞 댓글"],
            chars_min=40,
            chars_max=150,
            banned="- 금지",
            retry_feedback=["길이 30자"],
        ),
        "season_schedule.md": schedule_variables(
            [NewsInput("n1", "정가네 1월 13일 개봉", "", "p")],
            today=TODAY,
            last_day=date(2026, 12, 31),
            topic_policy="정책",
        ),
        "season_annual.md": annual_variables(
            today=TODAY,
            month_from=date(2027, 1, 1),
            month_to=date(2027, 2, 28),
            known=[SeasonEvent("seasonal", "새해 해돋이", date(2027, 1, 1), date(2027, 1, 1), "", "연례 행사 x")],
            last_year=[
                LastYearEvent(
                    "bosingak-bell",
                    SeasonEvent("festival", "제야의 종", date(2026, 1, 1), date(2026, 1, 1), "", "연례 행사 x"),
                )
            ],
            official_domains=["go.kr"],
            topic_policy="정책",
        ),
        "season_money.md": annual_variables(
            today=TODAY,
            month_from=date(2027, 1, 1),
            month_to=date(2027, 2, 28),
            known=[SeasonEvent("seasonal", "새해 해돋이", date(2027, 1, 1), date(2027, 1, 1), "", "연례 행사 x")],
            last_year=[
                LastYearEvent(
                    "year-end-tax-simplified",
                    SeasonEvent("policy", "연말정산 간소화", date(2026, 1, 15), date(2026, 1, 15), "", "x"),
                )
            ],
            official_domains=["go.kr"],
            topic_policy="정책",
        ),
        "season_terms.md": terms_variables(
            [TermInput("e1", "기독탄신일 연휴", "holiday", date(2026, 12, 25), "")], today=TODAY
        ),
    }


@pytest.mark.parametrize(
    "name",
    [
        "select.md",
        "research.md",
        "write.md",
        "factcheck.md",
        "illustration.md",
        "comment.md",
        "season_schedule.md",
        "season_annual.md",
        "season_money.md",
        "season_terms.md",
    ],
)
def test_code_passes_exactly_the_header_variables(name: str) -> None:
    variables = _builders()[name]

    assert set(variables) == header_names(name)
    assert "변수:" not in render_prompt(name, **variables)


@pytest.mark.parametrize(
    ("low", "high", "count"),
    [(1, 1, "글마다 정확히 1장"), (2, 3, "글마다 2 ~ 3장")],
    ids=["single_number", "range"],
)
def test_write_prompt_states_the_photo_count_as_one_number_when_min_equals_max(low: int, high: int, count: str) -> None:
    variables = {**_builders()["write.md"], "photo_min": low, "photo_max": high}

    assert count in render_prompt("write.md", **variables)


@pytest.mark.parametrize("fmt", get_args(Topic))
def test_every_format_has_a_format_document_in_the_default_pack(fmt: Topic) -> None:
    assert STYLE.format_md(fmt).strip()


def test_select_format_rule_appears_only_when_fixed() -> None:
    candidate = [Candidate("c1", None, "청년도약계좌", None, None, None, None, False)]
    settings = load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", REPO_ROOT / "config" / "missing.env")
    common: dict[str, Any] = {
        "count": 1,
        "today": TODAY,
        "recent": [],
        "topic_policy": "정책",
        "formats": settings.formats,
        "themes": settings.blog.themes,
        "choosable": settings.collector.topics,
        "season_max": 0,
        "money_max": 0,
    }

    fixed = render_prompt("select.md", **select_variables(candidate, fixed_format="finance", **common))
    free = render_prompt("select.md", **select_variables(candidate, fixed_format=None, **common))

    assert "`finance` 로 정해져 있다" in fixed
    assert "정해져 있다" not in free
