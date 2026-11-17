"""P7 — 테스트 글 1편을 P6 의 제안 방식으로 쓰고, 대조한 뒤, 승인받아 임시저장한다 (docs/POC.md P7).

  build  P6 에디터 탭을 저장 없이 닫고 새 에디터 탭에 테스트 글을 쓴다
         → 에디터의 제목 · 본문을 넣으려던 글과 대조 → 멈춤. 이어쓰기 팝업이 뜨면 누르지 않고 멈춤
  build-cancel-resume  build 와 같되 이어쓰기 팝업에서 「취소」(사용자 승인 2026-11-17, PoC 한정)
                       → 새 탭으로 다시 들어가 팝업이 또 뜨는지 기록
  save   (사람 승인 뒤) 같은 탭에서 다시 대조해 같을 때만 「저장」을 누르고, 저장 글 수 · 목록으로 확인한다

모든 클릭은 safe_click · safe_click_text, 키 입력 전에는 포커스가 버튼 · 링크가 아닌지 본다(editor_p6_try).
결과는 poc/out/p7-<시각>-*. 크롬 창을 앞으로 가져오지 않는다.

실행: uv run python poc/editor_p7_save.py build|save
"""

import json
import re
import sys
import time
from typing import Any

from editor_common import Recorder, editor_url, pause, run_stamp
from editor_p6_try import (
    BODY_PLACEHOLDER,
    STICKER_INDEX,
    STICKER_PACK,
    paste_html,
    paste_image,
    press,
    test_image,
    type_text,
)
from playwright.sync_api import BrowserContext, Dialog, Page, sync_playwright

from blog_auto.browser import chrome
from blog_auto.config import Settings, load_settings
from blog_auto.publisher.guard import safe_click, safe_click_text

TITLE_PREFIX = "[테스트] PoC 03 임시저장"
SAVE_WAIT_SECONDS = 4
DRAFT_COUNT = re.compile(r"^임시저장된 글 보기, (\d+)개$")
RESUME_POPUP = re.compile("작성 중인 글|이어서 작성")
BORDER = "border:1px solid #333"

CELL = f'style="{BORDER}"'
TABLE_HTML = (
    f'<table style="border-collapse:collapse;{BORDER}">'
    f"<tr><th {CELL}>항목</th><th {CELL}>값</th></tr><tr><td {CELL}>기준금리</td><td {CELL}>3.00%</td></tr>"
    "</table><p>표 뒤 문단</p>"
)
INTRO = "이 글은 자동화 PoC 테스트용 임시저장 글입니다. 발행하지 않습니다."
LINK_HTML = '<p>왼쪽으로 되돌린 문단과 <a href="https://www.korea.kr">정책브리핑 링크</a></p>'

# 넣으려던 글 — (앞에 Enter, 방식, 내용, 에디터에 보여야 할 줄들)
# 이미지 · 스티커는 컴포넌트라 앞 문단 뒤에 들어가고, 넣은 뒤 커서는 그 아래 빈 문단에 있다 (P6) → 앞뒤 Enter 없음
BLOCKS: list[tuple[bool, str, str, list[str]]] = [
    (False, "paste", f"<p>{INTRO}</p>", [INTRO]),
    (
        True,
        "paste",
        '<p><b>굵은 글씨</b>와 <span style="color:#1F3A5F">색 글씨</span>가 섞인 문단입니다.</p>',
        ["굵은 글씨와 색 글씨가 섞인 문단입니다."],
    ),
    (True, "heading", "테스트 소제목", ["테스트 소제목"]),
    (
        True,
        "paste",
        "<ul><li>목록 하나</li><li>목록 둘</li></ul><p>목록 뒤 문단</p>",
        ["목록 하나", "목록 둘", "목록 뒤 문단"],
    ),
    (
        True,
        "paste",
        "<blockquote>인용구 문장입니다.</blockquote><p>인용구 뒤 문단</p>",
        ["인용구 문장입니다.", "인용구 뒤 문단"],
    ),
    (True, "paste", "<p>구분선 앞 문단</p><hr><p>구분선 뒤 문단</p>", ["구분선 앞 문단", "구분선 뒤 문단"]),
    (True, "paste", TABLE_HTML, ["항목", "값", "기준금리", "3.00%", "표 뒤 문단"]),
    (True, "paste", '<p style="text-align:center">가운데 정렬 문단</p>', ["가운데 정렬 문단"]),
    # 가운데 정렬은 다음 문단으로 이어지고 붙여넣기로는 안 되돌아감 → 새 문단에서 Ctrl+⌥+L 뒤 붙여넣기 (P6)
    (True, "paste-left", LINK_HTML, ["왼쪽으로 되돌린 문단과 정책브리핑 링크"]),
    (False, "image", "", []),
    (False, "sticker", "", []),
    (False, "paste", "<p>끝.</p>", ["끝."]),
]
EXPECTED_COMPONENTS = {
    "se-sectionTitle": 1,
    "se-quotation": 1,
    "se-horizontalLine": 1,
    "se-table": 1,
    "se-image": 1,
    "se-sticker": 1,
}
TEXT_COMPONENTS = ("se-documentTitle", "se-text", "se-sectionTitle", "se-quotation", "se-table")

