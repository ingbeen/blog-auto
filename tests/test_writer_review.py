"""검사 묶음 — 열리지 않는 출처 빼기, AI 숫자 판정은 좁은 문으로만, 검증 결과 합치기 (D36 · D95 · D116)."""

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
    """AI 가 관용 표현 · 글 구성이라고 한 숫자만 넘어가고, 근거 없음은 실패로 남는다.

    Given: n1 idiom · n2 unsupported · n3 structure
    When: 판정을 적용하면
    Then: 남는 것 n2, 넘긴 것 n1 · n3, 문제 없음
    """
    outcome = apply_number_reviews(
        FLAGGED, [_review("n1", "idiom"), _review("n2", "unsupported"), _review("n3", "structure")]
    )

    assert [item.id for item in outcome.remaining] == ["n2"]
    assert [item.id for item, _ in outcome.dismissed] == ["n1", "n3"]
    assert outcome.problems == ()


def test_missing_unknown_or_split_verdicts_keep_the_failure() -> None:
    """판정이 빠졌거나 · 모르는 id 이거나 · 같은 숫자에 판정이 갈리면 실패로 둔다 — AI 가 넘길 문을 좁게.

    Given: n1 은 판정 없음, n2 는 idiom 과 unsupported 두 판정, n3 는 idiom, 그리고 모르는 id n9
    When: 판정을 적용하면
    Then: n1 · n2 남음, n3 만 넘김, 문제 2개 (판정 누락 · 모르는 id)
    """
    outcome = apply_number_reviews(
        FLAGGED,
        [_review("n2", "idiom"), _review("n2", "unsupported"), _review("n3", "idiom"), _review("n9", "idiom")],
    )

    assert [item.id for item in outcome.remaining] == ["n1", "n2"]
    assert [item.id for item, _ in outcome.dismissed] == ["n3"]
    assert len(outcome.problems) == 2


def test_failed_factcheck_keeps_every_flagged_number() -> None:
    """경계: AI 검증이 실패하면(판정 None) 걸린 숫자는 모두 실패로 남고, 사람에게 경고가 간다.

    Given: 검증 실패 — 판정 없음
    When: 판정을 적용하고 합치면
    Then: 숫자 3개가 재작성 사유, 경고에 「AI 검증 실패」
    """
    review = combine([], apply_number_reviews(FLAGGED, None), None, "other — 시간 초과", blocks=BLOCKS)

    assert len(review.failures) == 3
    assert any("AI 검증 실패" in note for note in review.notes)
    assert not review.passed


