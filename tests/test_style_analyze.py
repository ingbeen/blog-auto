"""스타일 분석 — 블록 · 줄 · 끝말 · 감정 표현 · 스티커 수치, profile.json 에 원문이 없는 것 (DESIGN §7.7, D53).

문장 나누기는 실제 kiwi 를 쓴다(네트워크 없음). 기대값은 아래 합성 샘플을 손으로 센 값이다.
"""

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
# 글자 수(공백 포함): 6 · 14 · 6 · 8 · 12 = 46
LINES = ["안녕하세요~", "오늘은 날이 좋아요 ㅋㅋㅋ", "정말 좋았다", "주차 걱정 없음", "다음에 또 갈게요 ㅎㅎ"]


def _line(text: str, visual: int = 1) -> SampleLine:
    return SampleLine(text=text, align="center" if text else None, visual_lines=visual if text else 0)


def _component(kind: Any, lines: list[SampleLine] | None = None, sticker: StickerRef | None = None) -> SampleComponent:
    return SampleComponent(
        type=kind, classes=f"se-component {kind}", lines=lines or [], caption=None, sticker=sticker, links=[]
    )


def _sample(log_no: str = "1") -> Sample:
    """글 블록 [안녕 / 빈 줄 2 / 오늘 · 정말 / 빈 줄 1 / 주차] · 스티커(p1-3) · 그림 · 글 블록 [다음에] · 스티커(?)."""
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
    """블록은 글 블록 안에서 빈 줄 사이의 줄 묶음 — 컴포넌트 경계도 블록을 끊는다 (D100 의 paragraph 블록).

    Given: 빈 줄로 나뉜 세 묶음 + 다른 글 블록의 한 줄
    When: 분석하면
    Then: 블록 4개(줄 수 1 · 2 · 1 · 1), 블록 사이 빈 줄은 2 · 1
    """
    blocks = profile["blocks"]

    assert (blocks["count"], blocks["lines"]) == (4, {"1": 3, "2": 1})
    assert blocks["blank_lines_between"] == {"1": 1, "2": 1}
    assert blocks["chars"]["max"] == 20


def test_line_lengths_and_visual_lines(profile: dict[str, Any]) -> None:
    """줄 글자 수(공백 포함) · 390px 화면 줄 수 · 정렬.

    Given: 글자 줄 5개(6 · 14 · 6 · 8 · 12자), 그중 하나는 화면 2줄
    When: 분석하면
    Then: 줄 5개 · 중앙값 8 · 최댓값 14, 화면 줄 수 1이 4개 · 2가 1개, 모두 가운데 정렬
    """
    lines = profile["lines"]

    assert (lines["count"], lines["length_chars"]["median"], lines["length_chars"]["max"]) == (5, 8, 14)
    assert lines["visual_lines"] == {"1": 4, "2": 1}
    assert lines["align"] == {"center": 5}


def test_ending_classes(profile: dict[str, Any]) -> None:
    """끝말 갈래 — 해요체(세요 · 어요 · ㄹ게요) · 해라체(다) · 명사형(음). 끝의 ㅋㅋ · ~ 는 끝말이 아니다.

    Given: 다섯 문장 — 「~세요~」 「~좋아요 ㅋㅋㅋ」 「~좋았다」 「~없음」 「~갈게요 ㅎㅎ」
    When: 분석하면
    Then: 해요체 3 · 해라체 1 · 명사형 1
    """
    classes = {kind: item["count"] for kind, item in profile["endings"]["classes"].items()}

    assert classes == {"해요체": 3, "해라체": 1, "명사형(~음 · ~함)": 1}
    assert profile["sentences"]["count"] == 5


def test_markers_per_thousand_chars(profile: dict[str, Any]) -> None:
    """ㅋㅋ · ㅎㅎ 는 이어진 덩어리 하나를 1회로, 본문 1,000자당.

    Given: 본문 46자에 ㅋㅋㅋ 1덩어리 · ㅎㅎ 1덩어리 · ~ 1개 · ! 없음
    When: 분석하면
    Then: ㅋㅋ · ㅎㅎ · ~ 는 1000/46, ! 는 0
    """
    per = profile["per_1000_chars"]

    assert per["ㅋㅋ"] == pytest.approx(21.74)
    assert per["ㅎㅎ"] == pytest.approx(21.74)
    assert per["~"] == pytest.approx(21.74)
    assert (per["!"], per["emoji"]) == (0.0, 0.0)


