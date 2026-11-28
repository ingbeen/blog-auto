import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from blog_auto.clock import KST
from blog_auto.style.analyze import KiwiMorphology, analyze, summary
from blog_auto.style.command import run_analyze
from blog_auto.style.sample import (
    Sample,
    SampleComponent,
    SampleLine,
    StickerRef,
    load_samples,
    samples_dir,
    write_sample,
)

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=KST)
LINES = ["안녕하세요~", "오늘은 날이 좋아요 ㅋㅋㅋ", "정말 좋았다", "주차 걱정 없음", "다음에 또 갈게요 ㅎㅎ"]


def _line(text: str, visual: int = 1) -> SampleLine:
    return SampleLine(text=text, align="center" if text else None, visual_lines=visual if text else 0)


def _component(kind: Any, lines: list[SampleLine] | None = None, sticker: StickerRef | None = None) -> SampleComponent:
    return SampleComponent(
        type=kind, classes=f"se-component {kind}", lines=lines or [], caption=None, sticker=sticker, links=[]
    )


def _sample(log_no: str = "1") -> Sample:
    first = [_line(LINES[0]), _line(""), _line(""), _line(LINES[1], 2), _line(LINES[2]), _line(""), _line(LINES[3])]
    return Sample(
        blog_id="a_blog",
        log_no=log_no,
        url=f"https://m.blog.naver.com/a_blog/{log_no}",
        title=None,
        published_at=None,
        category=None,
        extracted_at="2026-11-19T12:00:00+09:00",
        viewport_width=390,
        font=None,
        components=[
            _component("text", first),
            _component("sticker", sticker=StickerRef(pack="p1", seq=3)),
            _component("image"),
            _component("text", [_line(LINES[4])]),
            _component("sticker"),
        ],
    )


@pytest.fixture(scope="module")
def morphology() -> KiwiMorphology:
    return KiwiMorphology()


@pytest.fixture(scope="module")
def profile(morphology: KiwiMorphology) -> dict[str, Any]:
    return analyze([_sample()], morphology, pack="pack1", generated_at="t")


def test_blocks_are_split_by_blank_lines(profile: dict[str, Any]) -> None:
    blocks = profile["blocks"]

    assert (blocks["count"], blocks["lines"]) == (4, {"1": 3, "2": 1})
    assert blocks["blank_lines_between"] == {"1": 1, "2": 1}
    assert blocks["chars"]["max"] == 20


def test_line_lengths_count_spaces_and_visual_lines_use_the_mobile_width(profile: dict[str, Any]) -> None:
    lines = profile["lines"]

    assert (lines["count"], lines["length_chars"]["median"], lines["length_chars"]["max"]) == (5, 8, 14)
    assert lines["visual_lines"] == {"1": 4, "2": 1}
    assert lines["align"] == {"center": 5}


def test_endings_are_classified_ignoring_trailing_laughs_and_tildes(profile: dict[str, Any]) -> None:
    classes = {kind: item["count"] for kind, item in profile["endings"]["classes"].items()}

    assert classes == {"해요체": 3, "해라체": 1, "명사형(~음 · ~함)": 1}
    assert profile["sentences"]["count"] == 5


def test_markers_count_laugh_runs_once_per_thousand_chars(profile: dict[str, Any]) -> None:
    per = profile["per_1000_chars"]

    assert per["ㅋㅋ"] == pytest.approx(21.74)
    assert per["ㅎㅎ"] == pytest.approx(21.74)
    assert per["~"] == pytest.approx(21.74)
    assert (per["!"], per["emoji"]) == (0.0, 0.0)


def test_sticker_counts_positions_and_identity(profile: dict[str, Any]) -> None:
    stickers = profile["stickers"]

    assert stickers["count"] == 2
    assert {kind: item["count"] for kind, item in stickers["position"].items()} == {"middle": 1, "outro": 1}
    assert (stickers["top_items"], stickers["unidentified"]) == ([{"item": "p1-3", "count": 1}], 1)


def test_profile_has_no_original_sentences(profile: dict[str, Any]) -> None:
    text = json.dumps(profile, ensure_ascii=False)

    assert [line for line in LINES if line in text] == []


def test_profile_has_no_blog_id_or_post_numbers(morphology: KiwiMorphology) -> None:
    profile = analyze([_sample("900000000001"), _sample("900000000002")], morphology, pack="pack1", generated_at="t")

    text = json.dumps(profile, ensure_ascii=False)

    assert [value for value in ("a_blog", "900000000001", "900000000002") if value in text] == []


def test_no_samples_is_rejected(morphology: KiwiMorphology) -> None:
    with pytest.raises(ValueError, match="blog style extract"):
        analyze([], morphology, pack="pack1", generated_at="t")


def test_summary_of_one_value_is_that_value() -> None:
    assert summary([7]) == {"n": 1, "mean": 7, "median": 7, "p90": 7, "max": 7}


@pytest.fixture
def packs(tmp_path: Path) -> Iterator[Path]:
    directory = samples_dir(tmp_path, "pack1")
    directory.mkdir(parents=True)
    for log_no in ("10", "9"):
        write_sample(directory, _sample(log_no), "<div></div>")
    yield tmp_path


def test_load_samples_orders_by_post_number_and_ignores_other_json(packs: Path) -> None:
    directory = samples_dir(packs, "pack1")
    (directory / "sticker_contexts.json").write_text("[]", encoding="utf-8")

    samples = load_samples(directory)

    assert [sample.log_no for sample in samples] == ["9", "10"]


def test_run_analyze_writes_profile_and_contexts_apart(packs: Path, morphology: KiwiMorphology) -> None:
    outcome = run_analyze("pack1", packs_dir=packs, morphology=morphology, now=lambda: NOW)

    assert outcome.profile_path == packs / "pack1" / "profile.json"
    assert outcome.contexts_path.parent == samples_dir(packs, "pack1")
    contexts = json.loads(outcome.contexts_path.read_text(encoding="utf-8"))
    assert (contexts[0]["before"], contexts[0]["after"], contexts[0]["item"]) == (LINES[3], LINES[4], "p1-3")
    assert contexts[1]["after"] is None
