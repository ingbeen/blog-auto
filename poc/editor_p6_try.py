"""P6 — 요소별 입력 시도. 떠 있는 세션 크롬(editor_session.py start)의 에디터 탭에 붙어 시도 하나를 하고 연결을 끊는다.

- 모든 클릭은 `safe_click` · `safe_click_text` 로만 한다
- 키보드 입력 전에 포커스가 버튼 · 링크가 아닌지 본다 — 버튼에 포커스가 남은 채 Enter/Space 를 누르면 그 버튼이 눌린다
- 시도마다 에디터 컴포넌트 목록 · 스크린샷 · 본문 HTML 을 poc/out/p6-<시각>-<시도>-* 로 남긴다

실행: uv run python poc/editor_p6_try.py <시도>   (시도 목록은 인자 없이 실행)
"""

import base64
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from editor_common import OUT_DIR, Recorder, attach_editor, pause, run_stamp
from matplotlib.figure import Figure
from playwright.sync_api import Page, sync_playwright

from blog_auto.config import Settings, load_settings
from blog_auto.publisher.guard import INTERACTIVE_SELECTOR, safe_click, safe_click_text

SETTLE_SECONDS = 1.5
TYPE_DELAY_MS = 40
TITLE_PREFIX = "[테스트] PoC 03 요소 입력"

STATE_JS = """() => {
  const title = document.querySelector('.se-documentTitle .se-text-paragraph');
  const components = [...document.querySelectorAll('article.se-components-wrap > .se-component')].map(c => ({
    classes: c.className,
    text: c.innerText.slice(0, 300),
  }));
  const active = document.activeElement;
  const all = document.querySelectorAll('article.se-components-wrap > .se-component');
  const last = all.length ? all[all.length - 1].outerHTML : '';
  return {
    title: title ? title.innerText : null,
    components,
    lastComponentTail: last.slice(-3000),
    active: active ? {tag: active.tagName, id: active.id, ce: active.getAttribute('contenteditable'),
                      ariaHidden: active.getAttribute('aria-hidden')} : null,
  };
}"""

Trial = Callable[[Page, Settings], None]


def editor_state(page: Page) -> dict[str, Any]:
    return page.evaluate(STATE_JS)


def ensure_typing_target(page: Page) -> None:
    on_control = page.evaluate(f"() => document.activeElement?.closest({json.dumps(INTERACTIVE_SELECTOR)}) != null")
    if on_control:
        raise SystemExit("포커스가 버튼 · 링크에 있습니다 — 키보드 입력을 멈춥니다")


def type_text(page: Page, settings: Settings, text: str) -> None:
    ensure_typing_target(page)
    pause(settings)
    page.keyboard.type(text, delay=TYPE_DELAY_MS)


def press(page: Page, settings: Settings, key: str) -> None:
    ensure_typing_target(page)
    pause(settings)
    page.keyboard.press(key)


# 에디터는 숨은 입력용 iframe 으로 입력을 받음 (P6 실측) → 그 문서에 붙여넣기 이벤트를 보냄. 시스템 클립보드는 안 건드림
PASTE_JS = """([html, text]) => {
  const frame = document.activeElement;
  if (!frame || frame.tagName !== 'IFRAME' || !frame.id.startsWith('input_buffer')) {
    return {error: 'active element is not the input buffer', active: frame ? frame.tagName + '#' + frame.id : null};
  }
  const doc = frame.contentDocument;
  const target = doc.activeElement || doc.body;
  const data = new DataTransfer();
  data.setData('text/html', html);
  data.setData('text/plain', text);
  const event = new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true});
  const notCancelled = target.dispatchEvent(event);
  return {target: target.tagName, defaultPrevented: !notCancelled};
}"""


def paste_html(page: Page, settings: Settings, html: str, text: str) -> dict[str, Any]:
    ensure_typing_target(page)
    pause(settings)
    result: dict[str, Any] = page.evaluate(PASTE_JS, [html, text])
    print(f"붙여넣기 이벤트: {result}")
    if "error" in result:
        raise SystemExit(f"붙여넣기 대상을 찾지 못했습니다 — {result}")
    return result