READ_JS = """() => [...document.querySelectorAll('article.se-components-wrap > .se-component')].map(c => ({
  kind: [...c.classList].find(n => n.startsWith('se-') && n !== 'se-component' && !n.startsWith('se-l-')),
  text: c.innerText,
  align: [...c.querySelectorAll('p.se-text-paragraph')]
    .map(p => [...p.classList].find(n => n.includes('-align-')) || ''),
}))"""


def _write_block(page: Page, settings: Settings, kind: str, content: str) -> None:
    if kind == "paste":
        paste_html(page, settings, content, content)
    elif kind == "heading":
        type_text(page, settings, content)
        pause(settings)
        safe_click(page, "문단 서식 변경", settings.publisher)
        pause(settings)
        safe_click(page, "소제목", settings.publisher)
    elif kind == "paste-left":
        press(page, settings, "Control+Alt+KeyL")
        paste_html(page, settings, content, content)
    elif kind == "image":
        paste_image(page, settings, test_image())
    elif kind == "sticker":
        pause(settings)
        safe_click(page, "스티커 추가", settings.publisher)
        time.sleep(1)
        pause(settings)
        safe_click(page, STICKER_PACK, settings.publisher)
        time.sleep(1)
        pause(settings)
        safe_click(page, f"{STICKER_PACK}-{STICKER_INDEX}", settings.publisher)
        time.sleep(2)
    else:
        raise RuntimeError(f"내부 불변조건 위반 — 모르는 블록 방식: {kind!r}")


def compare(page: Page, title: str) -> dict[str, Any]:
    components: list[dict[str, Any]] = page.evaluate(READ_JS)
    actual_title = next((c["text"].strip() for c in components if c["kind"] == "se-documentTitle"), None)
    lines = [
        " ".join(line.split())
        for c in components
        if c["kind"] in TEXT_COMPONENTS and c["kind"] != "se-documentTitle"
        for line in c["text"].splitlines()
        if line.strip()
    ]
    expected_lines = [line for *_, block_lines in BLOCKS for line in block_lines]
    counts = {kind: sum(1 for c in components if c["kind"] == kind) for kind in EXPECTED_COMPONENTS}
    return {
        "title": {"expected": title, "actual": actual_title, "same": actual_title == title},
        "lines": {"expected": expected_lines, "actual": lines, "same": lines == expected_lines},
        "components": {"expected": EXPECTED_COMPONENTS, "actual": counts, "same": counts == EXPECTED_COMPONENTS},
        "order": [c["kind"] for c in components],
        "align": {c["kind"]: c["align"] for c in components if c["align"]},
    }


def _all_same(result: dict[str, Any]) -> bool:
    return all(result[key]["same"] for key in ("title", "lines", "components"))


def _draft_count(page: Page) -> int:
    buttons = page.get_by_role("button", name=DRAFT_COUNT)
    if buttons.count() != 1:
        raise SystemExit(f"「임시저장된 글 보기」 버튼이 {buttons.count()}개 — 멈춥니다")
    match = DRAFT_COUNT.match(buttons.get_attribute("aria-label") or "")
    if match is None:
        raise SystemExit("임시저장 글 수를 읽지 못했습니다 — 멈춥니다")
    return int(match.group(1))


def _p7_page(context: BrowserContext) -> Page:
    found = [page for page in context.pages if "/postwrite" in page.url and TITLE_PREFIX in page.content()]
    if len(found) != 1:
        raise SystemExit(f"P7 테스트 글 탭이 {len(found)}개 — 멈춥니다")
    return found[0]


