"""스타일 추출 — 주소 · RSS 읽기, 글 화면에서 블록 뽑기, 다시 방문하지 않기 · 멈추기 (DESIGN §7.7, docs/POC.md P13).

글 화면 JS 는 시스템 크롬을 헤드리스로 띄워 합성 HTML(`tests/fixtures/style/`)에서 실제로 돌린다 — 줄 접힘은
실제 DOM 배치에 달려 있어서다. 흐름은 가짜 읽개로 바꾼다. 네트워크는 쓰지 않는다.
"""

import random
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

from blog_auto.clock import KST
from blog_auto.config import Settings, load_settings
from blog_auto.db.connection import connect
from blog_auto.runlog import RunLog
from blog_auto.style.command import ExtractRequest, run_extract
from blog_auto.style.extract import (
    EXTRACT_JS,
    MOBILE_VIEWPORT,
    ExtractStop,
    PostReader,
    PostRef,
    RawPost,
    component_from_raw,
    extract_posts,
    parse_post_url,
    parse_rss,
    read_url_file,
)
from blog_auto.style.sample import pack_dir, read_sample, sample_file

WriteConfig = Callable[[dict[str, str]], Path]
FIXTURE = Path(__file__).parent / "fixtures" / "style" / "se-one-post.html"
NOW = datetime(2026, 11, 19, 12, 0, tzinfo=KST)


# ---------------------------------------------------------------- 주소 · RSS


@pytest.mark.parametrize(
    "url",
    [
        "https://blog.naver.com/some_blog/224387569322",
        "https://m.blog.naver.com/some_blog/224387569322",
        "https://blog.naver.com/some_blog/224387569322?fromRss=true&trackingCode=rss",
        "https://blog.naver.com/PostView.naver?blogId=some_blog&logNo=224387569322",
        "  https://m.blog.naver.com/PostView.naver?blogId=some_blog&logNo=224387569322\n",
    ],
)
def test_post_url_forms_give_blog_id_and_log_no(url: str) -> None:
    """PC · 모바일 · RSS 링크 · PostView 꼴에서 블로그 ID · 글번호를 읽는다.

    Given: 같은 글의 여러 주소 꼴
    When: 주소를 읽으면
    Then: 블로그 ID 와 글번호가 같다
    """
    ref = parse_post_url(url)

    assert (ref.blog_id, ref.log_no) == ("some_blog", "224387569322")


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/some_blog/224387569322",
        "https://blog.naver.com/some_blog",
        "https://blog.naver.com/some_blog/abc",
        "https://blog.naver.com/PostView.naver?blogId=some_blog",
        "",
    ],
)
def test_non_post_urls_are_rejected(url: str) -> None:
    """블로그 글 주소가 아니면 ValueError — 엉뚱한 곳을 방문하지 않게.

    Given: 다른 호스트 · 글번호 없음 · 숫자가 아닌 글번호 · 빈 주소
    When: 주소를 읽으면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="주소"):
        parse_post_url(url)


def test_url_file_skips_comments_blanks_and_duplicates(tmp_path: Path) -> None:
    """주소 파일은 주석 · 빈 줄을 건너뛰고 같은 글은 한 번만, 적힌 순서대로.

    Given: 주석 · 빈 줄 · 같은 글의 PC · 모바일 주소가 섞인 파일
    When: 파일을 읽으면
    Then: 글 두 편이 적힌 순서대로
    """
    path = tmp_path / "urls.txt"
    path.write_text(
        "# 참고할 글\n\nhttps://blog.naver.com/a_blog/2\nhttps://m.blog.naver.com/a_blog/2\nhttps://blog.naver.com/a_blog/1\n",
        encoding="utf-8",
    )

    refs = read_url_file(path)

    assert [ref.log_no for ref in refs] == ["2", "1"]


def test_url_file_without_urls_is_rejected(tmp_path: Path) -> None:
    """주소가 하나도 없는 파일은 거부한다 (경계).

    Given: 주석뿐인 파일
    When: 파일을 읽으면
    Then: ValueError
    """
    path = tmp_path / "urls.txt"
    path.write_text("# 비어 있음\n", encoding="utf-8")

    with pytest.raises(ValueError, match="없습니다"):
        read_url_file(path)


RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>t</title>
<item><title>셋째</title><link>https://blog.naver.com/a_blog/3?fromRss=true&amp;trackingCode=rss</link>
<category>여행</category><pubDate>Sun, 23 Aug 2026 17:25:40 +0900</pubDate></item>
<item><title>남의 글</title><link>https://blog.naver.com/other/9</link></item>
<item><title>둘째</title><link>https://blog.naver.com/a_blog/2</link></item>
</channel></rss>"""