PASTE_FILE_JS = """([b64, name]) => {
  const frame = document.activeElement;
  if (!frame || frame.tagName !== 'IFRAME' || !frame.id.startsWith('input_buffer')) {
    return {error: 'active element is not the input buffer', active: frame ? frame.tagName + '#' + frame.id : null};
  }
  const doc = frame.contentDocument;
  const target = doc.activeElement || doc.body;
  const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const data = new DataTransfer();
  data.items.add(new File([bytes], name, {type: 'image/png'}));
  const event = new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true});
  const notCancelled = target.dispatchEvent(event);
  return {target: target.tagName, defaultPrevented: !notCancelled, files: data.files.length};
}"""

UPLOAD_WAIT_SECONDS = 8


def test_image() -> Path:
    path = OUT_DIR / "p6-test-image.png"
    if not path.exists():
        figure = Figure(figsize=(9.6, 5.4), dpi=100)
        axes = figure.add_subplot()
        axes.bar(["A", "B", "C"], [3, 5, 2], color="#4A90C2")
        axes.set_title("PoC 03 test image")
        figure.savefig(path)
    return path


TRIALS: dict[str, Trial] = {}


def trial(name: str) -> Callable[[Trial], Trial]:
    def register(function: Trial) -> Trial:
        TRIALS[name] = function
        return function

    return register


@trial("inspect")
def _inspect(page: Page, settings: Settings) -> None:
    """읽기만 — 지금 상태를 남긴다."""


@trial("title-c")
def _title_keyboard(page: Page, settings: Settings) -> None:
    """제목 — 자리표시 「제목」을 눌러 커서를 두고 키보드로 친다."""
    safe_click_text(page, "제목", settings.publisher)
    type_text(page, settings, f"{TITLE_PREFIX} {run_stamp()}")


BODY_PLACEHOLDER = "글감과 함께 나의 일상을 기록해보세요!"


@trial("paragraph-c")
def _paragraph_keyboard(page: Page, settings: Settings) -> None:
    """문단 · 줄바꿈 — 본문 자리표시를 눌러 커서를 두고, Enter(새 문단) · Shift+Enter(문단 안 줄바꿈)."""
    safe_click_text(page, BODY_PLACEHOLDER, settings.publisher)
    type_text(page, settings, "C 첫 문단입니다.")
    press(page, settings, "Enter")
    type_text(page, settings, "C 둘째 문단입니다.")
    press(page, settings, "Shift+Enter")
    type_text(page, settings, "C 같은 문단 안의 줄바꿈입니다.")


@trial("paragraph-a")
def _paragraph_paste(page: Page, settings: Settings) -> None:
    """문단 — 커서가 본문 끝에 있는 상태에서 Enter 후 HTML 문단 2개를 붙여넣기 이벤트로."""
    press(page, settings, "Enter")
    paste_html(page, settings, "<p>A 붙여넣은 첫 문단입니다.</p><p>A 붙여넣은 둘째 문단입니다.</p>", "A 문단")


