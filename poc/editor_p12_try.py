"""P12 — 08 단계 에디터 실험 (docs/POC.md P12).

빈 줄(D37) · 캡션 · 「AI 활용 설정」(D41) · 사진 설명 · 스티커 미리 확인 · 미리보기.
세션 크롬(editor_session.py start)에 붙어 시도 하나를 하고 연결을 끊는다 (P6 방식).
실험 글은 하나 — 제목 `[테스트] 08 실험 <시각>`.
- 모든 클릭은 safe_click · safe_click_text 로만 한다
- 키 입력 전에는 포커스가 버튼 · 링크가 아닌지 본다 (editor_p6_try)
- 넣은 내용의 기대값을 poc/out/p12-expected.json 에 쌓는다 — 저장 전 대조의 기준
- 크롬 창을 앞으로 가져오지 않는다. 이어쓰기 팝업이 뜨면 누르지 않고 멈춘다 (D65)

실행: uv run python poc/editor_p12_try.py <시도>   (시도 목록은 인자 없이 실행)
"""

import html
import json
import re
import sys
import time
from collections.abc import Callable
from typing import Any

from editor_common import OUT_DIR, Recorder, pause, run_stamp
from editor_p6_try import BODY_PLACEHOLDER, paste_html, paste_image, press, type_text
from editor_p7_save import READ_JS, SCROLLER_JS, TEXT_COMPONENTS, _cancel_resume, _draft_count, _open_editor
from playwright.sync_api import BrowserContext, Dialog, Locator, Page, sync_playwright

from blog_auto.browser import chrome
from blog_auto.config import REPO_ROOT, Settings, load_settings
from blog_auto.models import (
    Block,
    DisclaimerBlock,
    DividerBlock,
    HeadingBlock,
    ListBlock,
    ParagraphBlock,
    PostPackage,
    TableBlock,
)
from blog_auto.publisher.guard import INTERACTIVE_SELECTOR, blocked_reason, safe_click, safe_click_text

TITLE_PREFIX = "[테스트] 08 실험"
EXPECTED_FILE = OUT_DIR / "p12-expected.json"
REAL_POST_DIR = REPO_ROOT / "runs" / "20261118-2132-9309" / "post-01-k34"
SETTLE_SECONDS = 1.5
PANEL_WAIT_SECONDS = 1
STICKER_PACK = "cafe_001"
# 있는 스티커(P6 · P7 에서 넣어 봄)와 없는 스티커 — 미리 확인이 둘을 가르는지
STICKER_PRESENT = f"{STICKER_PACK}-1"
STICKER_ABSENT = f"{STICKER_PACK}-999"
# 붙여넣기 안의 빈 문단 — <p></p> 는 에디터가 버림 ([실측] 2026-11-19 blank-probe)
BLANK = "<p><br></p>"

# 컴포넌트마다 문단을 빈 문단까지 그대로 — 빈 줄이 남았는지 본다
PARAGRAPHS_JS = """() => [...document.querySelectorAll('article.se-components-wrap > .se-component')].map(c => ({
  kind: [...c.classList].find(n => n.startsWith('se-') && n !== 'se-component' && !n.startsWith('se-l-')),
  paragraphs: [...c.querySelectorAll('p.se-text-paragraph')].map(p => ({
    text: p.innerText,
    html: p.innerHTML.slice(0, 300),
    classes: p.className,
  })),
}))"""

Trial = Callable[[Page, Settings], None]
TRIALS: dict[str, Trial] = {}


def trial(name: str) -> Callable[[Trial], Trial]:
    def register(function: Trial) -> Trial:
        TRIALS[name] = function
        return function

    return register


# ---------------------------------------------------------------- 기대값 (저장 전 대조의 기준)


def _load_expected() -> dict[str, Any]:
    return json.loads(EXPECTED_FILE.read_text(encoding="utf-8"))


def _save_expected(expected: dict[str, Any]) -> None:
    EXPECTED_FILE.write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _expect(lines: list[str], *, blanks: int = 0, **components: int) -> None:
    """blanks: 새로 생길 빈 문단(공백뿐인 것 포함) 수."""
    expected = _load_expected()
    expected["lines"] += [" ".join(line.split()) for line in lines if line.strip()]
    expected["blanks"] = expected.get("blanks", 0) + blanks
    for kind, count in components.items():
        key = kind.replace("_", "-")
        expected["components"][key] = expected["components"].get(key, 0) + count
    _save_expected(expected)


# ---------------------------------------------------------------- 탭


def _editor_tab(context: BrowserContext) -> Page:
    tabs = [page for page in context.pages if "/postwrite" in page.url]
    if len(tabs) != 1:
        raise SystemExit(f"글쓰기 탭이 {len(tabs)}개 — 정확히 1개일 때만 이어서 합니다: {[page.url for page in tabs]}")
    return tabs[0]


def paragraphs(page: Page) -> list[dict[str, Any]]:
    return page.evaluate(PARAGRAPHS_JS)


def _print_last_text(page: Page) -> None:
    texts = [c for c in paragraphs(page) if c["kind"] == "se-text"]
    if not texts:
        print("본문 텍스트 컴포넌트 없음")
        return
    for paragraph in texts[-1]["paragraphs"]:
        print(f"  {paragraph['text']!r:<40} html={paragraph['html']!r}")


# ---------------------------------------------------------------- 시도


@trial("sticker-precheck")
def _sticker_precheck(page: Page, settings: Settings) -> None:
    """글을 쓰기 전 스티커 미리 확인 — 패널을 열어 팩 탭을 누르고 스티커 이름표 수만 센 뒤 닫는다 (E5)."""
    rules = settings.publisher
    pause(settings)
    safe_click(page, "스티커 추가", rules)
    time.sleep(PANEL_WAIT_SECONDS)
    pause(settings)
    safe_click(page, STICKER_PACK, rules)
    time.sleep(PANEL_WAIT_SECONDS)
    counts = {
        label: page.get_by_role("button", name=label, exact=True).count() for label in (STICKER_PRESENT, STICKER_ABSENT)
    }
    Recorder("p12-sticker-precheck").save_text("aria.yaml", page.locator("body").aria_snapshot())
    pause(settings)
    safe_click(page, "팝업 닫기", rules)
    time.sleep(PANEL_WAIT_SECONDS)
    active = page.evaluate("() => document.activeElement ? document.activeElement.tagName : null")
    print(f"스티커 이름표 수: {counts} — 패널을 닫은 뒤 포커스: {active}")