def test_rss_items_keep_order_and_drop_other_blogs() -> None:
    """RSS 는 실린 순서(최근 글부터)대로, 그 블로그 글만, 날짜 · 카테고리 원문과 함께.

    Given: 그 블로그 글 둘과 다른 블로그 글 하나가 든 RSS
    When: RSS 를 읽으면
    Then: 그 블로그 글 둘이 실린 순서대로, 첫 글은 날짜 · 카테고리를 가진다
    """
    refs = parse_rss(RSS, "a_blog")

    assert [ref.log_no for ref in refs] == ["3", "2"]
    assert (refs[0].published_at, refs[0].category) == ("Sun, 23 Aug 2026 17:25:40 +0900", "여행")


def test_broken_rss_is_rejected() -> None:
    """XML 이 아니면 ValueError.

    Given: 깨진 XML
    When: RSS 를 읽으면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="XML"):
        parse_rss("<rss><channel>", "a_blog")


# ---------------------------------------------------------------- 블록 정규화


def test_sticker_link_data_becomes_editor_label() -> None:
    """스티커의 packCode · seq 가 에디터 이름표 꼴 <팩>-<순번> 이 된다 (P13).

    Given: 글 화면 스티커 컴포넌트의 data-linkdata
    When: 블록으로 바꾸면
    Then: sticker.item 이 「ogq_0123abc-7」
    """
    raw = {
        "classes": "se-component se-sticker se-l-default",
        "stickerData": '{"src" : "", "packCode" : "ogq_0123abc", "seq" : "7", "width" : "", "height" : ""}',
    }

    component = component_from_raw(raw)

    assert component.type == "sticker"
    assert component.sticker is not None and component.sticker.item == "ogq_0123abc-7"


@pytest.mark.parametrize("data", [None, "not json", '{"packCode": "a b", "seq": "1"}', '{"packCode": "p", "seq": ""}'])
def test_unreadable_sticker_keeps_type_without_identity(data: str | None) -> None:
    """식별 정보를 못 읽은 스티커는 스티커로 남기되 sticker 는 None — 개수 · 위치는 셀 수 있게.

    Given: 없거나 깨졌거나 형식이 틀린 data-linkdata
    When: 블록으로 바꾸면
    Then: type sticker, sticker None
    """
    component = component_from_raw({"classes": "se-component se-sticker", "stickerData": data})

    assert (component.type, component.sticker) == ("sticker", None)


def test_unknown_component_is_other_with_classes() -> None:
    """처음 보는 컴포넌트는 other 와 원래 클래스로 남긴다 — 30편을 본 뒤 셀렉터를 정할 근거.

    Given: 모르는 클래스의 컴포넌트
    When: 블록으로 바꾸면
    Then: type other, classes 원문 그대로
    """
    component = component_from_raw({"classes": "se-component se-somethingNew se-l-default"})

    assert (component.type, component.classes) == ("other", "se-component se-somethingNew se-l-default")


# ---------------------------------------------------------------- 글 화면 JS (헤드리스 크롬)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(channel="chrome", headless=True)
        yield launched
        launched.close()


@pytest.fixture(scope="module")
def extracted(browser: Browser) -> dict[str, Any]:
    page: Page = browser.new_page()
    try:
        page.set_viewport_size(MOBILE_VIEWPORT)
        page.set_content(FIXTURE.read_text(encoding="utf-8"))
        return page.evaluate(EXTRACT_JS)
    finally:
        page.close()


def test_page_components_are_read_in_order(extracted: dict[str, Any]) -> None:
    """본문의 직속 컴포넌트만 순서대로 — 컴포넌트가 아닌 자식은 세기만 한다.

    Given: 글 7 컴포넌트 + 컴포넌트가 아닌 요소 1개가 든 합성 글 화면
    When: 추출 JS 결과를 블록으로 바꾸면
    Then: 종류가 화면 순서대로, 덧붙은 요소는 1개로 셈
    """
    components = [component_from_raw(raw) for raw in extracted["components"]]

    assert [component.type for component in components] == [
        "text",
        "sticker",
        "quote",
        "image",
        "table",
        "text",
        "other",
    ]
    assert (extracted["containerCount"], extracted["otherChildren"], extracted["title"]) == (1, 1, "시험용 제목입니다")


def test_blank_and_image_only_lines(extracted: dict[str, Any]) -> None:
    """\\u200b 뿐인 줄은 빈 줄(""), 그림만 든 줄은 줄로 세지 않는다 (P13).

    Given: 그림만 든 줄 · \\u200b 줄 · 글자 줄 둘이 든 첫 글 블록
    When: 블록으로 바꾸면
    Then: 줄은 빈 줄 · 글자 줄 둘, 빈 줄의 화면 줄 수는 0
    """
    first = component_from_raw(extracted["components"][0])

    assert [line.text for line in first.lines][:2] == ["", "첫 줄은 짧게 씁니다"]
    assert len(first.lines) == 3
    assert first.lines[0].visual_lines == 0


def test_alignment_and_visual_lines(extracted: dict[str, Any]) -> None:
    """정렬은 클래스 끝말, 비면 None. 긴 줄은 390px 화면에서 두 줄 넘게 접힌다.

    Given: 가운데 정렬 짧은 줄 · 정렬 클래스가 빈 긴 줄
    When: 블록으로 바꾸면
    Then: center · 1줄, None · 2줄 이상
    """
    first = component_from_raw(extracted["components"][0])

    assert (first.lines[1].align, first.lines[1].visual_lines) == ("center", 1)
    assert first.lines[2].align is None
    assert first.lines[2].visual_lines >= 2


def test_caption_table_link_and_sticker(extracted: dict[str, Any]) -> None:
    """사진 설명은 caption 으로(줄이 아님), 표는 칸마다 한 줄, 글 안 링크 주소, 스티커 식별 정보.

    Given: 사진 설명이 있는 그림 · 2 × 2 표 · 링크가 든 줄 · 스티커
    When: 블록으로 바꾸면
    Then: 각 값이 위와 같다
    """
    components = [component_from_raw(raw) for raw in extracted["components"]]
    sticker, image, table, linked = components[1], components[3], components[4], components[5]

    assert sticker.sticker is not None and sticker.sticker.item == "ogq_0123abc-7"
    assert (image.caption, image.lines) == ("사진 설명 글자", [])
    assert [line.text for line in table.lines] == ["항목", "값", "가", "나"]
    assert (linked.links, linked.lines[0].align) == (["https://example.com/a"], "left")


def test_font_facts_are_read(extracted: dict[str, Any]) -> None:
    """첫 글자 줄의 글꼴 크기 · 줄 간격 · 문단 폭 — 가독성 수치(D56)의 근거로 잰다 (P13).

    Given: 17px · 줄 간격 1.8 · 폭 335px 인 합성 글 화면
    When: 추출 JS 를 돌리면
    Then: 17px · 30.6px · 335
    """
    assert extracted["font"] == {"fontSize": "17px", "lineHeight": "30.6px", "paragraphWidth": 335}


def test_page_without_editor_body_reports_zero(browser: Browser) -> None:
    """스마트에디터 ONE 본문이 없는 화면은 본문 0개로 알린다 (경계 — 옛 에디터 · 지운 글).

    Given: 본문 컨테이너가 없는 화면
    When: 추출 JS 를 돌리면
    Then: containerCount 0, 블록 없음
    """
    page = browser.new_page()
    try:
        page.set_content("<div id='postViewArea'><p>옛 에디터</p></div>")
        data = page.evaluate(EXTRACT_JS)
    finally:
        page.close()

    assert (data["containerCount"], data["components"]) == (0, [])


# ---------------------------------------------------------------- 흐름 (가짜 읽개)


def _raw(text: str = "줄") -> RawPost:
    line = {"text": text, "classes": "se-text-paragraph se-text-paragraph-align-center", "visualLines": 1}
    data = {
        "containerCount": 1,
        "title": "제목",
        "font": None,
        "components": [{"classes": "se-component se-text", "lines": [line]}],
    }
    return RawPost(final_url="https://m.blog.naver.com/a_blog/1", data=data, container_html="<div>원문</div>")


@dataclass
class FakeReader:
    posts: dict[str, RawPost | ExtractStop]
    rss_text: str = RSS
    viewport_width: int = 390
    read_order: list[str] = field(default_factory=list)
    shots: list[Path] = field(default_factory=list)

    def rss(self, blog_id: str) -> str:
        return self.rss_text

    def read(self, ref: PostRef) -> RawPost:
        self.read_order.append(ref.log_no)
        value = self.posts[ref.log_no]
        if isinstance(value, ExtractStop):
            raise value
        return value

    def screenshot(self, path: Path) -> None:
        self.shots.append(path)


def _refs(*log_nos: str) -> list[PostRef]:
    return [PostRef("a_blog", log_no) for log_no in log_nos]


def _extract(reader: PostReader, refs: list[PostRef], directory: Path, tmp_path: Path, waits: list[int]) -> Any:
    directory.mkdir(parents=True, exist_ok=True)
    run_log = RunLog(tmp_path / "runs", "extract-run", known_secrets=(), now=lambda: NOW)
    return extract_posts(
        reader,
        refs,
        directory,
        run_log=run_log,
        wait=lambda: waits.append(1),
        screenshot=False,
        extracted_at=lambda: "2026-11-19T12:00:00+09:00",
    )


def test_existing_samples_are_not_visited_again(tmp_path: Path) -> None:
    """이미 샘플이 있는 글은 다시 방문하지 않는다 — 다시 돌려도 남의 블로그를 덜 읽는다.

    Given: 글 1 의 샘플이 이미 있음
    When: 글 1 · 2 를 추출하면
    Then: 글 2 만 읽고, 첫 방문 앞에는 기다리지 않는다
    """
    directory = tmp_path / "samples"
    reader = FakeReader({"1": _raw(), "2": _raw()})
    waits: list[int] = []
    _extract(reader, _refs("1"), directory, tmp_path / "first", [])
    reader.read_order.clear()

    report = _extract(reader, _refs("1", "2"), directory, tmp_path, waits)

    assert (reader.read_order, report.existing, report.saved, waits) == (["2"], ["1"], ["2"], [])


def test_waits_only_between_visits(tmp_path: Path) -> None:
    """사람 속도 대기는 방문 사이에만 — 세 편이면 두 번.

    Given: 새 글 세 편
    When: 추출하면
    Then: 대기 2번, 세 편 모두 샘플
    """
    reader = FakeReader({"1": _raw(), "2": _raw(), "3": _raw()})
    waits: list[int] = []

    report = _extract(reader, _refs("1", "2", "3"), tmp_path / "samples", tmp_path, waits)

    assert (len(waits), report.saved) == (2, ["1", "2", "3"])


def test_stop_leaves_remaining_posts_unread(tmp_path: Path) -> None:
    """블로그가 아닌 화면이면 남은 글을 읽지 않고, 마지막 화면을 실행 폴더에 남긴다.

    Given: 글 2 에서 블로그가 아닌 화면으로 넘어감
    When: 글 1 · 2 · 3 을 추출하면
    Then: 글 3 은 읽지 않음, 글 1 만 샘플, 멈춘 까닭 · 마지막 화면 경로가 남음
    """
    directory = tmp_path / "samples"
    reader = FakeReader({"1": _raw(), "2": ExtractStop("로그인 화면"), "3": _raw()})

    report = _extract(reader, _refs("1", "2", "3"), directory, tmp_path, [])

    assert (reader.read_order, report.saved, report.stopped) == (["1", "2"], ["1"], "로그인 화면")
    assert not sample_file(directory, "3").exists()
    assert reader.shots == [tmp_path / "runs" / "extract-run" / "last-screen.png"]


def test_page_without_editor_body_is_skipped_with_reason(tmp_path: Path) -> None:
    """본문이 1개가 아닌 글은 사유를 남기고 건너뛴다 — 다음 글은 계속 읽는다.

    Given: 글 1 은 본문 0개, 글 2 는 정상
    When: 추출하면
    Then: 글 1 은 건너뜀(사유), 글 2 는 샘플
    """
    empty = RawPost(final_url="u", data={"containerCount": 0, "components": []}, container_html="")
    directory = tmp_path / "samples"
    reader = FakeReader({"1": empty, "2": _raw()})

    report = _extract(reader, _refs("1", "2"), directory, tmp_path, [])

    assert report.saved == ["2"]
    assert [log_no for log_no, _ in report.skipped] == ["1"]
    assert not sample_file(directory, "1").exists()


def test_saved_sample_keeps_lines_and_original_html(tmp_path: Path) -> None:
    """샘플 JSON 은 다시 읽어 같은 값이고, 본문 원문 HTML 을 옆에 남긴다.

    Given: 줄 하나인 글
    When: 추출한 샘플을 다시 읽으면
    Then: 줄 글자 · 정렬이 같고 원문 HTML 파일이 있다
    """
    directory = tmp_path / "samples"
    _extract(FakeReader({"1": _raw("안녕하세요")}), _refs("1"), directory, tmp_path, [])

    sample = read_sample(sample_file(directory, "1"))

    assert [(line.text, line.align) for line in sample.components[0].lines] == [("안녕하세요", "center")]
    assert (directory / "1.html").read_text(encoding="utf-8") == "<div>원문</div>"


@pytest.mark.parametrize("name", ["_template", "../up", "한글", ""])
def test_pack_name_must_be_ascii_folder(tmp_path: Path, name: str) -> None:
    """팩 이름은 ASCII 폴더 이름 — 예약(`_template`) · 경로 탈출 · 한글 · 빈 이름은 거부 (D15).

    Given: 쓸 수 없는 팩 이름
    When: 팩 폴더를 구하면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="팩 이름"):
        pack_dir(tmp_path, name)


