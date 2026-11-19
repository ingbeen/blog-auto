"""스티커 팩 탭 넘김 — 줄 밖으로 밀린 팩 탭은 「이전」 · 「다음」으로 넘겨 보이게 한 뒤 누른다 (docs/POC.md P13).

넘김 줄은 실제 DOM 배치(가려짐)에 달려 있어 시스템 크롬을 헤드리스로 띄운 가짜 패널에서 실제 `Editor` 를 돌린다.
네트워크는 쓰지 않는다.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

from blog_auto.config import PublisherConfig, load_settings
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
    <button class="prev" onclick="move(132)">이전</button>
    <button class="next" onclick="move(-132)">다음</button>
    <ul id="tabs" style="transform: translateX(0px)">TABS</ul>
  </div>
  <div id="items"></div>
  <button>팝업 닫기</button>
</aside>
<script>
window.clicked = [];
let shift = 0;
function move(delta) {
  window.clicked.push(delta > 0 ? "이전" : "다음");
  shift = Math.min(0, Math.max(-264, shift + delta));
  document.getElementById("tabs").style.transform = `translateX(${shift}px)`;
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
