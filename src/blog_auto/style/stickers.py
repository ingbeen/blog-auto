"""내 스티커 패널 확인 — 매핑한 스티커가 내 에디터 패널에 정확히 하나씩 있는지와 내 팩 목록 (DESIGN §7.7, D63).

전용 프로필(내 계정)로 글쓰기 화면에 들어가 「스티커 추가」 · 팩 탭 · 「팝업 닫기」만 누른다. 글은 쓰지 않는다 —
글을 쓰지 않고 닫은 탭은 이어쓰기 팝업을 남기지 않았다 (docs/POC.md P13). 진입 화면이 글쓰기 화면이 아니면
(로그인 · 이어쓰기 팝업 · 모르는 화면) 아무것도 누르지 않고 멈춘다.
"""

import random
import re
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from playwright.sync_api import BrowserContext, Page, sync_playwright

from blog_auto.browser import chrome
from blog_auto.config import Settings
from blog_auto.publisher.editor import SIDEBAR_CLOSE, STICKER_OPEN, Editor, EditorError
from blog_auto.publisher.guard import safe_click
from blog_auto.publisher.session import Entry, open_editor
from blog_auto.writer.drafting import StickerChoice

# 패널의 팩 탭 이름표는 팩 ID(`cafe_001`), 스티커는 `<팩>-<순번>` — 에디터의 다른 버튼은 한글 이름표 (P13)
PACK_LABEL = re.compile(r"^[A-Za-z0-9_]+$")
ITEM_LABEL = re.compile(r"^[A-Za-z0-9_]+-\d+$")
PANEL_TIMEOUT_SECONDS = 10
POLL_SECONDS = 0.5


@dataclass
class PanelReport:
    entry: str  # 진입 화면 (Entry 값) — ready 가 아니면 아무것도 누르지 않았다
    missing: list[str] = field(default_factory=list)  # 매핑했지만 패널에 정확히 하나가 아닌 스티커
    packs: dict[str, int] = field(default_factory=dict)  # 내 팩 → 스티커 수


class PanelDriver(Protocol):
    """브라우저 쪽 — 실제는 전용 크롬, 테스트는 가짜."""

    def inspect(self, choices: Sequence[StickerChoice], shots_dir: Path) -> PanelReport: ...


PanelFactory = Callable[[Settings], AbstractContextManager[PanelDriver]]


@contextmanager
def chrome_panel(settings: Settings) -> Iterator[PanelDriver]:
    with sync_playwright() as playwright, chrome.chrome_session(playwright, settings.browser) as browser:
        yield ChromePanel(browser.contexts[0], settings, random.Random())


class ChromePanel:
    def __init__(self, context: BrowserContext, settings: Settings, rng: random.Random) -> None:
        self._context = context
        self._settings = settings
        self._rng = rng

    def inspect(self, choices: Sequence[StickerChoice], shots_dir: Path) -> PanelReport:
        # 매핑 확인은 임시저장과 같은 길(check_stickers) — 그 길은 패널을 닫고 끝난다. 한 탭에서 패널을 두 번 여는 길은
        # 시험하지 않아, 팩 목록은 새 탭에서 패널을 처음 열어 읽는다 (P13 과 같은 길)
        report = PanelReport(entry="")
        page = self._enter(report, shots_dir)
        if page is None:
            return report
        try:
            missing = Editor(page, self._settings.publisher, self._pause).check_stickers(dict(enumerate(choices)))
            report.missing = [choices[index].item for index in sorted(missing)]
        finally:
            page.close()
        self._pause()
        page = self._enter(report, shots_dir)
        if page is None:
            return report
        try:
            report.packs = self._inventory(Editor(page, self._settings.publisher, self._pause), page, shots_dir)
        finally:
            page.close()
        return report

    def _enter(self, report: PanelReport, shots_dir: Path) -> Page | None:
        """글쓰기 화면이 아니면(로그인 · 이어쓰기 팝업 · 모르는 화면) 아무것도 누르지 않고 None."""
        page, entry = open_editor(self._context, blog_id=self._settings.blog.blog_id)
        report.entry = entry.value
        if entry is Entry.READY:
            return page
        page.screenshot(path=shots_dir / "entry.png")
        page.close()
        return None

    def _inventory(self, editor: Editor, page: Page, shots_dir: Path) -> dict[str, int]:
        rules = self._settings.publisher
        self._pause()
        safe_click(page, STICKER_OPEN, rules)
        # 패널을 연 직후에는 팩 탭이 아직 없다 (08 확인)
        wait_for_panel(lambda: page.get_by_role("button", name=ITEM_LABEL).count() > 0, "스티커")
        packs: dict[str, int] = {}
        for pack in _labels(page, PACK_LABEL):
            editor.click_pack(pack)
            items = page.get_by_role("button", name=re.compile("^" + re.escape(pack) + r"-\d+$"))
            wait_for_panel(lambda items=items: items.count() > 0, f"팩 {pack} 스티커")
            packs[pack] = items.count()
            panel = items.first.locator("xpath=ancestor::*[contains(@class,'sticker')][1]")
            if packs[pack] and panel.count() == 1:
                panel.screenshot(path=shots_dir / f"panel-{pack}.png")
        self._pause()
        safe_click(page, SIDEBAR_CLOSE, rules)
        return packs

    def _pause(self) -> None:
        browser = self._settings.browser
        time.sleep(self._rng.randint(browser.delay_ms_min, browser.delay_ms_max) / 1000)


def _labels(page: Page, pattern: re.Pattern[str]) -> list[str]:
    buttons = page.get_by_role("button", name=pattern)
    labels = []
    for index in range(buttons.count()):
        button = buttons.nth(index)
        label = button.get_attribute("aria-label") or button.inner_text().strip()
        if label and label not in labels:
            labels.append(label)
    return labels


def wait_for_panel(ready: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + PANEL_TIMEOUT_SECONDS
    while not ready():
        if time.monotonic() >= deadline:
            raise EditorError(f"스티커 패널에 {what} 버튼이 {PANEL_TIMEOUT_SECONDS}초 안에 나타나지 않았습니다")
        time.sleep(POLL_SECONDS)
