"""저장 전 대조 — 에디터에서 읽은 화면과 동작 계획의 대조 기준 (DESIGN §7.6 클릭 가드).

다르면 「저장」을 누르지 않는다. 화면은 에디터 DOM 을 본뜬 컴포넌트 목록으로 만든다 (SNAPSHOT_JS 의 결과 모양).
"""

from dataclasses import dataclass
from typing import Any, cast

from playwright.sync_api import Page

from blog_auto.models import ImageBlock, ParagraphBlock, TableBlock
from blog_auto.publisher.editor import compare, snapshot_from_components, wait_for_match
from blog_auto.publisher.plan import Expected, plan_editor

TITLE = "근로장려금 신청 정리"


def _p(text: str) -> ParagraphBlock:
    return ParagraphBlock(type="paragraph", text=text, align="left", source_ids=[], emphasis=[])


BLOCKS = [
    _p("가\n나"),
    TableBlock(
        type="table",
        headers=["항목", "내용"],
        rows=[["대상", "청년"]],
        caption="표 설명",
        source_ids=[],
    ),
    _p("뒤"),
    ImageBlock(type="image", kind="illustration", spec="절차", alt="그림", caption="설명"),
    _p("끝"),
]


def _expected() -> Expected:
    plan = plan_editor(TITLE, BLOCKS)
    assert plan.expected is not None
    return plan.expected


def _image(
    *, caption: str = "", ai: bool = False, representative: bool = False, align: str = "center"
) -> dict[str, Any]:
    return {
        "kind": "se-image",
        "text": "",
        "paragraphs": [],
        "image": {"caption": caption, "ai": ai, "representative": representative},
        "align": align,
    }


def _text(*paragraphs: str) -> dict[str, Any]:
    return {"kind": "se-text", "text": "\n".join(paragraphs), "paragraphs": list(paragraphs), "image": None}


def _editor(**changes: Any) -> list[dict[str, Any]]:
    """계획대로 들어간 에디터 — 표 앞 빈 줄은 앞 문단 컴포넌트 끝에, 표 뒤는 캡션 · 빈 줄 · 문단 (P12 에서 본 모양)."""
    components: list[dict[str, Any]] = [
        {"kind": "se-documentTitle", "text": changes.get("title", TITLE), "paragraphs": [], "image": None},
        changes.get("title_card", _image(representative=True)),
        _text(changes.get("first", "가"), "나", ""),
        {"kind": "se-table", "text": "항목\n내용\n대상\n청년", "paragraphs": [], "image": None},
        _text("표 설명", "", "뒤"),
        changes.get("illustration", _image(caption="설명", ai=True)),
        _text("끝"),
    ]
    return [component for component in components if component["kind"] not in changes.get("drop", ())]


def test_editor_as_planned_has_no_differences() -> None:
    """계획대로 들어간 에디터는 다른 점이 없다 — 저장 버튼을 누를 수 있는 유일한 경우.

    Given: 문단 · 캡션 있는 에디터 표 · 문단 · 캡션 있는 일러스트 · 문단 글과, 그대로 들어간 화면
    When: 대조하면
    Then: 다른 점 없음
    """
    assert compare(_expected(), snapshot_from_components(_editor())) == []


def test_stray_typed_character_is_caught() -> None:
    """섞여 들어간 글자(사람이 다른 앱에 치던 「ㅜ」)는 그 줄 번호로 걸린다 (P6).

    Given: 첫 줄 끝에 「ㅜ」가 붙은 화면
    When: 대조하면
    Then: 1번째 줄이 다르다는 사유
    """
    problems = compare(_expected(), snapshot_from_components(_editor(first="가ㅜ")))

    assert len(problems) == 1
    assert problems[0].startswith("본문 1번째 줄이 다릅니다")


def test_missing_table_is_caught() -> None:
    """컴포넌트가 빠지면 줄 · 컴포넌트 수가 걸린다.

    Given: 에디터 표가 빠진 화면
    When: 대조하면
    Then: se-table 수 사유가 있다
    """
    problems = compare(_expected(), snapshot_from_components(_editor(drop=("se-table",))))

    assert any(problem.startswith("se-table 수가 다릅니다") for problem in problems)


def test_ai_mark_on_title_card_is_caught() -> None:
    """「AI 활용 설정」은 일러스트만 — 제목 카드에 켜져 있거나 일러스트에 꺼져 있으면 걸린다 (D41).

    Given: 제목 카드에 켜진 화면, 일러스트에 꺼진 화면
    When: 대조하면
    Then: 각각 그 이미지 번호의 사유
    """
    on_card = _editor(title_card=_image(ai=True, representative=True))
    off_illustration = _editor(illustration=_image(caption="설명", ai=False))

    assert compare(_expected(), snapshot_from_components(on_card)) == [
        "이미지 0 「AI 활용 설정」이 켜져 있습니다 — 일러스트만 켭니다 (D41)"
    ]
    assert compare(_expected(), snapshot_from_components(off_illustration)) == [
        "이미지 1 「AI 활용 설정」이 꺼져 있습니다 — 일러스트만 켭니다 (D41)"
    ]