def test_sticker_counts_positions_and_identity(profile: dict[str, Any]) -> None:
    """스티커 수 · 위치(컴포넌트 순서의 앞 20% · 뒤 20%) · 팩 · 식별 못 한 수.

    Given: 컴포넌트 5개 중 2번째(1/4 지점)와 마지막(끝)이 스티커, 하나는 식별 정보 없음
    When: 분석하면
    Then: 2개 · middle 1 · outro 1, p1-3 하나, 식별 못 함 1
    """
    stickers = profile["stickers"]

    assert stickers["count"] == 2
    assert {kind: item["count"] for kind, item in stickers["position"].items()} == {"middle": 1, "outro": 1}
    assert (stickers["top_items"], stickers["unidentified"]) == ([{"item": "p1-3", "count": 1}], 1)


def test_profile_has_no_original_sentences(profile: dict[str, Any]) -> None:
    """profile.json 은 커밋된다 — 샘플의 원문 줄이 들어가지 않는다 (D53).

    Given: 다섯 줄의 원문
    When: 프로필을 JSON 으로 쓰면
    Then: 어느 줄도 그 안에 없다
    """
    text = json.dumps(profile, ensure_ascii=False)

    assert [line for line in LINES if line in text] == []


def test_no_samples_is_rejected(morphology: KiwiMorphology) -> None:
    """샘플이 없으면 ValueError — 빈 프로필을 쓰지 않는다 (경계).

    Given: 샘플 0편
    When: 분석하면
    Then: ValueError 와 고칠 방법
    """
    with pytest.raises(ValueError, match="blog style extract"):
        analyze([], morphology, pack="pack1", generated_at="t")


def test_summary_of_one_value_is_that_value() -> None:
    """값 하나의 요약은 그 값 — p90 은 가장 가까운 순위 (경계).

    Given: 값 하나 [7]
    When: 요약하면
    Then: 중앙값 · p90 · 최댓값이 7
    """
    assert summary([7]) == {"n": 1, "mean": 7, "median": 7, "p90": 7, "max": 7}


@pytest.fixture
def packs(tmp_path: Path) -> Iterator[Path]:
    directory = samples_dir(tmp_path, "pack1")
    directory.mkdir(parents=True)
    for log_no in ("10", "9"):
        write_sample(directory, _sample(log_no), "<div></div>")
    yield tmp_path


def test_load_samples_orders_by_post_number_and_ignores_other_json(packs: Path) -> None:
    """샘플은 글번호(숫자) 순 — 이름이 숫자가 아닌 JSON(sticker_contexts.json)은 샘플이 아니다.

    Given: 글 10 · 9 의 샘플과 sticker_contexts.json
    When: 샘플을 읽으면
    Then: 9 · 10 순서, 두 편
    """
    directory = samples_dir(packs, "pack1")
    (directory / "sticker_contexts.json").write_text("[]", encoding="utf-8")

    samples = load_samples(directory)

    assert [sample.log_no for sample in samples] == ["9", "10"]


def test_run_analyze_writes_profile_and_contexts_apart(packs: Path, morphology: KiwiMorphology) -> None:
    """profile.json 은 팩 폴더(커밋), 스티커 앞뒤 줄은 samples/(git 제외)에 따로 쓴다.

    Given: 샘플 두 편
    When: 분석 명령을 돌리면
    Then: 팩 폴더에 profile.json, samples/ 에 sticker_contexts.json — 첫 스티커의 앞 줄은 앞 블록의 마지막 줄
    """
    outcome = run_analyze("pack1", packs_dir=packs, morphology=morphology, now=lambda: NOW)

    assert outcome.profile_path == packs / "pack1" / "profile.json"
    assert outcome.contexts_path.parent == samples_dir(packs, "pack1")
    contexts = json.loads(outcome.contexts_path.read_text(encoding="utf-8"))
    assert (contexts[0]["before"], contexts[0]["after"], contexts[0]["item"]) == (LINES[3], LINES[4], "p1-3")
    assert contexts[1]["after"] is None
