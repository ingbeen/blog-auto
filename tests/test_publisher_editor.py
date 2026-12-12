from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

from blog_auto.config import PublisherConfig, load_settings
from blog_auto.models import ImageBlock, ParagraphBlock, TableBlock
from blog_auto.publisher.editor import (
    Editor,
    EditorError,
    check_paste,
    compare,
    paste_type,
    read_body_fonts,
    snapshot_from_components,
    wait_for_match,
)
from blog_auto.publisher.plan import Action, EditorPlan, Expected, PasteHtml, TypeHeading, plan_editor

TITLE = "근로장려금 신청 정리"
ACCENT = "#1B6B50"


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
    plan = plan_editor(TITLE, BLOCKS, accent_color=ACCENT)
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


def test_paste_the_editor_took_passes() -> None:
    check_paste({"defaultPrevented": True}, "붙여넣기")


@pytest.mark.parametrize(
    ("result", "word"),
    [
        ({"defaultPrevented": False}, "받지 않았습니다"),
        ({"error": "active element is not the input buffer", "active": "BODY#"}, "입력 칸"),
    ],
    ids=["editor_ignored_the_paste", "focus_outside_the_input_buffer"],
)
def test_paste_the_editor_did_not_take_stops(result: dict[str, Any], word: str) -> None:
    with pytest.raises(EditorError, match=word):
        check_paste(result, "붙여넣기")


@pytest.mark.parametrize(
    ("name", "media_type"),
    [("block-1-photo.jpg", "image/jpeg"), ("photo.JPEG", "image/jpeg"), ("title-card.png", "image/png")],
)
def test_a_picture_is_pasted_with_the_type_of_its_file(name: str, media_type: str) -> None:
    assert paste_type(Path(name)) == media_type


def test_a_picture_that_is_not_png_or_jpg_is_refused_before_pasting() -> None:
    with pytest.raises(EditorError, match="png · jpg"):
        paste_type(Path("anim.gif"))


def test_editor_as_planned_has_no_differences() -> None:
    assert compare(_expected(), snapshot_from_components(_editor())) == []


def test_stray_typed_character_is_caught() -> None:
    problems = compare(_expected(), snapshot_from_components(_editor(first="가ㅜ")))

    assert len(problems) == 1
    assert problems[0].startswith("본문 1번째 줄이 다릅니다")


def test_missing_table_is_caught() -> None:
    problems = compare(_expected(), snapshot_from_components(_editor(drop=("se-table",))))

    assert any(problem.startswith("se-table 수가 다릅니다") for problem in problems)


def test_ai_mark_on_title_card_is_caught() -> None:
    on_card = _editor(title_card=_image(ai=True, representative=True))
    off_illustration = _editor(illustration=_image(caption="설명", ai=False))

    assert compare(_expected(), snapshot_from_components(on_card)) == [
        "이미지 0 「AI 활용 설정」이 켜져 있습니다 — 일러스트 · 생성 사진만 켭니다"
    ]
    assert compare(_expected(), snapshot_from_components(off_illustration)) == [
        "이미지 1 「AI 활용 설정」이 꺼져 있습니다 — 일러스트 · 생성 사진만 켭니다"
    ]


def test_wrong_caption_or_representative_is_caught() -> None:
    no_caption = _editor(illustration=_image(caption="", ai=True))
    wrong_cover = _editor(title_card=_image(), illustration=_image(caption="설명", ai=True, representative=True))

    assert any(
        "사진 설명이 다릅니다" in problem for problem in compare(_expected(), snapshot_from_components(no_caption))
    )
    assert any("대표 이미지가" in problem for problem in compare(_expected(), snapshot_from_components(wrong_cover)))


@dataclass
class LatePage:
    late_reads: int
    reads: int = 0

    def evaluate(self, script: str) -> list[dict[str, Any]]:
        self.reads += 1
        components = _editor()
        return components if self.reads > self.late_reads else components[:-1]


