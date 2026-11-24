from typing import Any, get_args

import pytest

from blog_auto.gates.numbers import NumberFlag
from blog_auto.gates.sources import UrlCheck, UrlStatus
from blog_auto.models import Fact, FactCheck, Finding, HeadingBlock, NumberReview, ParagraphBlock, Research, Source
from blog_auto.writer.research import drop_dead_sources
from blog_auto.writer.review import (
    KIND_LABELS,
    apply_number_reviews,
    carried_number_failures,
    combine,
    finalize_items,
    finalize_text,
    merge_factchecks,
    number_ids,
)

BLOCKS: list[Any] = [
    ParagraphBlock(type="paragraph", text="도입", align="left", source_ids=[], emphasis=[]),
    HeadingBlock(type="heading", text="누가 받나요"),
    ParagraphBlock(type="paragraph", text="모두 받습니다", align="left", source_ids=[], emphasis=[]),
]

FLAGGED = number_ids(
    [
        NumberFlag("태그", "13", "13월의월급"),
        NumberFlag("블록 3(paragraph)", "0", "0원이면"),
        NumberFlag("블록 5(list)", "12", "12가지"),
    ]
)


def _review(item_id: str, verdict: str) -> NumberReview:
    return NumberReview.model_validate({"id": item_id, "verdict": verdict, "note": "메모"})


def test_only_idiom_and_structure_verdicts_dismiss_a_number() -> None:
    outcome = apply_number_reviews(
        FLAGGED, [_review("n1", "idiom"), _review("n2", "unsupported"), _review("n3", "structure")]
    )

    assert [item.id for item in outcome.remaining] == ["n2"]
    assert [item.id for item, _ in outcome.dismissed] == ["n1", "n3"]
    assert outcome.problems == ()


def test_missing_unknown_or_split_verdicts_keep_the_failure() -> None:
    outcome = apply_number_reviews(
        FLAGGED,
        [_review("n2", "idiom"), _review("n2", "unsupported"), _review("n3", "idiom"), _review("n9", "idiom")],
    )

    assert [item.id for item in outcome.remaining] == ["n1", "n2"]
    assert [item.id for item, _ in outcome.dismissed] == ["n3"]
    assert len(outcome.problems) == 2


def test_failed_factcheck_keeps_every_flagged_number() -> None:
    review = combine([], apply_number_reviews(FLAGGED, None), None, "other — 시간 초과", blocks=BLOCKS)

    assert len(review.failures) == 3
    assert any("AI 검증 실패" in note for note in review.notes)
    assert not review.passed


def test_must_fix_fails_and_should_fix_is_shown_only() -> None:
    findings = [
        Finding(
            block_index=-1, quote="0원", kind="unsupported", severity="must_fix", reason="리서치에 없음", fix="빼기"
        ),
        Finding(block_index=2, quote="모두", kind="misleading", severity="should_fix", reason="두 곳만", fix="줄이기"),
    ]
    factcheck = FactCheck(findings=findings, number_reviews=[], verdict="fail")

    review = combine(["본문이 10자입니다"], apply_number_reviews([], []), factcheck, None, blocks=BLOCKS)

    assert len(review.failures) == 2
    assert "제목 · 썸네일 문구 · 요약 · 태그" in review.failures[1]
    assert len(review.should_fix) == 1
    assert review.notes == ()


def test_review_item_names_heading_and_kind_but_rewrite_reason_keeps_block_number() -> None:
    findings = [
        Finding(block_index=2, quote="모두", kind="misleading", severity="should_fix", reason="두 곳만", fix="줄이기"),
        Finding(block_index=2, quote="받습니다", kind="overclaim", severity="must_fix", reason="예정", fix="예정으로"),
    ]
    factcheck = FactCheck(findings=findings, number_reviews=[], verdict="fail")

    review = combine([], apply_number_reviews([], []), factcheck, None, blocks=BLOCKS)

    assert review.should_fix == ("[오해 소지] 소제목 「누가 받나요」 아래: 「모두」 — 두 곳만 → 줄이기",)
    assert review.failures == ("[검증 · overclaim] 블록 2: 「받습니다」 — 예정 → 예정으로",)


def _finding(block: int, quote: str, severity: str, kind: str = "misleading") -> Finding:
    return Finding.model_validate(
        {"block_index": block, "quote": quote, "kind": kind, "severity": severity, "reason": "r", "fix": "f"}
    )


def test_merged_factchecks_keep_every_finding_once_with_the_stricter_severity() -> None:
    first = FactCheck(
        findings=[_finding(2, "모두 받습니다", "should_fix"), _finding(0, "도입", "should_fix")],
        number_reviews=[],
        verdict="pass",
    )
    second = FactCheck(
        findings=[_finding(2, "모두  받습니다", "must_fix", "unsupported"), _finding(-1, "제목", "should_fix")],
        number_reviews=[],
        verdict="fail",
    )

    merged = merge_factchecks([first, second])

    assert [(f.block_index, f.severity) for f in merged.findings] == [
        (2, "must_fix"),
        (0, "should_fix"),
        (-1, "should_fix"),
    ]