# 요소별 붙여넣기 HTML — 하나씩 시도한다 (프롬프트 「한 요소씩」)
PASTE_SAMPLES = {
    "bold-color": '<p>A <b>굵게</b> 와 <span style="color:#ff0000">빨간 글자</span> 가 섞인 문단</p>',
    "center": '<p style="text-align:center">A 가운데 정렬 문단</p>',
    "left": '<p style="text-align:left">A 왼쪽 정렬로 되돌린 문단</p><p>A 정렬 지정 없는 다음 문단</p>',
    "heading": "<h2>A 소제목 h2</h2><p>A 소제목 아래 문단</p>",
    "list": "<ul><li>A 글머리 하나</li><li>A 글머리 둘</li></ul><ol><li>A 번호 하나</li><li>A 번호 둘</li></ol>",
    "link": '<p>A <a href="https://www.korea.kr">정책브리핑 링크</a> 가 든 문단</p>',
    "quote": "<blockquote>A 인용구 문장</blockquote><p>A 인용구 뒤 문단</p>",
    "divider": "<p>A 구분선 앞</p><hr><p>A 구분선 뒤</p>",
    # B 로 만든 소제목 컴포넌트의 마크업(id 제외) — 에디터가 자기 형식을 알아보는지
    "heading-se": (
        '<div class="se-component se-sectionTitle se-l-default"><div class="se-component-content">'
        '<div class="se-section se-section-sectionTitle se-l-default"><div class="se-module se-module-text">'
        '<p class="se-text-paragraph se-text-paragraph-align-left" style="line-height: 1.5;">'
        '<span class="se-ff-nanumgothic se-fs30 __se-node">A 소제목 SE 마크업</span></p>'
        "</div></div></div></div><p>A 소제목 SE 아래 문단</p>"
    ),
    "table-border": (
        '<table border="1" style="border-collapse:collapse;border:1px solid #000">'
        '<tr><th style="border:1px solid #000">A 테두리 항목</th><th style="border:1px solid #000">A 값</th></tr>'
        '<tr><td style="border:1px solid #000">기준금리</td><td style="border:1px solid #000">3.00%</td></tr></table>'
    ),
    "table": (
        "<table><thead><tr><th>A 항목</th><th>A 값</th></tr></thead>"
        "<tbody><tr><td>기준금리</td><td>3.00%</td></tr><tr><td>환율</td><td>1,400원</td></tr></tbody></table>"
    ),
}


def _paste_sample(key: str) -> Trial:
    def run(page: Page, settings: Settings) -> None:
        press(page, settings, "Enter")
        paste_html(page, settings, PASTE_SAMPLES[key], key)

    run.__doc__ = f"붙여넣기 — {key}"
    return run


for _key in PASTE_SAMPLES:
    trial(f"paste-{_key}")(_paste_sample(_key))


@trial("enter")
def _enter(page: Page, settings: Settings) -> None:
    """Enter 한 번 — 목록 끝의 빈 항목에서 누르면 목록을 빠져나오는지 본다."""
    press(page, settings, "Enter")


def save_aria(page: Page, name: str) -> None:
    path = Recorder(f"p6-{name}").save_text("aria.yaml", page.locator("body").aria_snapshot())
    print(f"접근성 트리: {path}")


@trial("heading-b-open")
def _heading_toolbar_open(page: Page, settings: Settings) -> None:
    """소제목 B 1단계 — 새 줄에 글을 치고 「문단 서식 변경」을 열어 선택지만 읽는다 (고르지 않음)."""
    press(page, settings, "Enter")
    type_text(page, settings, "B 소제목 툴바")
    pause(settings)
    safe_click(page, "문단 서식 변경", settings.publisher)
    time.sleep(1)
    save_aria(page, "heading-b-open")


@trial("align-b-open")
def _align_toolbar_open(page: Page, settings: Settings) -> None:
    """정렬 B 1단계 — 「정렬 열기」의 선택지만 읽는다 (고르지 않음)."""
    pause(settings)
    safe_click(page, "정렬 열기", settings.publisher)
    time.sleep(1)
    save_aria(page, "align-b-open")


@trial("align-b-left")
def _align_toolbar_left(page: Page, settings: Settings) -> None:
    """정렬 B — 「정렬 열기」 → 「왼쪽 정렬」 (선택지는 다음 실행까지 열려 있지 않아 한 번에)."""
    pause(settings)
    safe_click(page, "정렬 열기", settings.publisher)
    pause(settings)
    safe_click(page, "왼쪽 정렬", settings.publisher)


@trial("quote-b")
def _quote_toolbar(page: Page, settings: Settings) -> None:
    """인용구 B — 새 줄에서 「인용구 추가」 → 커서가 들어간 곳에 친다."""
    press(page, settings, "Enter")
    safe_click(page, "인용구 추가", settings.publisher)
    type_text(page, settings, "B 툴바로 넣은 인용구")


@trial("divider-b")
def _divider_toolbar(page: Page, settings: Settings) -> None:
    """구분선 B — 「구분선 추가」 후 이어서 친다 (커서가 구분선 뒤 문단으로 가는지)."""
    press(page, settings, "Enter")
    safe_click(page, "구분선 추가", settings.publisher)
    type_text(page, settings, "B 구분선 뒤 문단")