# ---------------------------------------------------------------- 명령 (실행 기록)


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


def _factory(reader: FakeReader) -> Callable[[Settings], Any]:
    @contextmanager
    def open_reader(_: Settings) -> Iterator[FakeReader]:
        yield reader

    return open_reader


def test_rss_count_limits_latest_posts_and_records_run(settings: Settings, tmp_path: Path) -> None:
    """--count 는 RSS 의 최근 N편 — 실행 기록(STYLE_EXTRACT)과 대기 범위(설정)를 남긴다.

    Given: 그 블로그 글 둘이 든 RSS, count 1, 대기는 설정 범위(10 ~ 30초)
    When: 추출 명령을 돌리면
    Then: 최근 글(3)만 읽고 종료 코드 0, runs 에 한 행
    """
    reader = FakeReader({"3": _raw(), "2": _raw()})
    sleeps: list[float] = []
    request = ExtractRequest(name="pack1", blog_id="a_blog", count=1, urls_file=None)

    outcome = run_extract(
        settings,
        request,
        packs_dir=tmp_path / "packs",
        screenshot=False,
        trigger_type="MANUAL",
        reader_factory=_factory(reader),
        now=lambda: NOW,
        rng=random.Random(1),
        sleep=sleeps.append,
    )

    assert (outcome.exit_code, reader.read_order, sleeps) == (0, ["3"], [])
    db = connect(settings.paths.db_file)
    try:
        rows = db.execute("SELECT COMMAND, EXIT_CODE FROM runs").fetchall()
    finally:
        db.close()
    assert [tuple(row) for row in rows] == [("STYLE_EXTRACT", 0)]