def test_picture_not_centered_is_caught() -> None:
    left_card = _editor(title_card=_image(representative=True, align="left"))
    sticker = {"kind": "se-sticker", "text": "", "paragraphs": [], "image": None, "align": "left"}
    left_sticker = [*_editor(), sticker]

    card_problems = compare(_expected(), snapshot_from_components(left_card))
    sticker_problems = [
        problem for problem in compare(_expected(), snapshot_from_components(left_sticker)) if "가운데 정렬" in problem
    ]

    assert card_problems == ["가운데 정렬이 아닌 이미지 · 스티커가 있습니다 — ['se-image 0: left']"]
    assert sticker_problems == ["가운데 정렬이 아닌 이미지 · 스티커가 있습니다 — ['se-sticker 2: left']"]


def test_late_paste_is_waited_for_but_a_real_mismatch_is_not() -> None:
    late = LatePage(late_reads=2)
    missing = LatePage(late_reads=10_000)

    assert wait_for_match(cast(Page, late), _expected()) == []
    assert late.reads == 3
    problems = wait_for_match(cast(Page, missing), _expected(), timeout=0.3)
    assert any(problem.startswith("본문 9번째 줄이 다릅니다") for problem in problems)


def test_snapshot_counts_blank_paragraphs_only_in_text_components() -> None:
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


def test_quote_layout_other_than_planned_is_caught() -> None:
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


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(channel="chrome", headless=True)
        yield launched
        launched.close()


EDITOR_BODY = """
<article class="se-components-wrap">
  <div class="se-component se-documentTitle">
    <p class="se-text-paragraph"><span style="font-size:32px">제목</span></p>
  </div>
  <div class="se-component se-text">
    <p class="se-text-paragraph se-text-paragraph-align-left" style="line-height:1.9">
      <span class="se-ff-a se-fs16" style="font-family:Arial;font-size:16px">본문 하나</span></p>
    <p class="se-text-paragraph se-text-paragraph-align-left" style="line-height:1.9">
      <span class="se-ff-a se-fs16" style="font-family:Arial;font-size:16px">본문 둘</span></p>
    <p class="se-text-paragraph"><span>&#8203;</span></p>
  </div>
  <div class="se-component se-image">
    <p class="se-text-paragraph"><span style="font-size:13px">사진 설명</span></p>
  </div>
  <div class="se-component se-text">
    <p class="se-text-paragraph" style="line-height:1.5"><span style="font-family:Arial;font-size:20px">큰 글</span></p>
  </div>
</article>
"""


def test_body_fonts_are_grouped_per_style_without_title_captions_or_blank_paragraphs(browser: Browser) -> None:
    page = browser.new_page()
    page.set_content(EDITOR_BODY)

    fonts = read_body_fonts(page)

    page.close()
    assert [(font["font_size"], font["line_height"], font["paragraphs"]) for font in fonts] == [
        ("16px", "30.4px", 2),
        ("20px", "30px", 1),
    ]
    assert fonts[0]["classes"] == "se-ff-a se-fs16"


FAKE_EDITOR = """
<article class="se-components-wrap">
  <div class="se-component se-text"><p class="se-text-paragraph">앞 문단</p></div>
</article>
<button id="heading-item" style="display:none" onclick="addHeading()">소제목</button>
<button onclick="document.getElementById('heading-item').style.display = 'inline'">문단 서식 변경</button>
<script>
window.enters = 0;
window.pastes = [];
const paragraphs = () => document.querySelectorAll('article > .se-text p.se-text-paragraph').length;
function addHeading() {
  document.querySelector('article').insertAdjacentHTML('beforeend', '<div class="se-component se-sectionTitle"></div>');
}
const frame = document.createElement('iframe');
frame.id = 'input_buffer0';
document.body.appendChild(frame);
const input = frame.contentDocument;
input.body.tabIndex = 0;
function append(text) {
  const texts = document.querySelectorAll('article > .se-component.se-text');
  const paragraph = document.createElement('p');
  paragraph.className = 'se-text-paragraph';
  paragraph.textContent = text;
  texts[texts.length - 1].appendChild(paragraph);
}
function later(ms, draw) {
  if (ms) { setTimeout(draw, ms); } else { draw(); }
}
input.addEventListener('keydown', event => {
  if (event.key !== 'Enter') return;
  const press = window.enters++;
  if (window.timing.dropped.includes(press)) return;
  later(window.timing.enterMs, () => append('\\u200b'));
});
input.addEventListener('paste', event => {
  window.pastes.push(paragraphs());
  event.preventDefault();
  const text = event.clipboardData.getData('text/plain');
  later(window.timing.pasteMs, () => append(text));
});
</script>
"""
FOCUS_INPUT_JS = """timing => {
  window.timing = timing;
  const frame = document.getElementById('input_buffer0');
  frame.contentWindow.focus();
  frame.contentDocument.body.focus();
}"""
PASTE_ONLY = PasteHtml(
    html="<p>앞 붙여넣기</p>", text="앞 붙여넣기", enter_before=False, left_first=False, heading_last=False
)
PASTE_AFTER_ENTER = PasteHtml(
    html="<p><br></p><p>뒤</p>", text="뒤", enter_before=True, left_first=False, heading_last=False
)


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    opened = browser.new_page()
    yield opened
    opened.close()