@trial("table-b")
def _table_toolbar(page: Page, settings: Settings) -> None:
    """표 B — 「표 추가」 후 셀마다 치고 Tab 으로 다음 셀 (기본 표 크기를 본다)."""
    press(page, settings, "Enter")
    safe_click(page, "표 추가", settings.publisher)
    for index, cell in enumerate(["B 항목", "B 값", "기준금리", "3.00%"]):
        if index:
            press(page, settings, "Tab")
        type_text(page, settings, cell)


def paste_image(page: Page, settings: Settings, image: Path) -> None:
    ensure_typing_target(page)
    pause(settings)
    payload = base64.b64encode(image.read_bytes()).decode("ascii")
    result = page.evaluate(PASTE_FILE_JS, [payload, image.name])
    print(f"붙여넣기 이벤트: {result}")
    if "error" in result:
        raise SystemExit(f"붙여넣기 대상을 찾지 못했습니다 — {result}")
    time.sleep(UPLOAD_WAIT_SECONDS)


@trial("image-a")
def _image_paste(page: Page, settings: Settings) -> None:
    """이미지 A — 새 줄에서 PNG 파일을 담은 붙여넣기 이벤트 → 업로드되는지 기다린다."""
    press(page, settings, "Enter")
    paste_image(page, settings, test_image())


@trial("image-b")
def _image_toolbar(page: Page, settings: Settings) -> None:
    """이미지 B — 「사진 추가」를 누를 때 뜨는 파일 선택을 Playwright 가 가로채 파일을 넣는다."""
    image = test_image()
    press(page, settings, "Enter")
    with page.expect_file_chooser(timeout=10_000) as chooser:
        safe_click(page, "사진 추가", settings.publisher)
    chooser.value.set_files(image)
    time.sleep(UPLOAD_WAIT_SECONDS)


@trial("sticker-b-open")
def _sticker_toolbar_open(page: Page, settings: Settings) -> None:
    """스티커 B 1단계 — 「스티커 추가」로 패널을 열고 접근성 트리 · 패널 HTML 만 남긴다 (고르지 않음)."""
    pause(settings)
    safe_click(page, "스티커 추가", settings.publisher)
    time.sleep(2)
    save_aria(page, "sticker-b-open")
    panel = page.locator("[class*='sticker']").first
    Recorder("p6-sticker-b-open").save_text("panel.html", panel.evaluate("el => el.outerHTML"))


STICKER_PACK = "cafe_001"
STICKER_INDEX = 1


@trial("sticker-b")
def _sticker_toolbar(page: Page, settings: Settings) -> None:
    """스티커 B — 패널이 닫혀 있으면 「스티커 추가」 → 팩 탭 → 「<팩>-<순번>」. 이름표는 접근성 트리에서 읽은 것."""
    if page.get_by_role("button", name="팝업 닫기", exact=True).count() == 0:
        pause(settings)
        safe_click(page, "스티커 추가", settings.publisher)
        time.sleep(1)
    pause(settings)
    safe_click(page, STICKER_PACK, settings.publisher)
    time.sleep(1)
    pause(settings)
    safe_click(page, f"{STICKER_PACK}-{STICKER_INDEX}", settings.publisher)
    time.sleep(2)


@trial("focus-end")
def _focus_end(page: Page, settings: Settings) -> None:
    """패널을 닫아 포커스가 빠졌을 때 — 아는 문단 텍스트를 눌러 커서를 두고 ⌘↓ 로 문서 끝으로."""
    safe_click_text(page, "B 구분선 뒤 문단", settings.publisher)
    press(page, settings, "Meta+ArrowDown")


@trial("help-open")
def _help_open(page: Page, settings: Settings) -> None:
    """C 근거 — 에디터 「도움말」 링크를 열어 패널의 접근성 트리만 남긴다 (단축키 항목을 찾기 위해)."""
    pause(settings)
    safe_click(page, "도움말", settings.publisher, role="link")
    time.sleep(2)
    save_aria(page, "help-open")