@trial("title")
def _title(page: Page, settings: Settings) -> None:
    """제목 — 자리표시 「제목」을 눌러 키 입력. 기대값 파일을 새로 시작한다."""
    title = f"{TITLE_PREFIX} {run_stamp()}"
    _save_expected({"title": title, "lines": [], "components": {}, "captions": {}, "ai_marked": []})
    safe_click_text(page, "제목", settings.publisher)
    type_text(page, settings, title)


@trial("body-start")
def _body_start(page: Page, settings: Settings) -> None:
    """본문 자리표시를 눌러 커서를 두고 제목 카드(실제 패키지의 것)를 붙여넣는다 — 첫 이미지가 「대표」."""
    safe_click_text(page, BODY_PLACEHOLDER, settings.publisher)
    paste_image(page, settings, REAL_POST_DIR / "images" / "title-card.png")
    _expect([], se_image=1)


# (이름, 붙여넣을 HTML, 남는 빈 문단 수 — [실측] 2026-11-19 첫 실행: <p></p> 는 사라지고 &nbsp; 는 공백 한 칸 문단)
BLANK_PROBES = (
    ("br", "<p>빈 줄 시험 A 위</p><p><br></p><p>빈 줄 시험 A 아래</p>", 1),
    ("empty", "<p>빈 줄 시험 B 위</p><p></p><p>빈 줄 시험 B 아래</p>", 0),
    ("nbsp", "<p>빈 줄 시험 C 위</p><p>&nbsp;</p><p>빈 줄 시험 C 아래</p>", 1),
)


@trial("blank-probe")
def _blank_probe(page: Page, settings: Settings) -> None:
    """빈 문단을 넣는 법 (E2) — 한 번의 붙여넣기 안 빈 문단 3가지 · Enter 두 번 · 빈 문단으로 시작하는 붙여넣기.

    제목 카드 바로 뒤(빈 첫 문단)에서 시작한다. 시도마다 마지막 텍스트 컴포넌트의 문단을 빈 것까지 남긴다.
    """
    results: dict[str, Any] = {}
    for number, (name, probe, blanks) in enumerate(BLANK_PROBES):
        if number:
            press(page, settings, "Enter")
        paste_html(page, settings, probe, probe)
        time.sleep(SETTLE_SECONDS)
        results[name] = paragraphs(page)
        _expect([f"빈 줄 시험 {'ABC'[number]} 위", f"빈 줄 시험 {'ABC'[number]} 아래"], blanks=blanks)
    # Enter 두 번 — 두 번째 Enter 가 빈 문단을 남기는지
    press(page, settings, "Enter")
    paste_html(page, settings, "<p>빈 줄 시험 D 위</p>", "D")
    press(page, settings, "Enter")
    press(page, settings, "Enter")
    paste_html(page, settings, "<p>빈 줄 시험 D 아래</p>", "D")
    time.sleep(SETTLE_SECONDS)
    results["enter"] = paragraphs(page)
    _expect(["빈 줄 시험 D 위", "빈 줄 시험 D 아래"], blanks=1)
    # Enter 한 번 뒤 빈 문단으로 시작하는 붙여넣기 — 블록 사이 빈 줄을 붙여넣기로 넣을 수 있는지
    press(page, settings, "Enter")
    paste_html(page, settings, f"{BLANK}<p>빈 줄 시험 E 아래</p>", "E")
    time.sleep(SETTLE_SECONDS)
    results["lead"] = paragraphs(page)
    _expect(["빈 줄 시험 E 아래"], blanks=1)
    path = Recorder("p12-blank-probe").save_json("paragraphs.json", results)
    _print_last_text(page)
    print(f"시도별 문단: {path}")


# ---------------------------------------------------------------- 빈 줄 모양 (D37) — 실제 패키지 블록으로

# 문단 · 소제목 · 문단 3 · 표(+캡션) · 문단 2 · 소제목 · 문단 · 목록 · 문단 · 문단 · 구분선 · 소제목 · 문단
SHAPE_BLOCK_INDEXES = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 20, 21, 22, 23)
# 이름 → (설명, 블록 안 줄마다 빈 줄, 소제목 · 표 · 목록 · 구분선 앞뒤에도 빈 줄)
SHAPES = {
    "1": ("줄마다 빈 줄 + 블록 사이 (소제목 · 표 · 목록 · 구분선 앞뒤 포함)", True, True),
    "2": ("블록 사이만 (소제목 · 표 · 목록 · 구분선 앞뒤 포함)", False, True),
    "3": ("문단 블록끼리만 (소제목 · 표 · 목록 · 구분선 앞뒤에는 없음)", False, False),
}
# 에디터 표에는 캡션 칸이 없어 표 바로 아래 문단으로 (N1, 2026-11-19)
CAPTION_STYLE = "color:#777777"
TABLE_BORDER = "border:1px solid #333"
HEADING_WAIT_SECONDS = 1


def _paragraph_like(block: Block) -> bool:
    return isinstance(block, ParagraphBlock | DisclaimerBlock)


def _blank_between(before: Block, after: Block, around_components: bool) -> bool:
    return around_components or (_paragraph_like(before) and _paragraph_like(after))


def _paragraph_parts(block: Block, every_line: bool) -> tuple[str, int]:
    """(HTML, 그 안의 빈 문단 수)."""
    if not isinstance(block, ParagraphBlock | DisclaimerBlock):
        raise RuntimeError(f"내부 불변조건 위반 — 문단이 아닌 블록: {block.type!r}")
    lines = [f"<p>{html.escape(line)}</p>" for line in block.text_lines()]
    if every_line:
        return BLANK.join(lines), len(lines) - 1
    return "".join(lines), 0