def test_wait_is_drawn_from_configured_range(settings: Settings, tmp_path: Path) -> None:
    """글 사이 대기는 설정의 최소 ~ 최대 안에서 무작위.

    Given: 주소 파일의 글 세 편, 대기 범위 10 ~ 30초(예시 설정)
    When: 추출 명령을 돌리면
    Then: 대기 2번, 모두 10 ~ 30초
    """
    urls = tmp_path / "urls.txt"
    urls.write_text(
        "https://blog.naver.com/a_blog/1\nhttps://blog.naver.com/a_blog/2\nhttps://blog.naver.com/a_blog/3\n"
    )
    sleeps: list[float] = []

    run_extract(
        settings,
        ExtractRequest(name="pack1", blog_id=None, count=0, urls_file=urls),
        packs_dir=tmp_path / "packs",
        screenshot=False,
        trigger_type="MANUAL",
        reader_factory=_factory(FakeReader({"1": _raw(), "2": _raw(), "3": _raw()})),
        now=lambda: NOW,
        rng=random.Random(7),
        sleep=sleeps.append,
    )

    assert len(sleeps) == 2
    assert all(10 <= value <= 30 for value in sleeps)


def test_stop_gives_exit_code_one(settings: Settings, tmp_path: Path) -> None:
    """멈추면 종료 코드 1 — 이미 남긴 샘플은 그대로.

    Given: 첫 글에서 블로그가 아닌 화면
    When: 추출 명령을 돌리면
    Then: 종료 코드 1, 멈춘 까닭이 보고에 있다
    """
    urls = tmp_path / "urls.txt"
    urls.write_text("https://blog.naver.com/a_blog/1\n")

    outcome = run_extract(
        settings,
        ExtractRequest(name="pack1", blog_id=None, count=0, urls_file=urls),
        packs_dir=tmp_path / "packs",
        screenshot=False,
        trigger_type="MANUAL",
        reader_factory=_factory(FakeReader({"1": ExtractStop("보안 확인")})),
        now=lambda: NOW,
        sleep=lambda _: None,
    )

    assert outcome.exit_code == 1
    assert outcome.report is not None and outcome.report.stopped == "보안 확인"
