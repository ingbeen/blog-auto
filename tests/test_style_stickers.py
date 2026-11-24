import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from blog_auto import style_packs
from blog_auto.clock import KST
from blog_auto.config import Settings, load_settings
from blog_auto.db.connection import connect
from blog_auto.publisher.editor import EditorError
from blog_auto.style import stickers
from blog_auto.style.command import run_sticker_check
from blog_auto.style.stickers import PanelReport
from blog_auto.style_packs import StickerChoice

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 11, 19, 12, 0, tzinfo=KST)


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
        }
    )
    return load_settings(config_file, tmp_path / ".env")


@pytest.fixture
def packs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    pack = tmp_path / "packs" / "pack1"
    pack.mkdir(parents=True)
    content = {
        "emotions": ["반가움", "마무리", "놀람"],
        "map": {
            "반가움": [{"pack": "cafe_001", "item": "cafe_001-1"}, {"pack": "cafe_002", "item": "cafe_002-5"}],
            "마무리": [{"pack": "cafe_001", "item": "cafe_001-1"}],
        },
    }
    (pack / "sticker_map.json").write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(style_packs, "STYLE_PACKS_DIR", tmp_path / "packs")
    return tmp_path / "packs"


@dataclass
class FakePanel:
    report: PanelReport
    received: list[str] = field(default_factory=list)

    def inspect(self, choices: Sequence[StickerChoice], shots_dir: Path) -> PanelReport:
        self.received = [choice.item for choice in choices]
        return self.report


def _factory(panel: FakePanel) -> Callable[[Settings], Any]:
    @contextmanager
    def open_panel(_: Settings) -> Iterator[FakePanel]:
        yield panel

    return open_panel


def test_mapped_stickers_are_checked_once_each(settings: Settings, packs: Path) -> None:
    panel = FakePanel(PanelReport(entry="ready", packs={"cafe_001": 24, "cafe_002": 24}))

    outcome = run_sticker_check(
        settings, "pack1", packs_dir=packs, trigger_type="MANUAL", panel_factory=_factory(panel), now=lambda: NOW
    )

    assert (panel.received, outcome.exit_code) == (["cafe_001-1", "cafe_002-5"], 0)
    db = connect(settings.paths.db_file)
    try:
        assert [tuple(row) for row in db.execute("SELECT COMMAND, EXIT_CODE FROM runs")] == [("STYLE_STICKERS", 0)]
    finally:
        db.close()


@pytest.mark.parametrize(
    "report",
    [PanelReport(entry="ready", missing=["cafe_002-5"]), PanelReport(entry="resume")],
    ids=["missing_sticker", "not_editor_screen"],
)
def test_missing_sticker_or_other_screen_fails(settings: Settings, packs: Path, report: PanelReport) -> None:
    outcome = run_sticker_check(
        settings,
        "pack1",
        packs_dir=packs,
        trigger_type="MANUAL",
        panel_factory=_factory(FakePanel(report)),
        now=lambda: NOW,
    )

    assert outcome.exit_code == 1
    assert outcome.run_dir is not None
    saved = json.loads((outcome.run_dir / "stickers.json").read_text(encoding="utf-8"))
    assert saved["entry"] == report.entry


def test_panel_wait_raises_when_time_runs_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stickers, "PANEL_TIMEOUT_SECONDS", 0)

    stickers.wait_for_panel(lambda: True, "스티커")
    with pytest.raises(EditorError, match="팩 cafe_001 스티커"):
        stickers.wait_for_panel(lambda: False, "팩 cafe_001 스티커")


def test_panel_error_ends_with_exit_code_one(settings: Settings, packs: Path) -> None:
    class FailingPanel:
        def inspect(self, choices: Sequence[StickerChoice], shots_dir: Path) -> PanelReport:
            raise EditorError("스티커 패널에 스티커 버튼이 10초 안에 나타나지 않았습니다")

    @contextmanager
    def open_panel(_: Settings) -> Iterator[FailingPanel]:
        yield FailingPanel()

    outcome = run_sticker_check(
        settings, "pack1", packs_dir=packs, trigger_type="MANUAL", panel_factory=open_panel, now=lambda: NOW
    )

    assert outcome.exit_code == 1
    assert outcome.error is not None and "나타나지 않았습니다" in outcome.error


def test_bad_pack_name_is_refused_before_browser(settings: Settings, packs: Path) -> None:
    outcome = run_sticker_check(
        settings,
        "../pack1",
        packs_dir=packs,
        trigger_type="MANUAL",
        panel_factory=lambda _: pytest.fail("브라우저를 띄우면 안 됨"),
        now=lambda: NOW,
    )

    assert (outcome.exit_code, outcome.run_dir) == (1, None)
    assert outcome.error is not None and "팩 이름" in outcome.error
