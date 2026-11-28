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


@pytest.mark.parametrize(
    "url",
    [
        "https://blog.naver.com/some_blog/100000000002",
        "https://m.blog.naver.com/some_blog/100000000002",
        "https://blog.naver.com/some_blog/100000000002?fromRss=true&trackingCode=rss",
        "https://blog.naver.com/PostView.naver?blogId=some_blog&logNo=100000000002",
        "  https://m.blog.naver.com/PostView.naver?blogId=some_blog&logNo=100000000002\n",
    ],
)
def test_post_url_forms_give_blog_id_and_log_no(url: str) -> None:
    ref = parse_post_url(url)

    assert (ref.blog_id, ref.log_no) == ("some_blog", "100000000002")


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/some_blog/100000000002",
        "https://blog.naver.com/some_blog",
        "https://blog.naver.com/some_blog/abc",
        "https://blog.naver.com/PostView.naver?blogId=some_blog",
        "",
    ],
)
def test_non_post_urls_are_rejected(url: str) -> None:
    with pytest.raises(ValueError, match="주소"):
        parse_post_url(url)


def test_url_file_skips_comments_blanks_and_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "urls.txt"
    path.write_text(
        "# 참고할 글\n\nhttps://blog.naver.com/a_blog/2\nhttps://m.blog.naver.com/a_blog/2\nhttps://blog.naver.com/a_blog/1\n",
        encoding="utf-8",
    )

    refs = read_url_file(path)

    assert [ref.log_no for ref in refs] == ["2", "1"]


def test_url_file_without_urls_is_rejected(tmp_path: Path) -> None:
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
    refs = parse_rss(RSS, "a_blog")

    assert [ref.log_no for ref in refs] == ["3", "2"]
    assert (refs[0].published_at, refs[0].category) == ("Sun, 23 Aug 2026 17:25:40 +0900", "여행")


def test_broken_rss_is_rejected() -> None:
    with pytest.raises(ValueError, match="XML"):
        parse_rss("<rss><channel>", "a_blog")


def test_sticker_link_data_becomes_editor_label() -> None:
    raw = {
        "classes": "se-component se-sticker se-l-default",
        "stickerData": '{"src" : "", "packCode" : "ogq_0123abc", "seq" : "7", "width" : "", "height" : ""}',
    }

    component = component_from_raw(raw)

    assert component.type == "sticker"
    assert component.sticker is not None and component.sticker.item == "ogq_0123abc-7"


@pytest.mark.parametrize("data", [None, "not json", '{"packCode": "a b", "seq": "1"}', '{"packCode": "p", "seq": ""}'])
def test_unreadable_sticker_keeps_type_without_identity(data: str | None) -> None:
    component = component_from_raw({"classes": "se-component se-sticker", "stickerData": data})

    assert (component.type, component.sticker) == ("sticker", None)


def test_unknown_component_is_other_with_classes() -> None:
    component = component_from_raw({"classes": "se-component se-somethingNew se-l-default"})

    assert (component.type, component.classes) == ("other", "se-component se-somethingNew se-l-default")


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


def test_zero_width_line_is_blank_and_image_only_line_is_not_a_line(extracted: dict[str, Any]) -> None:
    first = component_from_raw(extracted["components"][0])

    assert [line.text for line in first.lines][:2] == ["", "첫 줄은 짧게 씁니다"]
    assert len(first.lines) == 3
    assert first.lines[0].visual_lines == 0


def test_alignment_comes_from_the_class_suffix_and_long_line_wraps_on_mobile(extracted: dict[str, Any]) -> None:
    first = component_from_raw(extracted["components"][0])

    assert (first.lines[1].align, first.lines[1].visual_lines) == ("center", 1)
    assert first.lines[2].align is None
    assert first.lines[2].visual_lines >= 2


def test_caption_table_link_and_sticker(extracted: dict[str, Any]) -> None:
    components = [component_from_raw(raw) for raw in extracted["components"]]
    sticker, image, table, linked = components[1], components[3], components[4], components[5]

    assert sticker.sticker is not None and sticker.sticker.item == "ogq_0123abc-7"
    assert (image.caption, image.lines) == ("사진 설명 글자", [])
    assert [line.text for line in table.lines] == ["항목", "값", "가", "나"]
    assert (linked.links, linked.lines[0].align) == (["https://example.com/a"], "left")


def test_font_facts_are_read(extracted: dict[str, Any]) -> None:
    assert extracted["font"] == {"fontSize": "17px", "lineHeight": "30.6px", "paragraphWidth": 335}


def test_page_without_editor_body_reports_zero(browser: Browser) -> None:
    page = browser.new_page()
    try:
        page.set_content("<div id='postViewArea'><p>옛 에디터</p></div>")
        data = page.evaluate(EXTRACT_JS)
    finally:
        page.close()

    assert (data["containerCount"], data["components"]) == (0, [])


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
    directory = tmp_path / "samples"
    reader = FakeReader({"1": _raw(), "2": _raw()})
    waits: list[int] = []
    _extract(reader, _refs("1"), directory, tmp_path / "first", [])
    reader.read_order.clear()

    report = _extract(reader, _refs("1", "2"), directory, tmp_path, waits)

    assert (reader.read_order, report.existing, report.saved, waits) == (["2"], ["1"], ["2"], [])


def test_waits_only_between_visits(tmp_path: Path) -> None:
    reader = FakeReader({"1": _raw(), "2": _raw(), "3": _raw()})
    waits: list[int] = []

    report = _extract(reader, _refs("1", "2", "3"), tmp_path / "samples", tmp_path, waits)

    assert (len(waits), report.saved) == (2, ["1", "2", "3"])


def test_stop_leaves_remaining_posts_unread(tmp_path: Path) -> None:
    directory = tmp_path / "samples"
    reader = FakeReader({"1": _raw(), "2": ExtractStop("로그인 화면"), "3": _raw()})

    report = _extract(reader, _refs("1", "2", "3"), directory, tmp_path, [])

    assert (reader.read_order, report.saved, report.stopped) == (["1", "2"], ["1"], "로그인 화면")
    assert not sample_file(directory, "3").exists()
    assert reader.shots == [tmp_path / "runs" / "extract-run" / "last-screen.png"]


def test_page_without_editor_body_is_skipped_with_reason(tmp_path: Path) -> None:
    empty = RawPost(final_url="u", data={"containerCount": 0, "components": []}, container_html="")
    directory = tmp_path / "samples"
    reader = FakeReader({"1": empty, "2": _raw()})

    report = _extract(reader, _refs("1", "2"), directory, tmp_path, [])

    assert report.saved == ["2"]
    assert [log_no for log_no, _ in report.skipped] == ["1"]
    assert not sample_file(directory, "1").exists()


def test_saved_sample_keeps_lines_and_original_html(tmp_path: Path) -> None:
    directory = tmp_path / "samples"
    _extract(FakeReader({"1": _raw("안녕하세요")}), _refs("1"), directory, tmp_path, [])

    sample = read_sample(sample_file(directory, "1"))

    assert [(line.text, line.align) for line in sample.components[0].lines] == [("안녕하세요", "center")]
    assert (directory / "1.html").read_text(encoding="utf-8") == "<div>원문</div>"


@pytest.mark.parametrize("name", ["_template", "../up", "한글", ""])
def test_pack_name_must_be_ascii_folder(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="팩 이름"):
        pack_dir(tmp_path, name)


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