def _structural_html(block: ListBlock | TableBlock) -> str:
    if isinstance(block, ListBlock):
        tag = "ol" if block.ordered else "ul"
        return f"<{tag}>" + "".join(f"<li>{html.escape(item)}</li>" for item in block.items) + f"</{tag}>"
    cell = f'style="{TABLE_BORDER}"'
    head = "<tr>" + "".join(f"<th {cell}>{html.escape(header)}</th>" for header in block.headers) + "</tr>"
    rows = "".join(
        "<tr>" + "".join(f"<td {cell}>{html.escape(value)}</td>" for value in row) + "</tr>" for row in block.rows
    )
    table = f'<table style="border-collapse:collapse;{TABLE_BORDER}">{head}{rows}</table>'
    if block.caption:
        table += f'<p><span style="{CAPTION_STYLE}">{html.escape(block.caption)}</span></p>'
    return table


def _make_heading(page: Page, settings: Settings) -> None:
    pause(settings)
    safe_click(page, "문단 서식 변경", settings.publisher)
    time.sleep(HEADING_WAIT_SECONDS)
    pause(settings)
    safe_click(page, "소제목", settings.publisher)


def _write_shape(page: Page, settings: Settings, key: str) -> None:
    """모양 하나 — 커서가 앞 내용의 문단 끝에 있다고 보고 시작한다. 묶음 규칙은 poc/e2e.py 의 editor_plan 과 같다."""
    description, every_line, around = SHAPES[key]
    package = PostPackage.model_validate_json((REAL_POST_DIR / "post.json").read_text(encoding="utf-8"))
    label = ParagraphBlock(type="paragraph", text=f"[모양 {key}] {description}", align="left", source_ids=[])
    items: list[Block] = [label, *(package.blocks[index] for index in SHAPE_BLOCK_INDEXES)]
    # 앞 모양 · 빈 줄 시험의 마지막 문단과도 빈 줄로 띄움
    previous: Block = label
    blanks = 0
    headings = 0
    lines: list[str] = []
    position = 0
    while position < len(items):
        block = items[position]
        blank = _blank_between(previous, block, around)
        if isinstance(block, HeadingBlock):
            press(page, settings, "Enter")
            if blank:
                press(page, settings, "Enter")
                blanks += 1
            type_text(page, settings, block.text)
            _make_heading(page, settings)
            lines.append(block.text)
            headings += 1
            previous = block
            position += 1
            continue
        parts: list[str] = []
        pasted: list[str] = []
        if blank:
            parts.append(BLANK)
            blanks += 1
        if isinstance(block, ListBlock | TableBlock):
            following = items[position + 1]
            parts.append(_structural_html(block))
            pasted += block.text_lines()
            if _blank_between(block, following, around):
                parts.append(BLANK)
                blanks += 1
            html_part, inner = _paragraph_parts(following, every_line)
            parts.append(html_part)
            blanks += inner
            pasted += following.text_lines()
            previous = following
            position += 2
        else:
            html_part, inner = _paragraph_parts(block, every_line)
            parts.append(html_part)
            blanks += inner
            pasted += block.text_lines()
            previous = block
            position += 1
        heading_last = False
        # 구분선은 앞 문단 · 뒤 문단(또는 소제목)과 한 번에 — 시험한 모양 「<p>앞</p><hr><p>뒤</p>」
        while position < len(items) and isinstance(items[position], DividerBlock):
            divider, following = items[position], items[position + 1]
            if _blank_between(previous, divider, around):
                parts.append(BLANK)
                blanks += 1
            parts.append("<hr>")
            # 구분선 바로 뒤 빈 문단 + 소제목은 빈 문단이 사라짐 ([실측] 2026-11-19 모양 1)
            if _blank_between(divider, following, around) and not isinstance(following, HeadingBlock):
                parts.append(BLANK)
                blanks += 1
            position += 2
            previous = following
            if isinstance(following, HeadingBlock):
                parts.append(f"<p>{html.escape(following.text)}</p>")
                pasted.append(following.text)
                headings += 1
                heading_last = True
                break
            html_part, inner = _paragraph_parts(following, every_line)
            parts.append(html_part)
            blanks += inner
            pasted += following.text_lines()
        press(page, settings, "Enter")
        paste_html(page, settings, "".join(parts), "\n".join(pasted))
        lines += pasted
        if heading_last:
            _make_heading(page, settings)
    tables = sum(isinstance(block, TableBlock) for block in items)
    dividers = sum(isinstance(block, DividerBlock) for block in items)
    _expect(lines, blanks=blanks, se_sectionTitle=headings, se_table=tables, se_horizontalLine=dividers)
    print(f"모양 {key}: 줄 {len(lines)} · 빈 문단 {blanks} · 소제목 {headings} · 표 {tables} · 구분선 {dividers}")


def _shape_trial(key: str) -> Trial:
    def run(page: Page, settings: Settings) -> None:
        _write_shape(page, settings, key)

    run.__doc__ = f"빈 줄 모양 {key} — {SHAPES[key][0]}"
    return run


for _key in SHAPES:
    trial(f"shape-{_key}")(_shape_trial(_key))


# ---------------------------------------------------------------- 이미지 · 스티커 · 「AI 활용 설정」 · 사진 설명

ILLUSTRATION_PNG = OUT_DIR / "e2e-20261118-085359" / "post-B" / "images" / "block-14-illustration.png"
IMAGE_COMPONENTS = "article.se-components-wrap > .se-component.se-image"
AI_MARK = ".se-set-ai-mark-button"
AI_MARK_TEXT = ".se-set-ai-mark-button-text"
AI_MARK_TOGGLE = "button.se-set-ai-mark-button-toggle"
AI_MARK_LABEL = "AI 활용 설정"
CAPTION_PLACEHOLDER = "사진 설명을 입력하세요."
# 일러스트로 다룰 이미지 — 0 은 제목 카드
ILLUSTRATION_INDEX = 1
STICKER_WAIT_SECONDS = 2
# 누르기 전후 상태 — 켜진 표시가 무엇인지 모르므로 클래스 · 속성 · 보이는지 · 계산된 스타일을 다 남긴다
AI_MARK_STATE_JS = """el => [...el.querySelectorAll('.se-set-ai-mark-button')].map(m => ({
  wrapper: m.parentElement ? m.parentElement.className : null,
  mark: m.className,
  text: (m.querySelector('.se-set-ai-mark-button-text') || {}).innerText || null,
  buttons: [...m.querySelectorAll('button')].map(b => ({
    attributes: Object.fromEntries([...b.attributes].map(a => [a.name, a.value])),
    text: b.innerText,
    visible: !!(b.offsetWidth || b.offsetHeight),
    background: getComputedStyle(b).backgroundColor,
    backgroundImage: getComputedStyle(b).backgroundImage.slice(0, 200),
  })),
  outer: m.outerHTML.slice(0, 1500),
}))"""