@pytest.mark.parametrize(
    ("severities", "said", "expected"),
    [((None, "should_fix"), "fail", "pass"), (("must_fix", None), "pass", "fail")],
    ids=["no_must_fix", "must_fix_in_one"],
)
def test_merged_verdict_is_counted_from_the_merged_findings(
    severities: tuple[str | None, str | None], said: str, expected: str
) -> None:
    checks = [
        FactCheck(
            findings=[] if severity is None else [_finding(1, f"누가 {index}", severity)],
            number_reviews=[],
            verdict="fail" if said == "fail" else "pass",
        )
        for index, severity in enumerate(severities)
    ]

    assert merge_factchecks(checks).verdict == expected


def test_merged_number_reviews_dismiss_only_when_every_check_agrees() -> None:
    first = FactCheck(
        findings=[],
        number_reviews=[_review("n1", "idiom"), _review("n2", "unsupported"), _review("n3", "structure")],
        verdict="pass",
    )
    second = FactCheck(
        findings=[],
        number_reviews=[_review("n1", "unsupported"), _review("n2", "unsupported"), _review("n3", "structure")],
        verdict="pass",
    )

    outcome = apply_number_reviews(FLAGGED, merge_factchecks([first, second]).number_reviews)

    assert [item.id for item in outcome.remaining] == ["n1", "n2"]
    assert [item.id for item, _ in outcome.dismissed] == ["n3"]


def test_merging_no_factcheck_is_refused() -> None:
    with pytest.raises(ValueError, match="검증"):
        merge_factchecks([])


def test_combine_keeps_mechanical_reasons_and_findings_apart_for_finalize() -> None:
    factcheck = FactCheck(
        findings=[_finding(2, "모두", "must_fix", "overclaim"), _finding(0, "도입", "should_fix")],
        number_reviews=[_review("n1", "idiom"), _review("n2", "unsupported"), _review("n3", "structure")],
        verdict="fail",
    )

    review = combine(
        ["본문이 10자입니다"], apply_number_reviews(FLAGGED, factcheck.number_reviews), factcheck, None, blocks=BLOCKS
    )

    assert review.checks[0] == "본문이 10자입니다"
    assert "「0」" in review.checks[1] and len(review.checks) == 2
    assert [f.quote for f in review.findings] == ["모두", "도입"]
    assert [flag.text for flag in review.dismissed_flags] == ["13", "12"]


def test_finalize_items_carry_ids_with_block_numbers() -> None:
    items = finalize_items([_finding(2, "모두", "must_fix", "overclaim"), _finding(-1, "제목", "should_fix")])

    texts = [finalize_text(item_id, finding) for item_id, finding in items.items()]

    assert texts == [
        "[f1 · 반드시 고칠 것 · overclaim] 블록 2: 「모두」 — r → f",
        "[f2 · 검토 항목 · misleading] 제목 · 썸네일 문구 · 요약 · 태그: 「제목」 — r → f",
    ]


def test_numbers_dismissed_before_finalize_stay_dismissed_only_in_the_same_context() -> None:
    dismissed = [NumberFlag("태그", "13", "13월의월급")]
    flags = [
        NumberFlag("블록 4(paragraph)", "13", "13월의월급"),
        NumberFlag("블록 5(paragraph)", "13", "13일까지"),
        NumberFlag("블록 6(paragraph)", "24", "24시간"),
    ]

    reasons = carried_number_failures(flags, dismissed)

    assert len(reasons) == 2
    assert "「13일까지」" in reasons[0] and "「24」" in reasons[1]


def test_every_finding_kind_has_a_label() -> None:
    kinds = set(get_args(Finding.model_fields["kind"].annotation))

    assert set(KIND_LABELS) == kinds


def _source(source_id: str, url: str) -> Source:
    return Source.model_validate(
        {"id": source_id, "url": url, "title": "t", "publisher": "p", "published_at": None, "is_official": False}
    )


def test_dead_sources_and_facts_resting_only_on_them_are_dropped() -> None:
    research = Research(
        queries=[],
        sources=[
            _source("s1", "https://a.go.kr/1"),
            _source("s2", "https://b.go.kr/2"),
            _source("s3", "https://c.kr/3"),
        ],
        facts=[
            Fact(claim="A", value=None, unit=None, as_of=None, source_ids=["s2"]),
            Fact(claim="B", value=None, unit=None, as_of=None, source_ids=["s1", "s2"]),
            Fact(claim="C", value=None, unit=None, as_of=None, source_ids=["s3"]),
        ],
        reader_questions=[],
        conflicts=[],
        unverified=[],
    )
    checks = {
        "https://a.go.kr/1": UrlCheck(UrlStatus.OK, "HEAD 200"),
        "https://b.go.kr/2": UrlCheck(UrlStatus.MISSING, "GET 404"),
        "https://c.kr/3": UrlCheck(UrlStatus.UNCERTAIN, "GET 403"),
    }

    cleaned, removed = drop_dead_sources(research, checks)

    assert [source.id for source in cleaned.sources] == ["s1", "s3"]
    assert [(fact.claim, fact.source_ids) for fact in cleaned.facts] == [("B", ["s1"]), ("C", ["s3"])]
    assert len(removed) == 2