def _open_editor(context: BrowserContext, settings: Settings, recorder: Recorder, name: str) -> tuple[Page, bool]:
    page = context.new_page()
    pause(settings)
    page.goto(editor_url(settings), wait_until="load")
    time.sleep(3)
    popup = page.get_by_text(RESUME_POPUP).filter(visible=True).count() > 0
    if popup:
        recorder.screenshot(page, f"{name}-resume-popup.png")
    return page, popup


def _cancel_resume(page: Page, settings: Settings, recorder: Recorder, name: str) -> None:
    # 「취소」는 이어쓰지 않음. P6 실험 내용을 버리려는 것 — 이번 PoC 에서만 사용자 승인 (운영 처리는 08 에서)
    pause(settings)
    safe_click(page, "취소", settings.publisher)
    time.sleep(2)
    recorder.screenshot(page, f"{name}-after-cancel.png")
    if page.get_by_text(RESUME_POPUP).filter(visible=True).count():
        raise SystemExit("「취소」 뒤에도 이어쓰기 팝업이 보입니다 — 멈춥니다")


def build(settings: Settings, *, cancel_resume: bool) -> None:
    recorder = Recorder("p7-build")
    title = f"{TITLE_PREFIX} {run_stamp()}"
    with sync_playwright() as playwright:
        context = chrome.connect(playwright, settings.browser).contexts[0]
        for old in [page for page in context.pages if "/postwrite" in page.url]:
            old.close(run_before_unload=False)  # 쓰다 만 실험 탭 — 저장한 적 없음
        page, popup = _open_editor(context, settings, recorder, "first")
        resume: dict[str, Any] = {"first": popup}
        if popup:
            if not cancel_resume:
                raise SystemExit("이어쓰기 팝업이 떴습니다 — 누르지 않고 멈춥니다")
            _cancel_resume(page, settings, recorder, "first")
            # 「취소」가 보관 내용을 지우는지 — 새 탭으로 다시 들어가 팝업이 또 뜨는지 본다
            page.close(run_before_unload=False)
            page, again = _open_editor(context, settings, recorder, "reopen")
            resume["after_cancel_reopen"] = again
            if again:
                _cancel_resume(page, settings, recorder, "reopen")
        print(f"이어쓰기 팝업: {resume}")
        print(f"임시저장 글 수(쓰기 전): {_draft_count(page)}")
        safe_click_text(page, "제목", settings.publisher)
        type_text(page, settings, title)
        safe_click_text(page, BODY_PLACEHOLDER, settings.publisher)
        for enter_before, kind, content, _ in BLOCKS:
            if enter_before:
                press(page, settings, "Enter")
            _write_block(page, settings, kind, content)
        time.sleep(2)
        result = compare(page, title) | {"draft_count": _draft_count(page), "resume": resume}
        recorder.save_json("compare.json", result)
        recorder.save_text("article.html", page.locator("article.se-components-wrap").evaluate("el => el.outerHTML"))
        shot = recorder.screenshot(page, "full.png", full_page=True)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"대조 {'일치' if _all_same(result) else '불일치'} — 스크린샷: {shot}")


# 에디터 글은 페이지가 아니라 안쪽 상자에서 스크롤됨 → full_page 스크린샷에 안 담김 (P7 실측)
SCROLLER_JS = """(step) => {
  let el = document.querySelector('article.se-components-wrap');
  while (el && !(el.scrollHeight > el.clientHeight + 10 && getComputedStyle(el).overflowY !== 'visible')) {
    el = el.parentElement;
  }
  if (!el) return null;
  if (step === -1) { el.scrollTop = el.scrollHeight; return null; }
  el.scrollTop = step * el.clientHeight * 0.9;
  return {top: el.scrollTop, height: el.scrollHeight, view: el.clientHeight};
}"""


def shots(settings: Settings) -> None:
    """승인용 — 에디터 상자를 위에서부터 나눠 찍고 맨 아래로 되돌린다. 커서 · 내용은 건드리지 않는다."""
    recorder = Recorder("p7-shots")
    with sync_playwright() as playwright:
        page = _p7_page(chrome.connect(playwright, settings.browser).contexts[0])
        step = 0
        while True:
            position = page.evaluate(SCROLLER_JS, step)
            if position is None:
                raise SystemExit("에디터 스크롤 상자를 찾지 못했습니다")
            time.sleep(0.5)
            print(recorder.screenshot(page, f"{step}.png"))
            if position["top"] + position["view"] >= position["height"] or step > 10:
                break
            step += 1
        page.evaluate(SCROLLER_JS, -1)