@trial("pictures")
def _pictures(page: Page, settings: Settings) -> None:
    """문단 뒤 일러스트 → 문단 → 스티커 → 문단 + 구분선 앞뒤 빈 줄 + 문단 (E5 · 구분선 뒤 문단의 빈 줄).

    이미지 · 스티커는 앞뒤 Enter 없이 — 컴포넌트는 앞 문단 뒤에 들어가고 커서는 그 아래 빈 문단 (editor_notes 7절).
    """
    press(page, settings, "Enter")
    paste_html(page, settings, f"{BLANK}<p>{PICTURES_LABEL}</p>", PICTURES_LABEL)
    paste_image(page, settings, ILLUSTRATION_PNG)
    paste_html(page, settings, f"<p>{AFTER_ILLUSTRATION}</p>", AFTER_ILLUSTRATION)
    _sticker_and_divider(page, settings)
    _expect([PICTURES_LABEL, AFTER_ILLUSTRATION], blanks=1, se_image=1)


PICTURES_LABEL = "[이미지 · 스티커 · 구분선 시험]"
AFTER_ILLUSTRATION = "일러스트 뒤 문단"
AFTER_STICKER = ("스티커 뒤 문단", "구분선 뒤 문단")


def _sticker_and_divider(page: Page, settings: Settings) -> None:
    """커서가 문단 끝에 있을 때 — 스티커(Enter 없이) → 문단 + 빈 줄 + 구분선 + 빈 줄 + 문단."""
    rules = settings.publisher
    # 스티커 패널이 열렸는지는 팩 탭으로 본다 — 「팝업 닫기」는 이미지를 올리면 열리는 라이브러리 패널에도 있음
    # ([실측] 2026-11-19: 그 이름표 1개가 라이브러리의 것이라 패널을 열지 않은 채 팩 탭을 찾다 멈춤)
    if page.get_by_role("button", name=STICKER_PACK, exact=True).count() == 0:
        pause(settings)
        safe_click(page, "스티커 추가", rules)
        time.sleep(PANEL_WAIT_SECONDS)
    pause(settings)
    safe_click(page, STICKER_PACK, rules)
    time.sleep(PANEL_WAIT_SECONDS)
    pause(settings)
    safe_click(page, STICKER_PRESENT, rules)
    time.sleep(STICKER_WAIT_SECONDS)
    active = page.evaluate("() => document.activeElement ? document.activeElement.tagName : null")
    print(f"스티커를 넣은 뒤 포커스: {active}")
    paste_html(
        page,
        settings,
        f"<p>{AFTER_STICKER[0]}</p>{BLANK}<hr>{BLANK}<p>{AFTER_STICKER[1]}</p>",
        "\n".join(AFTER_STICKER),
    )
    _expect(list(AFTER_STICKER), blanks=2, se_sticker=1, se_horizontalLine=1)
    _print_last_text(page)


@trial("pictures-rest")
def _pictures_rest(page: Page, settings: Settings) -> None:
    """pictures 가 스티커 팩 탭에서 멈춘 뒤 이어서 — 표지 문단 · 일러스트 · 일러스트 뒤 문단은 들어가 있다."""
    _expect([PICTURES_LABEL, AFTER_ILLUSTRATION], blanks=1, se_image=1)
    _sticker_and_divider(page, settings)


def _image(page: Page, index: int) -> Locator:
    images = page.locator(IMAGE_COMPONENTS)
    if images.count() <= index:
        raise SystemExit(f"이미지 컴포넌트가 {images.count()}개 — {index}번이 없습니다")
    return images.nth(index)


@trial("ai-inspect")
def _ai_inspect(page: Page, settings: Settings) -> None:
    """읽기만 — 이미지마다 「AI 활용 설정」 묶음의 구조 · 상태 · 보이는지 (E3)."""
    images = page.locator(IMAGE_COMPONENTS)
    states = [images.nth(index).evaluate(AI_MARK_STATE_JS) for index in range(images.count())]
    path = Recorder("p12-ai-inspect").save_json("states.json", states)
    for index, state in enumerate(states):
        for mark in state:
            print(f"이미지 {index}: 글자 {mark['text']!r} · 묶음 {mark['mark']!r} · 버튼 {mark['buttons']}")
    print(f"상태: {path}")


def _toggle_ai_mark(page: Page, settings: Settings, index: int) -> None:
    """좁은 가드 시제품 — 이미지 컴포넌트 하나 안, 글자가 「AI 활용 설정」인 묶음의 토글 하나만 누른다."""
    image = _image(page, index)
    marks = image.locator(AI_MARK)
    if marks.count() != 1:
        raise SystemExit(f"이미지 {index} 의 「AI 활용 설정」 묶음이 {marks.count()}개 — 누르지 않습니다")
    texts = marks.locator(AI_MARK_TEXT)
    # 글자는 평소 화면에 숨어 있어 innerText 가 빈 문자열 — DOM 글자로 읽는다 ([실측] 2026-11-19)
    content = texts.text_content() if texts.count() == 1 else None
    label = None if content is None else " ".join(content.split())
    if label != AI_MARK_LABEL:
        raise SystemExit(f"묶음의 글자가 「{AI_MARK_LABEL}」이 아닙니다({label!r}) — 누르지 않습니다")
    reason = blocked_reason([label], settings.publisher)
    if reason is not None:
        raise SystemExit(f"누르지 않습니다 — {reason}")
    buttons = marks.locator("button")
    toggles = marks.locator(AI_MARK_TOGGLE)
    if buttons.count() != 1 or toggles.count() != 1:
        raise SystemExit(f"묶음 안 버튼 {buttons.count()}개 · 토글 {toggles.count()}개 — 정확히 1개일 때만 누릅니다")
    if not toggles.is_visible():
        # 마우스를 올려야 보이는 구조일 수 있음 — 올리기는 누르기가 아니다
        image.hover()
        time.sleep(0.5)
        if not toggles.is_visible():
            raise SystemExit("토글이 보이지 않습니다 — 누르지 않습니다")
    pause(settings)
    toggles.click()


