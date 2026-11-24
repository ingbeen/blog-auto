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
from blog_auto.style_packs import StickerChoice

PACK_LABEL = re.compile(r"^[A-Za-z0-9_]+$")
ITEM_LABEL = re.compile(r"^[A-Za-z0-9_]+-\d+$")
PANEL_TIMEOUT_SECONDS = 10
POLL_SECONDS = 0.5


@dataclass
class PanelReport:
    entry: str
    missing: list[str] = field(default_factory=list)
    packs: dict[str, int] = field(default_factory=dict)


class PanelDriver(Protocol):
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
        chrome.human_pause(self._settings.browser, self._rng)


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