@trial("help-shortcuts")
def _help_shortcuts(page: Page, settings: Settings) -> None:
    """C 근거 — 열린 도움말에서 「스마트에디터 단축키」를 열어 화면 글자를 남긴다."""
    pause(settings)
    safe_click_text(page, "스마트에디터 단축키", settings.publisher)
    time.sleep(2)
    save_aria(page, "help-shortcuts")
    Recorder("p6-help-shortcuts").save_text("body.txt", page.locator("body").inner_text())


@trial("help-close")
def _help_close(page: Page, settings: Settings) -> None:
    """도움말 패널의 「닫기」."""
    pause(settings)
    safe_click(page, "닫기", settings.publisher)


@trial("caret-last")
def _caret_last(page: Page, settings: Settings) -> None:
    """포커스가 빠졌을 때 — 마지막 문단 글자(「ㅜ」, 바깥 키 입력이 남긴 것)를 눌러 커서를 두고 End · Enter."""
    safe_click_text(page, "ㅜ", settings.publisher)
    press(page, settings, "End")
    press(page, settings, "Enter")


# 단축키는 에디터 도움말 「스마트에디터 단축키」(macOS) 의 것만 쓴다
@trial("bold-c")
def _bold_keyboard(page: Page, settings: Settings) -> None:
    """굵게 C — ⌘B 로 켜고 끈다."""
    type_text(page, settings, "C ")
    press(page, settings, "Meta+KeyB")
    type_text(page, settings, "단축키 굵게")
    press(page, settings, "Meta+KeyB")
    type_text(page, settings, " 보통")


@trial("align-c")
def _align_keyboard(page: Page, settings: Settings) -> None:
    """정렬 C — 새 문단을 Ctrl+⌥+C 로 가운데, 다음 문단을 Ctrl+⌥+L 로 왼쪽."""
    press(page, settings, "Enter")
    press(page, settings, "Control+Alt+KeyC")
    type_text(page, settings, "C 단축키 가운데")
    press(page, settings, "Enter")
    press(page, settings, "Control+Alt+KeyL")
    type_text(page, settings, "C 단축키 왼쪽")


@trial("quote-c")
def _quote_keyboard(page: Page, settings: Settings) -> None:
    """인용구 C — Ctrl+⌥+Q 후 친다."""
    press(page, settings, "Enter")
    press(page, settings, "Control+Alt+KeyQ")
    type_text(page, settings, "C 단축키 인용구")


@trial("divider-c")
def _divider_keyboard(page: Page, settings: Settings) -> None:
    """구분선 C — 인용구 밖 새 문단에서 Ctrl+⌥+H 후 이어서 친다."""
    press(page, settings, "Control+Alt+KeyH")
    type_text(page, settings, "C 단축키 구분선 뒤")


@trial("close-popup")
def _close_popup(page: Page, settings: Settings) -> None:
    """열린 패널(스티커 등)을 「팝업 닫기」로 닫는다."""
    pause(settings)
    safe_click(page, "팝업 닫기", settings.publisher)


@trial("heading-b-pick")
def _heading_toolbar_pick(page: Page, settings: Settings) -> None:
    """소제목 B 2단계 — 열린 「문단 서식 변경」에서 「소제목」을 고른다."""
    pause(settings)
    safe_click(page, "소제목", settings.publisher)


def main(name: str) -> None:
    if name not in TRIALS:
        sys.exit(f"시도 이름을 주세요: {', '.join(TRIALS)}")
    settings = load_settings()
    recorder = Recorder(f"p6-{name}")
    with sync_playwright() as playwright:
        # bring_to_front 금지 — 크롬 창이 앞으로 와서 사람이 다른 앱에 치던 글자가 에디터로 들어감 (P6 실측)
        page = attach_editor(playwright, settings)
        before = editor_state(page)
        TRIALS[name](page, settings)
        time.sleep(SETTLE_SECONDS)
        after = editor_state(page)
        recorder.save_json("state.json", {"trial": name, "at": run_stamp(), "before": before, "after": after})
        recorder.save_text("article.html", page.locator("article.se-components-wrap").evaluate("el => el.outerHTML"))
        shot = recorder.screenshot(page, "screen.png")
    print(json.dumps(after, ensure_ascii=False, indent=2))
    print(f"스크린샷: {shot}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