@trial("ai-toggle")
def _ai_toggle(page: Page, settings: Settings) -> None:
    """일러스트(이미지 1)의 토글만 누르고 전후 상태 · 새로 뜬 것을 남긴다. 새 선택지가 뜨면 멈춘다 (E3)."""
    recorder = Recorder("p12-ai-toggle")
    images = page.locator(IMAGE_COMPONENTS)
    before = [images.nth(index).evaluate(AI_MARK_STATE_JS) for index in range(images.count())]
    aria_before = set(page.locator("body").aria_snapshot().splitlines())
    _toggle_ai_mark(page, settings, ILLUSTRATION_INDEX)
    time.sleep(SETTLE_SECONDS)
    after = [images.nth(index).evaluate(AI_MARK_STATE_JS) for index in range(images.count())]
    appeared = [line for line in page.locator("body").aria_snapshot().splitlines() if line not in aria_before]
    path = recorder.save_json("states.json", {"before": before, "after": after, "aria_appeared": appeared})
    recorder.screenshot(page, "after.png")
    print(f"새로 보인 접근성 항목 {len(appeared)}개: {appeared[:30]}")
    for index, (old, new) in enumerate(zip(before, after, strict=True)):
        changed = old != new
        print(f"이미지 {index}: 바뀜={changed}")
        if changed:
            print(f"  전 {old[0]['mark']!r} {old[0]['buttons']}")
            print(f"  후 {new[0]['mark']!r} {new[0]['buttons']}")
    print(f"상태: {path}")
    if any("button" in line for line in appeared):
        raise SystemExit("누른 뒤 새 버튼이 보입니다 — 아무것도 누르지 않고 멈춥니다. 화면을 확인하세요")
    expected = _load_expected()
    expected["ai_marked"] = [ILLUSTRATION_INDEX]
    _save_expected(expected)


ILLUSTRATION_CAPTION = "시험 일러스트의 사진 설명입니다"


@trial("caption")
def _caption(page: Page, settings: Settings) -> None:
    """일러스트(이미지 1)의 사진 설명 칸 — 그 컴포넌트 안의 자리표시만 눌러 입력 (E4).

    빈 칸(se-caption se-is-empty)은 display:none 이라 이미지를 선택해야 나타남 ([실측] 2026-11-19) —
    그 컴포넌트 안 img 하나만 눌러 선택한다. 새로 보이는 도구 막대 버튼은 누르지 않고 기록만.
    """
    image = _image(page, ILLUSTRATION_INDEX)
    pictures = image.locator("img.se-image-resource")
    if pictures.count() != 1:
        raise SystemExit(f"이미지 {ILLUSTRATION_INDEX} 안 img 가 {pictures.count()}개 — 누르지 않습니다")
    if pictures.evaluate(f"el => el.closest({json.dumps(INTERACTIVE_SELECTOR)}) !== null"):
        raise SystemExit("img 가 버튼 · 링크 안에 있습니다 — 누르지 않습니다")
    aria_before = set(page.locator("body").aria_snapshot().splitlines())
    pause(settings)
    pictures.click()
    time.sleep(SETTLE_SECONDS)
    appeared = [line for line in page.locator("body").aria_snapshot().splitlines() if line not in aria_before]
    Recorder("p12-caption").save_json("appeared.json", appeared)
    print(f"이미지를 누른 뒤 새로 보인 접근성 항목 {len(appeared)}개: {appeared[:40]}")
    safe_click_text(image, CAPTION_PLACEHOLDER, settings.publisher)
    type_text(page, settings, ILLUSTRATION_CAPTION)
    time.sleep(SETTLE_SECONDS)
    caption = image.evaluate("el => { const c = el.querySelector('.se-caption'); return c ? c.outerHTML : null; }")
    print(f"사진 설명 칸: {caption}")
    expected = _load_expected()
    expected["captions"] = {str(ILLUSTRATION_INDEX): ILLUSTRATION_CAPTION}
    _save_expected(expected)


# ---------------------------------------------------------------- 화면 폭 (E1)
# 에디터에 미리보기 버튼은 없고 오른쪽 아래 「PC 화면」 토글이 있다


# PC → 모바일 → 테블릿 → PC 로 도는 토글, 이름표는 지금 모드 (「테블릿」은 네이버 표기 그대로, [실측] 2026-11-19)
VIEW_LABELS = ("PC 화면", "모바일 화면", "테블릿 화면")


def _view_labels(page: Page) -> list[str]:
    return [label for label in VIEW_LABELS if page.get_by_role("button", name=label, exact=True).count() == 1]


@trial("view-switch")
def _view_switch(page: Page, settings: Settings) -> None:
    """지금 보이는 화면 폭 버튼을 한 번 누르고, 무엇이 새로 보이는지 남긴다 (메뉴가 열리면 고르지 않고 멈춘다)."""
    labels = _view_labels(page)
    if len(labels) != 1:
        raise SystemExit(f"화면 폭 버튼 이름표가 {labels} — 정확히 1개일 때만 누릅니다")
    # 오른쪽 사이드바(스티커 · 라이브러리)가 이 버튼을 가림 ([실측] 2026-11-19) — 글 입력이 끝난 뒤라 닫아도 됨
    if page.get_by_role("button", name="팝업 닫기", exact=True).count() == 1:
        pause(settings)
        safe_click(page, "팝업 닫기", settings.publisher)
        time.sleep(PANEL_WAIT_SECONDS)
    aria_before = set(page.locator("body").aria_snapshot().splitlines())
    pause(settings)
    safe_click(page, labels[0], settings.publisher)
    time.sleep(SETTLE_SECONDS)
    appeared = [line for line in page.locator("body").aria_snapshot().splitlines() if line not in aria_before]
    print(f"누른 이름표: {labels[0]} → 지금 이름표: {_view_labels(page)}")
    print(f"새로 보인 접근성 항목 {len(appeared)}개: {appeared[:30]}")


