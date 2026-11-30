from typing import Any

import pytest

from blog_auto.config import REPO_ROOT, Topic, load_settings
from blog_auto.gates.research import check_research
from blog_auto.models import Fact, Research, Source

DOMAINS = (".go.kr", "korea.kr")
FORMATS = load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", REPO_ROOT / "config" / "missing.env").formats


def _source(source_id: str, host: str) -> Source:
    return Source.model_validate(
        {
            "id": source_id,
            "url": f"https://{host}/p",
            "title": "t",
            "publisher": "p",
            "published_at": None,
            "is_official": True,
        }
    )


def _research(**fields: Any) -> Research:
    values: dict[str, Any] = {
        "queries": ["근로장려금 신청", "근로장려금 지급일 2026", "근로장려금 기한 후 신청"],
        "sources": [_source("s1", "www.nts.go.kr"), _source("s2", "news.example.com"), _source("s3", "www.korea.kr")],
        "facts": [Fact(claim="정기 신청은 5월", value=None, unit=None, as_of="2026-05-01", source_ids=["s1"])],
        "reader_questions": [],
        "conflicts": [],
        "unverified": [],
    }
    values.update(fields)
    return Research.model_validate(values)


def _check(research: Research, fmt: Topic = "policy") -> list[str]:
    return check_research(
        research, fmt_config=FORMATS[fmt], min_queries=3, min_sources=3, min_official=1, official_domains=DOMAINS
    )


def test_research_meeting_every_minimum_exactly_passes() -> None:
    assert _check(_research()) == []


def test_queries_differing_only_in_spacing_or_case_count_once() -> None:
    reasons = _check(_research(queries=["ISA 계좌", "isa  계좌", "ISA계좌 조건"]))

    assert len(reasons) == 1
    assert "2개" in reasons[0]


UNOFFICIAL_SOURCES = [
    _source("s1", "www.gokorea.kr"),
    _source("s2", "news.example.com"),
    _source("s3", "b.example.com"),
]


@pytest.mark.parametrize("fmt", ["policy", "realestate"])
def test_policy_and_realestate_need_an_official_source_by_domain(fmt: Topic) -> None:
    research = _research(sources=UNOFFICIAL_SOURCES)

    reasons = _check(research, fmt)

    assert len(reasons) == 1
    assert "공식 출처" in reasons[0]


@pytest.mark.parametrize("fmt", ["economy", "finance"])
def test_economy_and_finance_pass_without_an_official_source(fmt: Topic) -> None:
    research = _research(sources=UNOFFICIAL_SOURCES)

    assert _check(research, fmt) == []


def test_facts_must_point_to_known_sources() -> None:
    facts = [
        Fact(claim="모르는 출처", value=None, unit=None, as_of=None, source_ids=["s9"]),
        Fact(claim="출처 없음", value=None, unit=None, as_of=None, source_ids=[]),
    ]

    reasons = _check(_research(facts=facts))

    assert len(reasons) == 2


def test_empty_facts_and_too_few_sources_fail() -> None:
    research = _research(sources=[_source("s1", "www.nts.go.kr"), _source("s2", "news.example.com")], facts=[])

    reasons = _check(research)

    assert len(reasons) == 2
    assert any("2개" in reason for reason in reasons)
    assert any("facts" in reason for reason in reasons)


def test_duplicate_source_ids_fail() -> None:
    research = _research(
        sources=[_source("s1", "www.nts.go.kr"), _source("s1", "news.example.com"), _source("s3", "www.korea.kr")]
    )

    reasons = _check(research)

    assert len(reasons) == 1
    assert "s1" in reasons[0]
