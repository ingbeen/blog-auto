"""스티커 팩 탭 넘김 — 줄 밖으로 밀린 팩 탭은 「이전」 · 「다음」으로 넘겨 보이게 한 뒤 누른다 (docs/POC.md P13).

넘김 줄은 실제 DOM 배치(가려짐)에 달려 있어 시스템 크롬을 헤드리스로 띄운 가짜 패널에서 실제 `Editor` 를 돌린다.
네트워크는 쓰지 않는다.
"""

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
from blog_auto.writer.drafting import StickerChoice

WriteConfig = Callable[[dict[str, str]], Path]
PACKS = ["motion2d_01", "motion3d_02", "cafe_004", "cafe_005", "cafe_001", "cafe_002", "clip_001"]

# 에디터처럼 — 줄 왼쪽 밖은 제목 칸이 덮고, 줄은 overflow:hidden 에 translateX 로 넘긴다. 팩마다 스티커 3개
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
// 끝에 닿은 쪽 화살표는 꺼진다 — 처음에는 「이전」이 꺼져 있다 (docs/POC.md P14)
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
// 패널을 다시 열면 줄이 스스로 넘어가는 것 흉내 — 아무것도 누르지 않은 채 ms 뒤에 to 로 (끝은 -264)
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
    # 가려진 탭을 누르려 하면 Playwright 는 기본 30초를 기다린다 — 실패가 빨리 드러나게
    opened.set_default_timeout(3000)
    opened.set_content(PANEL)
    yield opened
    opened.close()


@pytest.fixture
def rules(write_config: WriteConfig, tmp_path: Path) -> PublisherConfig:
    return load_settings(write_config({}), tmp_path / ".env").publisher


def test_hidden_pack_tabs_on_both_sides_are_brought_into_view(page: Page, rules: PublisherConfig) -> None:
    """오른쪽 밖 탭은 「다음」으로, 그 뒤 왼쪽 밖으로 밀린 탭은 「이전」으로 꺼내 누른다 (08 은 한 팩만 시험했다).

    Given: 처음에 줄 오른쪽 밖에 있는 clip_001, 그 다음 맨 왼쪽 motion2d_01 의 스티커를 미리 확인
    When: check_stickers
    Then: 「다음」 → clip_001 → 「이전」 → motion2d_01 순서로 눌리고, 없는 스티커(cafe_005-9)만 빠짐
    """
    choices = {
        0: StickerChoice("clip_001", "clip_001-2"),
        1: StickerChoice("motion2d_01", "motion2d_01-1"),
        2: StickerChoice("cafe_005", "cafe_005-9"),
    }

    missing = Editor(page, rules, lambda: None).check_stickers(choices)

    assert missing == {2}
    assert page.evaluate("window.clicked") == ["다음", "clip_001", "이전", "motion2d_01", "cafe_005"]


def test_visible_pack_tab_is_clicked_without_moving(page: Page, rules: PublisherConfig) -> None:
    """이미 보이는 탭은 넘기지 않고 바로 누른다 (경계 — 08 에서 시험한 한 팩 길).

    Given: 처음부터 보이는 cafe_001 의 스티커
    When: check_stickers
    Then: 화살표 없이 cafe_001 만 눌림, 빠진 것 없음
    """
    missing = Editor(page, rules, lambda: None).check_stickers({0: StickerChoice("cafe_001", "cafe_001-1")})

    assert (missing, page.evaluate("window.clicked")) == (set(), ["cafe_001"])


def test_strip_moving_by_itself_between_reading_and_clicking_is_read_again(page: Page, rules: PublisherConfig) -> None:
    """판정한 뒤 쉬는 동안 줄이 스스로 넘어가면 다시 읽고 판정한다 — 꺼진 화살표를 누르러 가지 않는다.

    [실측] 2026-11-19 첫 blog run: 패널을 다시 연 직후 「다음」을 골랐는데 누를 때는 꺼져 있어 30초 시간 초과.
    줄이 마지막에 고른 팩(맨 오른쪽) 쪽으로 스스로 넘어간 것으로 본다(추정).

    Given: 처음에 줄 오른쪽 밖인 clip_001, 「스티커 추가」를 누르고 0.6초 뒤 줄이 스스로 끝으로 넘어감
           (clip_001 이 보이고 「다음」이 꺼짐), 동작 사이 쉼 0.8초 — 판정(약 0.2초)과 누름(약 1초) 사이에 넘어간다
    When: check_stickers
    Then: 화살표를 누르지 않고 clip_001 만 눌림, 빠진 것 없음
    """
    # 식이 함수면 evaluate 가 그 함수를 바로 부른다 — 감싸서 「누를 때」 넘어가게
    page.evaluate("() => { document.getElementById('open').onclick = () => jumpLater(-264, 600); }")

    missing = Editor(page, rules, lambda: time.sleep(0.8)).check_stickers({0: StickerChoice("clip_001", "clip_001-2")})

    assert (missing, page.evaluate("window.clicked")) == (set(), ["clip_001"])


def test_decision_is_read_again_before_clicking_even_if_the_arrow_still_works(
    page: Page, rules: PublisherConfig
) -> None:
    """쉬는 동안 줄이 넘어가 탭이 보이게 되면, 화살표가 아직 켜져 있어도 누르지 않고 탭을 누른다 — 다시 판정.

    Given: 처음에 줄 오른쪽 밖인 clip_001, 「스티커 추가」를 누르고 0.6초 뒤 줄이 가운데(-132)로 넘어감
           (clip_001 이 보이고 「다음」은 켜짐), 동작 사이 쉼 0.8초
    When: check_stickers
    Then: 화살표 없이 clip_001 만 눌림
    """
    page.evaluate("() => { document.getElementById('open').onclick = () => jumpLater(-132, 600); }")

    missing = Editor(page, rules, lambda: time.sleep(0.8)).check_stickers({0: StickerChoice("clip_001", "clip_001-2")})

    assert (missing, page.evaluate("window.clicked")) == (set(), ["clip_001"])


def test_arrow_click_that_times_out_is_decided_again(
    page: Page, rules: PublisherConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """화살표가 짧은 기다림 안에 눌리지 않으면(TimeoutError) 멈추지 않고 다시 판정해 누른다.

    누르는 사이 꺼지거나 가려지는 순간은 가짜 패널로 결정적으로 만들 수 없어(Playwright 가 스크롤을 바꿔 다시
    시도한다) 첫 화살표 클릭만 TimeoutError 로 바꾼다. 실제 클릭은 그대로.

    Given: 처음에 줄 오른쪽 밖인 clip_001, 첫 「다음」 클릭은 짧은 기다림(timeout_ms) 안에 눌리지 않음
    When: check_stickers
    Then: 「다음」이 한 번 실제로 눌리고 clip_001, 빠진 것 없음. 화살표 · 탭 클릭은 모두 짧은 기다림
    """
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