# 이미지마다 — 사진 설명(빈 칸은 자리표시 글자가 DOM 에 있어 se-is-empty 로 가름) · AI 활용 설정 · 대표
# AI 켜짐은 토글 버튼의 se-is-selected — 묶음 div 의 것은 선택된 컴포넌트에도 붙음 ([실측] 2026-11-19 불러온 뒤)
IMAGE_STATE_JS = """el => {
  const caption = el.querySelector('.se-caption:not(.se-is-empty) .se-text-paragraph');
  return {
    caption: caption ? caption.textContent.trim() : '',
    ai: el.querySelector('.se-set-ai-mark-button-toggle.se-is-selected') !== null,
    representative: el.querySelector('.se-set-rep-image-button.se-is-selected') !== null,
  };
}"""


def _images_state(page: Page) -> dict[str, Any]:
    images = page.locator(IMAGE_COMPONENTS)
    states = [images.nth(index).evaluate(IMAGE_STATE_JS) for index in range(images.count())]
    return {
        "captions": {str(index): state["caption"] for index, state in enumerate(states) if state["caption"]},
        "ai_marked": [index for index, state in enumerate(states) if state["ai"]],
        "representative": [index for index, state in enumerate(states) if state["representative"]],
    }


def compare(page: Page) -> dict[str, Any]:
    """기대값 파일과 에디터 — 제목 · 본문 줄(빈 줄 빼고, 순서까지) · 컴포넌트 수 · 빈 문단 수 · 이미지 상태."""
    expected = _load_expected()
    images = _images_state(page)
    expected_images = {
        "captions": expected["captions"],
        "ai_marked": expected["ai_marked"],
        # 첫 이미지(제목 카드)가 「대표」
        "representative": [0],
    }
    components: list[dict[str, Any]] = page.evaluate(READ_JS)
    title = next((c["text"].strip() for c in components if c["kind"] == "se-documentTitle"), None)
    lines = [
        " ".join(line.split())
        for c in components
        if c["kind"] in TEXT_COMPONENTS and c["kind"] != "se-documentTitle"
        for line in c["text"].splitlines()
        if line.strip()
    ]
    blanks = sum(
        1
        for c in paragraphs(page)
        if c["kind"] == "se-text"
        for paragraph in c["paragraphs"]
        if not paragraph["text"].strip()
    )
    counts = {kind: sum(1 for c in components if c["kind"] == kind) for kind in expected["components"]}
    first_diff = next(
        (
            {"index": i, "expected": e, "actual": a}
            for i, (e, a) in enumerate(zip(expected["lines"], lines, strict=False))
            if e != a
        ),
        None,
    )
    return {
        "title": {"expected": expected["title"], "actual": title, "same": title == expected["title"]},
        "lines": {
            "same": lines == expected["lines"],
            "expected_count": len(expected["lines"]),
            "actual_count": len(lines),
            "first_diff": first_diff,
        },
        "components": {"expected": expected["components"], "actual": counts, "same": counts == expected["components"]},
        "blanks": {"expected": expected["blanks"], "actual": blanks, "same": blanks == expected["blanks"]},
        "images": {"expected": expected_images, "actual": images, "same": images == expected_images},
        "order": [c["kind"] for c in components],
    }


COMPARE_KEYS = ("title", "lines", "components", "blanks", "images")


def _all_same(result: dict[str, Any]) -> bool:
    return all(result[key]["same"] for key in COMPARE_KEYS)


@trial("compare")
def _compare(page: Page, settings: Settings) -> None:
    """읽기만 — 기대값과 대조해 결과를 남긴다."""
    result = compare(page)
    path = Recorder("p12-compare").save_json("compare.json", result)
    print(json.dumps({key: result[key] for key in COMPARE_KEYS}, ensure_ascii=False))
    print(f"대조 {'일치' if _all_same(result) else '불일치'} — {path}")


@trial("state")
def _state(page: Page, settings: Settings) -> None:
    """읽기만 — 컴포넌트 · 문단(빈 것 포함) · 포커스 · 임시저장 글 수."""
    active = page.evaluate("() => document.activeElement ? document.activeElement.tagName : null")
    print(json.dumps({"active": active, "draft_count": _draft_count(page)}, ensure_ascii=False))
    for index, component in enumerate(paragraphs(page)):
        texts = [paragraph["text"] for paragraph in component["paragraphs"]]
        print(f"{index:>3} {component['kind']:<20} {texts}")


@trial("shots")
def _shots(page: Page, settings: Settings) -> None:
    """에디터 상자를 위에서부터 나눠 찍고 맨 아래로 되돌린다. 커서 · 내용은 건드리지 않는다."""
    recorder = Recorder("p12-shots")
    step = 0
    while True:
        position = page.evaluate(SCROLLER_JS, step)
        if position is None:
            raise SystemExit("에디터 스크롤 상자를 찾지 못했습니다")
        time.sleep(0.5)
        print(recorder.screenshot(page, f"{step}.png"))
        if position["top"] + position["view"] >= position["height"] or step > 30:
            break
        step += 1
    page.evaluate(SCROLLER_JS, -1)


# ---------------------------------------------------------------- 임시저장 (E6) — 사람 승인 뒤에만

SAVE_TIMEOUT_SECONDS = 15
LIST_WAIT_SECONDS = 2
LOAD_WAIT_SECONDS = 4