@pytest.fixture
def rules(write_config: Callable[[dict[str, str]], Path], tmp_path: Path) -> PublisherConfig:
    return load_settings(write_config({}), tmp_path / ".env").publisher


@pytest.fixture
def fast_enter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("blog_auto.publisher.editor.STEP_TIMEOUT_SECONDS", 0.5)


def _fake_editor(page: Page, *, dropped: list[int], enter_ms: int = 0, paste_ms: int = 0) -> None:
    page.set_content(FAKE_EDITOR)
    page.evaluate(FOCUS_INPUT_JS, {"dropped": dropped, "enterMs": enter_ms, "pasteMs": paste_ms})


def _write(page: Page, rules: PublisherConfig, *actions: Action) -> None:
    Editor(page, rules, lambda: None).write(EditorPlan(actions=actions, expected=None, problems=()), {}, {})


def _typed(page: Page) -> dict[str, Any]:
    return page.evaluate("() => ({enters: window.enters, pastes: window.pastes, paragraphs: paragraphs()})")


def test_an_enter_the_editor_took_is_pressed_once_before_the_paste(
    page: Page, rules: PublisherConfig, fast_enter: None
) -> None:
    _fake_editor(page, dropped=[])

    _write(page, rules, PASTE_AFTER_ENTER)

    assert _typed(page) == {"enters": 1, "pastes": [2], "paragraphs": 3}


def test_a_dropped_enter_is_pressed_again_so_the_paste_lands_on_one_new_paragraph(
    page: Page, rules: PublisherConfig, fast_enter: None
) -> None:
    _fake_editor(page, dropped=[0])

    _write(page, rules, PASTE_AFTER_ENTER)

    assert _typed(page) == {"enters": 2, "pastes": [2], "paragraphs": 3}


def test_a_dropped_enter_is_caught_even_when_the_paste_before_it_is_drawn_late(
    page: Page, rules: PublisherConfig, fast_enter: None
) -> None:
    _fake_editor(page, dropped=[0], paste_ms=100)

    _write(page, rules, PASTE_ONLY, PASTE_AFTER_ENTER)

    assert {key: _typed(page)[key] for key in ("enters", "pastes")} == {"enters": 2, "pastes": [1, 3]}


def test_a_slow_enter_within_the_step_timeout_is_not_pressed_twice(page: Page, rules: PublisherConfig) -> None:
    _fake_editor(page, dropped=[], enter_ms=2500)

    _write(page, rules, PASTE_AFTER_ENTER)

    assert _typed(page) == {"enters": 1, "pastes": [2], "paragraphs": 3}


def test_an_enter_the_editor_never_takes_stops_before_pasting(
    page: Page, rules: PublisherConfig, fast_enter: None
) -> None:
    _fake_editor(page, dropped=list(range(10)))

    with pytest.raises(EditorError, match="Enter"):
        _write(page, rules, PASTE_AFTER_ENTER)

    assert _typed(page)["pastes"] == []


def test_a_dropped_blank_line_enter_before_a_heading_is_pressed_again(
    page: Page, rules: PublisherConfig, fast_enter: None
) -> None:
    _fake_editor(page, dropped=[1])

    _write(page, rules, TypeHeading(text="소제목 글", enter_before=True, left_first=False, blank_before=True))

    assert _typed(page)["paragraphs"] == 3
