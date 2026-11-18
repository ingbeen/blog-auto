"""리서치 검사 — 검색어 다양성 · 출처 수 · 정책 글의 공식 출처 · 사실의 출처 연결 (DESIGN §7.3, D31)."""

from typing import Any

from blog_auto.config import Topic
from blog_auto.gates.research import check_research
from blog_auto.models import Fact, Research, Source

DOMAINS = (".go.kr", "korea.kr")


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
        research, fmt=fmt, min_queries=3, min_sources=3, policy_min_official=1, official_domains=DOMAINS
    )


def test_sound_research_passes() -> None:
    """경계: 검색어 정확히 3개 · 출처 3개(공식 포함) · 출처가 이어진 사실이면 통과.

    Given: 최소 기준을 딱 맞춘 정책 리서치
    When: 검사하면
    Then: 사유 없음
    """
    assert _check(_research()) == []


def test_queries_differing_only_in_spacing_or_case_count_once() -> None:
    """띄어쓰기 · 대소문자만 다른 검색어는 하나로 센다 — 같은 검색을 되풀이한 것.

    Given: 「ISA 계좌」 · 「isa  계좌」 · 「ISA계좌 조건」
    When: 검사하면
    Then: 서로 다른 검색어 2개로 실패
    """
    reasons = _check(_research(queries=["ISA 계좌", "isa  계좌", "ISA계좌 조건"]))

    assert len(reasons) == 1
    assert "2개" in reasons[0]


def test_policy_needs_official_source_by_domain() -> None:
    """정책 글은 공식 도메인 출처가 있어야 한다 — gokorea.kr 은 공식이 아니다. 경제 글은 이 조건이 없다.

    Given: 출처 3개가 모두 언론(gokorea.kr 포함)인 리서치
    When: policy · economy 형식으로 검사하면
    Then: policy 만 공식 출처 부족으로 실패
    """
    research = _research(
        sources=[_source("s1", "www.gokorea.kr"), _source("s2", "news.example.com"), _source("s3", "b.example.com")]
    )

    policy = _check(research, "policy")
    economy = _check(research, "economy")

    assert len(policy) == 1
    assert "공식 출처" in policy[0]
    assert economy == []


def test_facts_must_point_to_known_sources() -> None:
    """사실은 리서치 출처 id 를 가리켜야 한다 — 모르는 id · 빈 id 는 실패다.

    Given: s9 를 가리키는 사실과 출처가 비어 있는 사실
    When: 검사하면
    Then: 사유 2개
    """
    facts = [
        Fact(claim="모르는 출처", value=None, unit=None, as_of=None, source_ids=["s9"]),
        Fact(claim="출처 없음", value=None, unit=None, as_of=None, source_ids=[]),
    ]

    reasons = _check(_research(facts=facts))

    assert len(reasons) == 2


def test_empty_facts_and_too_few_sources_fail() -> None:
    """경계: 사실이 없거나 열리는 출처가 모자라면 실패다.

    Given: 사실 0개, 출처 2개(공식 1개)
    When: 검사하면
    Then: 출처 부족 · 사실 없음 두 사유
    """
    research = _research(sources=[_source("s1", "www.nts.go.kr"), _source("s2", "news.example.com")], facts=[])

    reasons = _check(research)

    assert len(reasons) == 2
    assert any("2개" in reason for reason in reasons)
    assert any("facts" in reason for reason in reasons)


def test_duplicate_source_ids_fail() -> None:
    """출처 id 가 겹치면 사실이 어느 출처를 가리키는지 알 수 없어 실패다.

    Given: id s1 이 둘인 출처 목록
    When: 검사하면
    Then: 겹친 id 사유
    """
    research = _research(
        sources=[_source("s1", "www.nts.go.kr"), _source("s1", "news.example.com"), _source("s3", "www.korea.kr")]
    )

    reasons = _check(research)

    assert len(reasons) == 1
    assert "s1" in reasons[0]