def _entries(page: Page, title: str) -> list[str]:
    # 목록 항목 이름표는 「<제목> <YYYY.MM.DD HH:MM>」 — 접근성 트리에서 읽는다 (P7 · P11 과 같은 방법)
    pattern = re.compile(r'button "(' + re.escape(title) + r' \d{4}\.\d{2}\.\d{2} \d{2}:\d{2})"')
    return pattern.findall(page.locator("body").aria_snapshot())


@trial("save")
def _save(page: Page, settings: Settings) -> None:
    """(사람 승인 뒤) 누르기 직전에 다시 대조해 같을 때만 「저장」 → 글 수 +1 · 목록 항목을 확인하고 목록을 닫는다."""
    rules = settings.publisher
    recorder = Recorder("p12-save")
    result = compare(page)
    recorder.save_json("compare.json", result)
    if not _all_same(result):
        raise SystemExit("저장 직전 대조가 다릅니다 — 누르지 않고 멈춥니다")
    title = _load_expected()["title"]
    before = _draft_count(page)
    pause(settings)
    safe_click(page, "저장", rules)
    deadline = time.monotonic() + SAVE_TIMEOUT_SECONDS
    after = before
    while time.monotonic() < deadline and after == before:
        time.sleep(0.5)
        after = _draft_count(page)
    recorder.screenshot(page, "after-save.png")
    print(f"임시저장 글 수 {before} → {after}")
    pause(settings)
    safe_click(page, f"임시저장된 글 보기, {after}개", rules)
    time.sleep(LIST_WAIT_SECONDS)
    recorder.save_text("list-aria.yaml", page.locator("body").aria_snapshot())
    recorder.screenshot(page, "list.png")
    print(f"목록에서 「{title}」 항목: {_entries(page, title)}")
    pause(settings)
    safe_click(page, "팝업닫기", rules)


def verify(settings: Settings) -> None:
    """저장한 탭을 닫고 새 탭에서 목록의 그 글을 불러와 다시 대조 — 토글 · 사진 설명이 남았는지 (E6)."""
    recorder = Recorder("p12-verify")
    title = _load_expected()["title"]
    dialogs: list[str] = []
    with sync_playwright() as playwright:
        context = chrome.connect(playwright, settings.browser).contexts[0]
        # 임시저장한 직후라 이어쓰기 보관 내용이 없음 (P7)
        _editor_tab(context).close(run_before_unload=False)
        page, popup = _open_editor(context, settings, recorder, "reopen")
        if popup:
            raise SystemExit("이어쓰기 팝업이 떴습니다 — 누르지 않고 멈춥니다 (D65)")

        # 확인창은 문구만 남기고 닫는다 — 무엇을 묻는지 모른 채 수락하지 않음
        def record_and_dismiss(dialog: Dialog) -> None:
            dialogs.append(f"{dialog.type}: {dialog.message}")
            dialog.dismiss()

        page.on("dialog", record_and_dismiss)
        count = _draft_count(page)
        pause(settings)
        safe_click(page, f"임시저장된 글 보기, {count}개", settings.publisher)
        time.sleep(LIST_WAIT_SECONDS)
        entries = _entries(page, title)
        if len(entries) != 1:
            raise SystemExit(f"목록에서 「{title}」 항목이 {len(entries)}개 — 멈춥니다")
        pause(settings)
        safe_click(page, entries[0], settings.publisher)
        time.sleep(LOAD_WAIT_SECONDS)
        result = compare(page) | {"dialogs": dialogs, "draft_count": count}
        path = recorder.save_json("compare.json", result)
        recorder.screenshot(page, "loaded.png")
    print(json.dumps({key: result[key] for key in (*COMPARE_KEYS, "dialogs")}, ensure_ascii=False))
    print(f"불러온 글 대조 {'일치' if _all_same(result) else '불일치'} — {path}")


def resume_check(settings: Settings) -> None:
    """불러온 탭을 저장 없이 닫은 뒤 새 탭 — 이어쓰기 팝업이 뜨는지 보고 HTML 을 남긴다. 누르지 않음.

    남긴 HTML 은 08 세션 판별 테스트 조각의 원본.
    """
    recorder = Recorder("p12-resume")
    with sync_playwright() as playwright:
        context = chrome.connect(playwright, settings.browser).contexts[0]
        _editor_tab(context).close(run_before_unload=False)
        page, popup = _open_editor(context, settings, recorder, "check")
        recorder.save_text("page.html", page.content())
        recorder.save_text("aria.yaml", page.locator("body").aria_snapshot())
        print(f"이어쓰기 팝업: {popup} — 스크린샷: {recorder.screenshot(page, 'screen.png')}")
        # 아무것도 입력하지 않은 탭 — 닫아도 보관 내용이 생기지 않음
        page.close(run_before_unload=False)


# ---------------------------------------------------------------- 시험 패키지 실패 진단 (2026-11-19, 사용자 승인 2-X)

# 컴포넌트 순서 · 이미지마다 토글이 보이는지(크기 · 스타일 · 조상) · 화면 위치 · 사이드바
DIAGNOSE_JS = """() => {
  const comps = [...document.querySelectorAll('article.se-components-wrap > .se-component')];
  const kindOf = c => [...c.classList]
    .find(n => n.startsWith('se-') && n !== 'se-component' && !n.startsWith('se-l-')) || '';
  const images = comps.filter(c => kindOf(c) === 'se-image').map(c => {
    const toggle = c.querySelector('button.se-set-ai-mark-button-toggle');
    const chain = [];
    for (let n = toggle; n && n !== c.parentElement; n = n.parentElement) {
      const s = getComputedStyle(n);
      chain.push({cls: String(n.className).slice(0, 90), display: s.display, visibility: s.visibility,
                  opacity: s.opacity, w: n.offsetWidth, h: n.offsetHeight});
    }
    const r = c.getBoundingClientRect();
    return {classes: c.className, top: Math.round(r.top), bottom: Math.round(r.bottom),
            toggle: toggle ? toggle.className : null, chain};
  });
  return {
    order: comps.map((c, i) => ({i, kind: kindOf(c), text: c.innerText.replace(/\\s+/g, ' ').slice(0, 30)})),
    images,
    sidebars: [...document.querySelectorAll('[class*="se-sidebar-container"]')]
      .map(e => ({cls: String(e.className).slice(0, 80), display: getComputedStyle(e).display, w: e.offsetWidth})),
    viewport: window.innerHeight,
  };
}"""


