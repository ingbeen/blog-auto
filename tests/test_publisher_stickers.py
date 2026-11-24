import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from blog_auto.config import PublisherConfig, load_settings
from blog_auto.publisher import editor as editor_module
from blog_auto.publisher import guard
from blog_auto.publisher.editor import Editor
from blog_auto.style_packs import StickerChoice

WriteConfig = Callable[[dict[str, str]], Path]
PACKS = ["motion2d_01", "motion3d_02", "cafe_004", "cafe_005", "cafe_001", "cafe_002", "clip_001"]

PANEL = """
<style>
body { margin: 0; }
#title { position: absolute; left: 0; top: 0; width: 400px; height: 300px; background: #EEEEEE; }
#open { position: absolute; left: 10px; top: 320px; }
aside { position: absolute; left: 400px; top: 0; width: 300px; }
.se-panel-tab-sticker { position: relative; width: 300px; height: 40px; overflow: hidden; }
.prev, .next { position: absolute; top: 0; width: 24px; height: 40px; z-index: 2; background: #FFFFFF; }
.prev { left: 0; } .next { right: 0; }
#tabs { list-style: none; margin: 0; padding: 0 0 0 24px; display: flex; }
#tabs button { width: 40px; height: 30px; margin-right: 4px; }
</style>
<div id="title">제목</div>
<button id="open">스티커 추가</button>
<aside>
  <div class="se-panel-tab se-panel-tab-sticker">
    <button class="prev" onclick="move(132)" disabled>이전</button>
    <button class="next" onclick="move(-132)">다음</button>
    <ul id="tabs" style="transform: translateX(0px)">TABS</ul>
  </div>
  <div id="items"></div>
  <button>팝업 닫기</button>
</aside>
<script>
window.clicked = [];
let shift = 0;
function place(value) {
  shift = Math.min(0, Math.max(-264, value));
  document.getElementById("tabs").style.transform = `translateX(${shift}px)`;
  document.querySelector(".prev").disabled = shift === 0;
  document.querySelector(".next").disabled = shift === -264;
}
function move(delta) {
  window.clicked.push(delta > 0 ? "이전" : "다음");
  place(shift + delta);
}
function jumpLater(to, ms) {
  setTimeout(() => place(to), ms);
}
function pick(pack) {
  window.clicked.push(pack);
  document.getElementById("items").innerHTML = [1, 2, 3].map((n) => `<button>${pack}-${n}</button>`).join("");
}
</script>
""".replace("TABS", "".join(f"<li><button onclick=\"pick('{pack}')\">{pack}</button></li>" for pack in PACKS))


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(channel="chrome", headless=True)
        yield launched
        launched.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    opened = browser.new_page(viewport={"width": 1000, "height": 600})
    opened.set_default_timeout(3000)
    opened.set_content(PANEL)
    yield opened
    opened.close()


@pytest.fixture
def rules(write_config: WriteConfig, tmp_path: Path) -> PublisherConfig:
    return load_settings(write_config({}), tmp_path / ".env").publisher


def test_hidden_pack_tabs_on_both_sides_are_brought_into_view(page: Page, rules: PublisherConfig) -> None:
    choices = {
        0: StickerChoice("clip_001", "clip_001-2"),
        1: StickerChoice("motion2d_01", "motion2d_01-1"),
        2: StickerChoice("cafe_005", "cafe_005-9"),
    }

    missing = Editor(page, rules, lambda: None).check_stickers(choices)

    assert missing == {2}
    assert page.evaluate("window.clicked") == ["다음", "clip_001", "이전", "motion2d_01", "cafe_005"]


def test_visible_pack_tab_is_clicked_without_moving(page: Page, rules: PublisherConfig) -> None:
    missing = Editor(page, rules, lambda: None).check_stickers({0: StickerChoice("cafe_001", "cafe_001-1")})

    assert (missing, page.evaluate("window.clicked")) == (set(), ["cafe_001"])


def test_strip_moving_by_itself_between_reading_and_clicking_is_read_again(page: Page, rules: PublisherConfig) -> None:
    page.evaluate("() => { document.getElementById('open').onclick = () => jumpLater(-264, 600); }")

    missing = Editor(page, rules, lambda: time.sleep(0.8)).check_stickers({0: StickerChoice("clip_001", "clip_001-2")})

    assert (missing, page.evaluate("window.clicked")) == (set(), ["clip_001"])


def test_decision_is_read_again_before_clicking_even_if_the_arrow_still_works(
    page: Page, rules: PublisherConfig
) -> None:
    page.evaluate("() => { document.getElementById('open').onclick = () => jumpLater(-132, 600); }")

    missing = Editor(page, rules, lambda: time.sleep(0.8)).check_stickers({0: StickerChoice("clip_001", "clip_001-2")})

    assert (missing, page.evaluate("window.clicked")) == (set(), ["clip_001"])


def test_arrow_click_that_times_out_is_decided_again(
    page: Page, rules: PublisherConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    strip_clicks: list[tuple[str, float | None]] = []

    def flaky_click(scope: Any, label: str, click_rules: PublisherConfig, **kwargs: Any) -> None:
        if label in ("다음", "clip_001"):
            strip_clicks.append((label, kwargs.get("timeout_ms")))
            if strip_clicks == [("다음", kwargs.get("timeout_ms"))]:
                raise PlaywrightTimeoutError("Locator.click: Timeout exceeded.")
        guard.safe_click(scope, label, click_rules, **kwargs)

    monkeypatch.setattr(editor_module, "safe_click", flaky_click)

    missing = Editor(page, rules, lambda: None).check_stickers({0: StickerChoice("clip_001", "clip_001-2")})

    short = editor_module.PACK_TAB_CLICK_TIMEOUT_MS
    assert (missing, page.evaluate("window.clicked")) == (set(), ["다음", "clip_001"])
    assert strip_clicks == [("다음", short), ("다음", short), ("clip_001", short)]
