"""검사 묶음 — 열리지 않는 출처 빼기, AI 숫자 판정은 좁은 문으로만, 검증 결과 합치기 (D36 · D95 · D116)."""

from typing import Any, get_args

from blog_auto.gates.numbers import NumberFlag
from blog_auto.gates.sources import UrlCheck, UrlStatus
from blog_auto.models import Fact, FactCheck, Finding, HeadingBlock, NumberReview, ParagraphBlock, Research, Source
from blog_auto.writer.research import drop_dead_sources
from blog_auto.writer.review import KIND_LABELS, apply_number_reviews, combine, number_ids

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