def test_must_fix_fails_and_should_fix_is_shown_only() -> None:
    """must_fix 는 재작성 사유, should_fix 는 사람이 볼 것 — 제목 · 요약 · 태그(-1)는 그렇게 적는다.

    Given: must_fix 1(블록 -1) · should_fix 1(블록 2)인 검증, 기계 실패 1
    When: 합치면
    Then: 실패 2(기계 · must_fix), should_fix 1, must_fix 사유에 「제목 · 요약 · 태그」
    """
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
    """사람이 볼 검토 항목은 소제목 위치 · 우리말 종류로, 재작성 사유는 블록 번호 · 영어 코드 그대로 (D116).

    재작성 AI 는 블록 번호로 고칠 자리를 찾는다 — 사람용 표기를 거기까지 바꾸면 고칠 자리를 잃는다.

    Given: 소제목 「누가 받나요」 아래 블록 2 의 should_fix 하나와 must_fix 하나
    When: 합치면
    Then: should_fix 는 「[오해 소지] 소제목 「누가 받나요」 아래: …」, must_fix 사유는 「[검증 · overclaim] 블록 2: …」
    """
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
    """검증을 여러 번 돌리면 지적을 모두 합친다 — 같은 블록 · 같은 인용은 하나로, 엄격도가 갈리면 반드시 쪽 (D135).

    Given: 첫 검증 — 블록 2 「모두 받습니다」 검토 · 블록 0 「도입」 검토,
           둘째 검증 — 블록 2 「모두  받습니다」(공백만 다름) 반드시 · 블록 -1 「제목」 검토
    When: 합치면
    Then: 지적 3개 — 블록 2 · 0 · -1 순서, 블록 2 는 반드시 하나
    """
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
    """합친 verdict 는 응답이 적은 verdict 가 아니라 합친 지적에서 다시 센다 — 반드시 고칠 것이 있어야 fail.

    Given: 두 검증 — 지적은 severities(없음이면 None), 두 응답 모두 verdict 를 기대와 반대로(said) 적음
    When: 합치면
    Then: expected — 어느 응답의 verdict 도 따르지 않는다
    """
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
    """숫자 판정은 이어 붙인다 — 여러 검증이 모두 관용 표현 · 글 구성이라 해야 넘어간다 (D38 · D135).

    Given: n1 — 첫 검증 idiom · 둘째 검증 unsupported, n2 — 둘 다 unsupported, n3 — 둘 다 structure
    When: 합쳐서 판정을 적용하면
    Then: 남는 것 n1 · n2, 넘긴 것 n3
    """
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
    """경계: 합칠 검증이 없으면 빈 통과를 만들지 않고 ValueError — 검증 실패를 통과로 바꾸지 않게.

    Given: 빈 목록
    When: 합치면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="검증"):
        merge_factchecks([])


def test_combine_keeps_mechanical_reasons_and_findings_apart_for_finalize() -> None:
    """AI 마무리에 넘길 것을 따로 둔다 — 자동 검사 사유(기계 · 근거 없는 숫자)와 AI 지적, 넘긴 숫자 (D136).

    Given: 기계 실패 1, 근거 없는 숫자 n2, 넘긴 숫자 n1 · n3, 반드시 1 · 검토 1
    When: 합치면
    Then: 자동 검사 사유 2개(기계 · n2), 지적 2개, 넘긴 숫자 꼬리표 2개
    """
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
    """마무리 AI 에게는 지적마다 id 를 붙여 넘기고 판정을 id 로 받는다 — 블록 번호 · 영어 종류는 재작성 사유와 같게.

    Given: 반드시 1(블록 2) · 검토 1(제목 영역)
    When: 마무리 사유를 만들면
    Then: f1 · f2 — 「[f1 · 반드시 고칠 것 · overclaim] 블록 2: …」, 「[f2 · 검토 항목 · misleading] 제목 …」
    """
    items = finalize_items([_finding(2, "모두", "must_fix", "overclaim"), _finding(-1, "제목", "should_fix")])

    texts = [finalize_text(item_id, finding) for item_id, finding in items.items()]

    assert texts == [
        "[f1 · 반드시 고칠 것 · overclaim] 블록 2: 「모두」 — r → f",
        "[f2 · 검토 항목 · misleading] 제목 · 썸네일 문구 · 요약 · 태그: 「제목」 — r → f",
    ]


def test_numbers_dismissed_before_finalize_stay_dismissed_only_in_the_same_context() -> None:
    """마무리 뒤에는 AI 숫자 판정을 다시 받지 않는다 — 앞 검증이 넘긴 숫자는 같은 숫자 · 같은 문맥일 때만 넘긴다 (D136).

    Given: 앞에서 넘긴 「13」(문맥 「13월의월급」), 마무리 원고에서 걸린 「13」 같은 문맥 · 「13」 다른 문맥 · 「24」
    When: 이어받으면
    Then: 사유 2개 — 다른 문맥의 13 과 24
    """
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
    """검증 응답이 낼 수 있는 종류는 모두 우리말 이름이 있다 — 빠지면 알림을 만들다 죽는다.

    Given: Finding.kind 의 선택지 전부
    When: 이름표를 찾으면
    Then: 빠진 것이 없고 남는 것도 없다
    """
    kinds = set(get_args(Finding.model_fields["kind"].annotation))

    assert set(KIND_LABELS) == kinds


def _source(source_id: str, url: str) -> Source:
    return Source.model_validate(
        {"id": source_id, "url": url, "title": "t", "publisher": "p", "published_at": None, "is_official": False}
    )


def test_dead_sources_and_facts_resting_only_on_them_are_dropped() -> None:
    """열리지 않는 출처는 빼고, 그 출처에만 기댄 사실도 뺀다 — 다른 출처도 있는 사실은 남긴다.

    Given: s1 정상 · s2 404 · s3 판단 보류(403), 사실 A(s2) · B(s1, s2) · C(s3)
    When: 정리하면
    Then: 출처 s1 · s3, 사실 B(s1) · C(s3), 뺀 것 설명 2개 (출처 s2 · 사실 A)
    """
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