def resume_inspect(settings: Settings) -> None:
    """이어쓰기 팝업에서 「확인」(이어서 작성)으로 실패한 글을 되살려 읽기만 한다 — 저장하지 않는다."""
    recorder = Recorder("p12-diagnose")
    with sync_playwright() as playwright:
        context = chrome.connect(playwright, settings.browser).contexts[0]
        open_tabs = [page.url for page in context.pages if "/postwrite" in page.url]
        if open_tabs:
            raise SystemExit(f"이미 열린 글쓰기 탭이 있어 멈춥니다: {open_tabs}")
        page, popup = _open_editor(context, settings, recorder, "open")
        print(f"이어쓰기 팝업: {popup}")
        if not popup:
            raise SystemExit("되살릴 보관 내용이 없습니다 — 멈춥니다")
        recorder.save_text("popup-aria.yaml", page.locator("body").aria_snapshot())
        pause(settings)
        safe_click(page, "확인", settings.publisher)
        time.sleep(LOAD_WAIT_SECONDS)
        _diagnose(page, recorder, "restored")


@trial("diagnose")
def _diagnose_trial(page: Page, settings: Settings) -> None:
    """읽기만 — 지금 화면에서 진단하고, 이미지마다 스크롤해(누르지 않음) 토글이 보이는지 다시 본다."""
    recorder = Recorder("p12-diagnose")
    _diagnose(page, recorder, "now")
    images = page.locator(IMAGE_COMPONENTS)
    for index in range(images.count()):
        images.nth(index).evaluate("el => el.scrollIntoView({block: 'center'})")
        time.sleep(1)
        visible = images.nth(index).locator(AI_MARK_TOGGLE).is_visible()
        print(f"이미지 {index} 로 스크롤 — 토글 보임: {visible}")
        recorder.screenshot(page, f"image-{index}.png")


def _diagnose(page: Page, recorder: Recorder, name: str) -> None:
    result = page.evaluate(DIAGNOSE_JS)
    recorder.save_json(f"{name}.json", result)
    recorder.save_text(
        f"{name}-article.html", page.locator("article.se-components-wrap").evaluate("el => el.outerHTML")
    )
    recorder.screenshot(page, f"{name}.png")
    for row in result["order"]:
        print(f"  {row['i']:>3} {row['kind']:<18} {row['text']}")
    for index, image in enumerate(result["images"]):
        toggle = image["chain"][0] if image["chain"] else None
        hidden = [link for link in image["chain"] if link["display"] == "none" or link["w"] == 0]
        print(
            f"  이미지 {index}: 화면 위치 {image['top']} ~ {image['bottom']} · 토글 {toggle} · 숨긴 조상 {hidden[:3]}"
        )
    print(f"  사이드바: {result['sidebars']} · 화면 높이 {result['viewport']}")


def open_editor(settings: Settings, *, cancel_resume: bool) -> None:
    """새 글쓰기 탭. 글쓰기 탭이 이미 있거나(저장 안 된 탭을 닫으면 이어쓰기 보관이 남음) 이어쓰기 팝업이면 멈춤.

    cancel_resume: 이어쓰기 팝업에서 「취소」 한 번 — 사용자 승인(2026-11-19, 05 E2E 가 남긴 보관 내용) 때만.
    누른 뒤 새 탭으로 다시 들어가 팝업이 또 뜨는지 본다 (P7 과 같은 확인).
    """
    recorder = Recorder("p12-open")
    with sync_playwright() as playwright:
        context = chrome.connect(playwright, settings.browser).contexts[0]
        open_tabs = [page.url for page in context.pages if "/postwrite" in page.url]
        if open_tabs:
            raise SystemExit(f"이미 열린 글쓰기 탭이 있어 멈춥니다: {open_tabs}")
        page, popup = _open_editor(context, settings, recorder, "open")
        recorder.save_text("aria.yaml", page.locator("body").aria_snapshot())
        recorder.save_text("page.html", page.content())
        shot = recorder.screenshot(page, "screen.png")
        print(f"최종 주소 호스트: {page.url.split('/')[2]} · 이어쓰기 팝업: {popup} · 스크린샷: {shot}")
        if popup and not cancel_resume:
            raise SystemExit("이어쓰기 팝업이 떴습니다 — 누르지 않고 멈춥니다 (D65)")
        if popup:
            _cancel_resume(page, settings, recorder, "open")
            # 아무것도 입력하지 않은 탭 — 닫아도 보관 내용이 생기지 않음
            page.close(run_before_unload=False)
            page, again = _open_editor(context, settings, recorder, "reopen")
            print(f"「취소」 뒤 새 탭의 이어쓰기 팝업: {again}")
            if again:
                raise SystemExit("「취소」 뒤에도 이어쓰기 팝업이 뜹니다 — 멈춥니다")
        print(f"임시저장 글 수: {_draft_count(page)}")


def main(name: str) -> None:
    settings = load_settings()
    if name in ("open", "open-cancel-resume"):
        open_editor(settings, cancel_resume=name == "open-cancel-resume")
        return
    if name == "verify":
        verify(settings)
        return
    if name == "resume-check":
        resume_check(settings)
        return
    if name == "resume-inspect":
        resume_inspect(settings)
        return
    if name not in TRIALS:
        sys.exit(f"시도 이름을 주세요: open, open-cancel-resume, verify, resume-check, {', '.join(TRIALS)}")
    with sync_playwright() as playwright:
        page = _editor_tab(chrome.connect(playwright, settings.browser).contexts[0])
        TRIALS[name](page, settings)
        time.sleep(SETTLE_SECONDS)
        recorder = Recorder(f"p12-{name}")
        recorder.save_text("article.html", page.locator("article.se-components-wrap").evaluate("el => el.outerHTML"))
        print(f"스크린샷: {recorder.screenshot(page, 'screen.png')}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