def test_caption_and_representative_are_checked() -> None:
    """사진 설명이 다르거나 대표가 제목 카드가 아니면 걸린다 (D101 · P11).

    Given: 사진 설명이 빈 화면, 대표가 일러스트인 화면
    When: 대조하면
    Then: 사진 설명 사유, 대표 사유
    """
    no_caption = _editor(illustration=_image(caption="", ai=True))
    wrong_cover = _editor(title_card=_image(), illustration=_image(caption="설명", ai=True, representative=True))

    assert any(
        "사진 설명이 다릅니다" in problem for problem in compare(_expected(), snapshot_from_components(no_caption))
    )
    assert any("대표 이미지가" in problem for problem in compare(_expected(), snapshot_from_components(wrong_cover)))


@dataclass
class LatePage:
    """마지막 문단이 몇 번 읽은 뒤에야 그려지는 에디터 — 그 전까지는 마지막 텍스트 컴포넌트가 없다."""

    late_reads: int
    reads: int = 0

    def evaluate(self, script: str) -> list[dict[str, Any]]:
        self.reads += 1
        components = _editor()
        return components if self.reads > self.late_reads else components[:-1]


def test_picture_not_centered_is_caught() -> None:
    """이미지 · 스티커가 가운데가 아니면 걸린다 — 넣으면 앞 문단의 왼쪽 정렬을 따라 들어간다 (D57).

    Given: 제목 카드가 왼쪽 정렬인 화면, 스티커가 왼쪽 정렬인 화면
    When: 대조하면
    Then: 정렬 사유 하나씩 — 어느 것이 무슨 정렬인지 보인다
    """
    left_card = _editor(title_card=_image(representative=True, align="left"))
    sticker = {"kind": "se-sticker", "text": "", "paragraphs": [], "image": None, "align": "left"}
    left_sticker = [*_editor(), sticker]

    card_problems = compare(_expected(), snapshot_from_components(left_card))
    sticker_problems = [
        problem for problem in compare(_expected(), snapshot_from_components(left_sticker)) if "가운데 정렬" in problem
    ]

    assert card_problems == ["가운데 정렬이 아닌 이미지 · 스티커가 있습니다 (D57) — ['se-image 0: left']"]
    assert sticker_problems == ["가운데 정렬이 아닌 이미지 · 스티커가 있습니다 (D57) — ['se-sticker 2: left']"]


def test_late_paste_is_waited_for_but_a_real_mismatch_is_not() -> None:
    """마지막 붙여넣기가 늦게 그려지면 맞을 때까지 다시 읽고, 끝내 다르면 그 다른 점을 돌려준다 ([실측] 2026-11-19).

    Given: 두 번 읽을 때까지 마지막 문단이 없는 화면, 끝까지 없는 화면(기다림 상한 0.3초)
    When: 맞을 때까지 대조하면
    Then: 앞은 다른 점 없음(세 번째에 맞음), 뒤는 마지막 줄 사유
    """
    late = LatePage(late_reads=2)
    missing = LatePage(late_reads=10_000)

    assert wait_for_match(cast(Page, late), _expected()) == []
    assert late.reads == 3
    problems = wait_for_match(cast(Page, missing), _expected(), timeout=0.3)
    assert any(problem.startswith("본문 9번째 줄이 다릅니다") for problem in problems)


def test_snapshot_counts_blank_paragraphs_only_in_text_components() -> None:
    """빈 문단은 본문 텍스트 컴포넌트의 빈 · 공백뿐인 문단만 센다 — 제목은 공백을 정리해 읽는다.

    Given: 빈 문단 · 공백 한 칸 문단이 든 텍스트 컴포넌트, 공백이 겹친 제목
    When: 화면을 읽으면
    Then: 빈 문단 2, 제목은 공백 하나로
    """
    snapshot = snapshot_from_components(
        [
            {"kind": "se-documentTitle", "text": "  근로장려금   신청 ", "paragraphs": [], "image": None},
            _text("가", "", " ", "나"),
        ]
    )

    assert snapshot.blanks == 2
    assert snapshot.title == "근로장려금 신청"
    assert snapshot.lines == ("가", "나")


def _quote_snapshot(layout: str) -> list[dict[str, Any]]:
    return [
        {"kind": "se-documentTitle", "text": TITLE, "paragraphs": [], "image": None},
        {"kind": "se-quotation", "text": "핵심", "paragraphs": [], "image": None, "layout": layout},
    ]


def test_quote_layout_is_compared() -> None:
    """인용구 모양도 대조한다 — 말풍선으로 바꾸지 못한 채 저장하지 않게 (D126 · P19).

    Given: 말풍선 하나를 기대하는 대조 기준, 에디터의 인용구가 말풍선 · 따옴표인 두 화면
    When: 대조하면
    Then: 말풍선이면 차이 없음, 따옴표면 「인용구 모양」 차이
    """
    expected = Expected(
        title=TITLE,
        lines=("핵심",),
        components={"se-quotation": 1},
        blanks=0,
        images=(),
        quote_layouts=("quotation_bubble",),
    )

    same = compare(expected, snapshot_from_components(_quote_snapshot("quotation_bubble")))
    different = compare(expected, snapshot_from_components(_quote_snapshot("default")))

    assert same == []
    assert len(different) == 1 and "인용구 모양" in different[0]