def save(settings: Settings) -> None:
    recorder = Recorder("p7-save")
    with sync_playwright() as playwright:
        page = _p7_page(chrome.connect(playwright, settings.browser).contexts[0])
        title = next(c["text"].strip() for c in page.evaluate(READ_JS) if c["kind"] == "se-documentTitle")
        result = compare(page, title)
        if not _all_same(result):
            recorder.save_json("compare.json", result)
            raise SystemExit("저장 직전 대조가 다릅니다 — 누르지 않고 멈춥니다")
        before = _draft_count(page)
        pause(settings)
        safe_click(page, "저장", settings.publisher)
        time.sleep(SAVE_WAIT_SECONDS)
        after = _draft_count(page)
        recorder.save_text("after-save-aria.yaml", page.locator("body").aria_snapshot())
        recorder.screenshot(page, "after-save.png")
        pause(settings)
        safe_click(page, f"임시저장된 글 보기, {after}개", settings.publisher)
        time.sleep(2)
        recorder.save_text("draft-list-aria.yaml", page.locator("body").aria_snapshot())
        shot = recorder.screenshot(page, "draft-list.png")
        summary = recorder.save_json(
            "summary.json", {"title": title, "before": before, "after": after, "compare": result}
        )
    print(f"임시저장 글 수 {before} → {after}")
    print(f"요약: {summary}\n목록 스크린샷: {shot}")


DRAFT_ENTRY = re.compile(r'button "(\[테스트\] PoC 03 임시저장 [^"]+)"')


def verify(settings: Settings) -> None:
    """저장 확인 — 탭을 닫고 새 에디터에서 임시저장 목록의 글을 불러와 다시 대조한다 (서버에 저장된 내용을 본다)."""
    recorder = Recorder("p7-verify")
    dialogs: list[str] = []
    with sync_playwright() as playwright:
        context = chrome.connect(playwright, settings.browser).contexts[0]
        saved = _p7_page(context)
        title = next(c["text"].strip() for c in saved.evaluate(READ_JS) if c["kind"] == "se-documentTitle")
        saved.close(run_before_unload=False)
        page, popup = _open_editor(context, settings, recorder, "reopen")

        # 확인창(confirm 등)은 문구만 남기고 닫는다(dismiss) — 무엇을 묻는지 모른 채 수락하지 않음
        def record_and_dismiss(dialog: Dialog) -> None:
            dialogs.append(f"{dialog.type}: {dialog.message}")
            dialog.dismiss()

        page.on("dialog", record_and_dismiss)
        if popup:
            _cancel_resume(page, settings, recorder, "reopen")
        count = _draft_count(page)
        print(f"이어쓰기 팝업: {popup}, 임시저장 글 수: {count}")
        pause(settings)
        safe_click(page, f"임시저장된 글 보기, {count}개", settings.publisher)
        time.sleep(2)
        entries = [name for name in DRAFT_ENTRY.findall(page.locator("body").aria_snapshot()) if name.startswith(title)]
        if len(entries) != 1:
            raise SystemExit(f"목록에서 「{title}」 항목이 {len(entries)}개 — 멈춥니다")
        pause(settings)
        safe_click(page, entries[0], settings.publisher)
        time.sleep(4)
        recorder.save_text("after-load-aria.yaml", page.locator("body").aria_snapshot())
        result = compare(page, title) | {"resume_popup": popup, "draft_count": count, "dialogs": dialogs}
        recorder.save_json("compare.json", result)
        recorder.screenshot(page, "loaded.png")
    print(
        json.dumps({key: result[key] for key in ("title", "components", "resume_popup", "dialogs")}, ensure_ascii=False)
    )
    print(f"본문 줄 일치: {result['lines']['same']} — 불러온 글 대조 {'일치' if _all_same(result) else '불일치'}")


def main(command: str) -> None:
    settings = load_settings()
    if command == "build":
        build(settings, cancel_resume=False)
    elif command == "build-cancel-resume":
        build(settings, cancel_resume=True)
    elif command == "shots":
        shots(settings)
    elif command == "save":
        save(settings)
    elif command == "verify":
        verify(settings)
    else:
        sys.exit("build | build-cancel-resume | shots | save | verify 중 하나를 주세요")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
