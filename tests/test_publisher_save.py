import contextlib
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import pytest
from playwright.sync_api import Page

from blog_auto.agent.failures import FailureKind
from blog_auto.browser.chrome import PROFILE_LOCK_NAME, ChromeError
from blog_auto.clock import KST, iso
from blog_auto.config import BrowserConfig, Settings, TitleCardPalette, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.keywords import ensure_keyword
from blog_auto.db.posts import insert_post, update_post
from blog_auto.db.runs import start_run
from blog_auto.db.saves import count_clicks_since, mark_clicked, start_save
from blog_auto.models import HeadingBlock, ImageBlock, ParagraphBlock, PostPackage
from blog_auto.publisher.save import (
    ChromeQuitter,
    DriverResult,
    PostDriver,
    SaveReport,
    SaveStop,
    SaveTarget,
    TargetError,
    check_still_writing,
    entry_near,
    is_own_resume_note,
    list_entries,
    load_target,
    resume_note,
    save_posts,
)
from blog_auto.runlog import RunLog

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 11, 19, 10, 0, tzinfo=KST)
MIDNIGHT = "2026-11-19T00:00:00+09:00"
Behavior = Callable[[Callable[[int], None]], DriverResult]


def _settings(write_config: WriteConfig, tmp_path: Path, *, limit: int = 10) -> Settings:
    config_file = write_config(
        {
            'data_dir = "data"': f'data_dir = "{tmp_path / "data"}"',
            'db_file = "data/blog.db"': f'db_file = "{tmp_path / "data" / "blog.db"}"',
            'runs_dir = "runs"': f'runs_dir = "{tmp_path / "runs"}"',
            "daily_save_limit = 10": f"daily_save_limit = {limit}",
        }
    )
    return load_settings(config_file, tmp_path / ".env")


@pytest.fixture
def settings(write_config: WriteConfig, tmp_path: Path) -> Settings:
    return _settings(write_config, tmp_path)


@pytest.fixture
def db(settings: Settings) -> Iterator[sqlite3.Connection]:
    opened = connect(settings.paths.db_file)
    yield opened
    opened.close()


def _package(title: str, blocks: list[Any] | None = None, images: dict[str, str] | None = None) -> PostPackage:
    return PostPackage(
        title=title,
        title_candidates=[],
        thumbnail_lines=["가", "나"],
        tags=[],
        summary="s",
        blocks=blocks or [ParagraphBlock(type="paragraph", text="본문", align="left", source_ids=[], emphasis=[])],
        sources=[],
        keyword="k",
        format="policy",
        search_intent="의도",
        tone="default",
        variation={},
        images=images or {"title_card": "images/title-card.png"},
        title_card_palette=TitleCardPalette(background="#1F3A5F", accent="#F2C14E"),
        created_at=iso(NOW),
    )


def _write_package(post_dir: Path, package: PostPackage, *, with_images: bool = True) -> None:
    (post_dir / "images").mkdir(parents=True)
    (post_dir / "post.json").write_text(package.model_dump_json(), encoding="utf-8")
    if with_images:
        for relative in package.images.values():
            (post_dir / relative).write_bytes(b"\x89PNG fake")


def _drafted_post(db: sqlite3.Connection, settings: Settings, name: str) -> tuple[Path, int]:
    relative = f"20261119-0900-aaaa/{name}"
    post_dir = settings.paths.runs_dir / relative
    _write_package(post_dir, _package(f"제목 {name}"))
    keyword_id = ensure_keyword(db, keyword=f"키워드 {name}", topic="POLICY", now=iso(NOW))
    run_id = start_run(db, run_key=f"write-{name}", command="WRITE", trigger_type="MANUAL", started_at=iso(NOW))
    post_id = insert_post(
        db,
        run_id=run_id,
        keyword_id=keyword_id,
        fmt="policy",
        search_intent="의도",
        post_dir=relative,
        created_at=iso(NOW),
    )
    update_post(db, post_id, status="DRAFTED", title=f"제목 {name}")
    return post_dir, post_id


@dataclass
class FakeDriver:
    behaviors: list[Behavior]
    calls: list[str] = field(default_factory=list)

    def save(
        self,
        target: SaveTarget,
        *,
        shots_dir: Path,
        before_click: Callable[[int], None],
        confirm: Callable[[str], bool] | None,
        own_resume: Callable[[datetime], bool],
    ) -> DriverResult:
        self.calls.append(target.package.title)
        return self.behaviors.pop(0)(before_click)


def saved(before_click: Callable[[int], None]) -> DriverResult:
    before_click(5)
    return DriverResult(declined=False, draft_count_before=5, draft_count_after=6, notes=())


def stopped(
    kind: FailureKind, *, input_started: bool, blocks_next_run: bool = False, maybe_saved: bool = False
) -> Behavior:
    def run(before_click: Callable[[int], None]) -> DriverResult:
        raise SaveStop(
            kind, "멈춤", input_started=input_started, blocks_next_run=blocks_next_run, maybe_saved=maybe_saved
        )

    return run


def click_then_crash(before_click: Callable[[int], None]) -> DriverResult:
    before_click(5)
    raise RuntimeError("누른 뒤 죽음")


def declined(before_click: Callable[[int], None]) -> DriverResult:
    return DriverResult(declined=True, draft_count_before=None, draft_count_after=None, notes=())


@dataclass
class Opened:
    count: int = 0


def _save(
    settings: Settings,
    db: sqlite3.Connection,
    post_dirs: list[Path],
    driver: PostDriver,
    opened: Opened | None = None,
    chrome_quitter: ChromeQuitter | None = None,
) -> SaveReport:
    run_id = start_run(db, run_key="save-run", command="SAVE", trigger_type="MANUAL", started_at=iso(NOW))
    run_log = RunLog(settings.paths.runs_dir, "save-run", known_secrets=(), now=lambda: NOW)
    targets = [load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=db) for post_dir in post_dirs]
    counter = opened or Opened()

    def factory(_: Settings) -> contextlib.AbstractContextManager[PostDriver]:
        counter.count += 1
        return contextlib.nullcontext(driver)

    return save_posts(
        settings,
        db,
        run_id=run_id,
        run_log=run_log,
        targets=targets,
        confirm=None,
        driver_factory=factory,
        now=lambda: NOW,
        chrome_quitter=chrome_quitter,
    )


def _post(db: sqlite3.Connection, post_id: int) -> tuple[str, str | None, str | None]:
    row = db.execute("SELECT STATUS, STATUS_REASON, SAVED_AT FROM posts WHERE ID = ?", (post_id,)).fetchone()
    return row["STATUS"], row["STATUS_REASON"], row["SAVED_AT"]


def _saves(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    rows = db.execute("SELECT RESULT, FAILURE_KIND, CLICKED_AT IS NOT NULL, DRAFT_COUNT_AFTER FROM saves ORDER BY ID")
    return [tuple(row) for row in rows.fetchall()]


def test_saved_post_records_the_click_and_status(settings: Settings, db: sqlite3.Connection) -> None:
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")

    report = _save(settings, db, [post_dir], FakeDriver([saved]))

    assert [outcome.result for outcome in report.outcomes] == ["SAVED"]
    assert _saves(db) == [("SAVED", None, 1, 6)]
    assert _post(db, post_id) == ("SAVED", None, iso(NOW))


def test_failure_after_input_marks_post_and_stops_the_rest(settings: Settings, db: sqlite3.Connection) -> None:
    first_dir, first = _drafted_post(db, settings, "post-01-k1")
    second_dir, second = _drafted_post(db, settings, "post-02-k2")
    driver = FakeDriver([stopped(FailureKind.OTHER, input_started=True), saved])

    report = _save(settings, db, [first_dir, second_dir], driver)

    assert [(outcome.result, outcome.failure) for outcome in report.outcomes] == [
        ("FAILED", FailureKind.OTHER),
        ("NOT_STARTED", FailureKind.OTHER),
    ]
    assert driver.calls == ["제목 post-01-k1"]
    assert _post(db, first)[:2] == ("SAVE_FAILED", "멈춤")
    assert _post(db, second)[0] == "DRAFTED"


def test_failure_before_input_keeps_post_drafted(settings: Settings, db: sqlite3.Connection) -> None:
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")

    report = _save(settings, db, [post_dir], FakeDriver([stopped(FailureKind.AUTH, input_started=False)]))

    assert [(outcome.result, outcome.failure) for outcome in report.outcomes] == [("FAILED", FailureKind.AUTH)]
    assert _saves(db) == [("FAILED", "auth", 0, None)]
    assert _post(db, post_id)[0] == "DRAFTED"


@pytest.mark.parametrize("blocks", [True, False], ids=["popup_stays", "other_stop"])
def test_stop_that_blocks_next_run_is_marked(settings: Settings, db: sqlite3.Connection, blocks: bool) -> None:
    post_dir, _ = _drafted_post(db, settings, "post-01-k1")
    driver = FakeDriver([stopped(FailureKind.OTHER, input_started=False, blocks_next_run=blocks)])

    report = _save(settings, db, [post_dir], driver)

    assert [outcome.blocks_next_run for outcome in report.outcomes] == [blocks]


@pytest.mark.parametrize("maybe_saved", [True, False], ids=["count_rose", "other_stop"])
def test_stop_after_the_count_rose_is_marked_but_recorded_as_failed(
    settings: Settings, db: sqlite3.Connection, maybe_saved: bool
) -> None:
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")
    driver = FakeDriver([stopped(FailureKind.OTHER, input_started=True, maybe_saved=maybe_saved)])

    report = _save(settings, db, [post_dir], driver)

    assert [outcome.maybe_saved for outcome in report.outcomes] == [maybe_saved]
    assert _saves(db) == [("FAILED", "other", 0, None)]
    assert _post(db, post_id)[0] == "SAVE_FAILED"


@pytest.mark.parametrize(
    ("moment", "ours", "expected"),
    [
        (
            datetime(2026, 11, 20, 10, 58, tzinfo=KST),
            True,
            "앞선 저장 시도(11-20 10:58)가 남긴 이어쓰기 보관을 「취소」",
        ),
        (datetime(2026, 11, 20, 10, 44, tzinfo=KST), False, "사람이 남긴 이어쓰기 보관(11-20 10:44)을 「취소」"),
        (None, False, "사람이 남긴 이어쓰기 보관(시각을 읽지 못함)을 「취소」"),
    ],
    ids=["ours", "human", "unreadable_time"],
)
def test_resume_note_tells_whose_draft_was_cancelled(moment: datetime | None, ours: bool, expected: str) -> None:
    note = resume_note(moment, ours=ours)

    assert note.startswith(expected)
    assert ("저장하지 않은 수정이 있었다면 사라졌습니다" in note) is not ours


@pytest.mark.parametrize(
    ("note", "own"),
    [
        (resume_note(datetime(2026, 11, 20, 10, 58, tzinfo=KST), ours=True), True),
        (resume_note(None, ours=True), True),
        (resume_note(datetime(2026, 11, 20, 10, 44, tzinfo=KST), ours=False), False),
        ("블록 7: 스티커 cafe_001-3 를 패널에서 찾지 못해 뺐습니다", False),
    ],
    ids=["ours", "ours_unreadable_time", "human", "sticker"],
)
def test_only_the_note_about_an_earlier_save_attempt_of_this_program_is_told_apart(note: str, own: bool) -> None:
    assert is_own_resume_note(note) is own


@dataclass
class FakeQuitter:
    lock: Path
    closes: bool = True
    calls: int = 0

    def __call__(self, config: BrowserConfig) -> int:
        self.calls += 1
        if not self.closes:
            raise ChromeError("켜져 있던 전용 크롬이 닫히지 않았습니다 — 강제로 끄지 않았습니다")
        self.lock.unlink()
        return 4321


def _lock_profile(settings: Settings) -> Path:
    settings.browser.profile_dir.mkdir(parents=True, exist_ok=True)
    lock = settings.browser.profile_dir / PROFILE_LOCK_NAME
    lock.symlink_to("host.local-4321")
    return lock


def test_running_chrome_is_quit_before_saving_when_asked(settings: Settings, db: sqlite3.Connection) -> None:
    post_dir, _ = _drafted_post(db, settings, "post-01-k1")
    quitter = FakeQuitter(_lock_profile(settings))

    report = _save(settings, db, [post_dir], FakeDriver([saved]), chrome_quitter=quitter)

    assert quitter.calls == 1
    assert report.closed_chrome is True
    assert [outcome.result for outcome in report.outcomes] == ["SAVED"]
    events = (settings.paths.runs_dir / "save-run" / "run.jsonl").read_text(encoding="utf-8")
    assert '"closed_running_chrome"' in events


@pytest.mark.parametrize(("locked", "with_quitter"), [(True, False), (False, True)], ids=["manual", "not_running"])
def test_chrome_is_left_alone_without_a_quitter_or_a_lock(
    settings: Settings, db: sqlite3.Connection, locked: bool, with_quitter: bool
) -> None:
    post_dir, _ = _drafted_post(db, settings, "post-01-k1")
    lock = _lock_profile(settings) if locked else settings.browser.profile_dir / PROFILE_LOCK_NAME
    quitter = FakeQuitter(lock)

    report = _save(settings, db, [post_dir], FakeDriver([saved]), chrome_quitter=quitter if with_quitter else None)

    assert (report.closed_chrome, quitter.calls) == (False, 0)


def test_chrome_that_will_not_close_stops_saving(settings: Settings, db: sqlite3.Connection) -> None:
    post_dir, _ = _drafted_post(db, settings, "post-01-k1")
    opened = Opened()

    report = _save(
        settings,
        db,
        [post_dir],
        FakeDriver([saved]),
        opened=opened,
        chrome_quitter=FakeQuitter(_lock_profile(settings), closes=False),
    )

    assert report.error is not None and "강제로 끄지 않았습니다" in report.error
    assert [outcome.result for outcome in report.outcomes] == ["NOT_STARTED"]
    assert opened.count == 0
    assert report.closed_chrome is False


def test_click_then_crash_still_counts_toward_the_limit(settings: Settings, db: sqlite3.Connection) -> None:
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")

    report = _save(settings, db, [post_dir], FakeDriver([click_then_crash]))

    assert report.outcomes[0].failure == FailureKind.OTHER
    assert count_clicks_since(db, MIDNIGHT) == 1
    assert _post(db, post_id)[0] == "SAVE_FAILED"


def test_declined_save_keeps_post_and_stops(settings: Settings, db: sqlite3.Connection) -> None:
    first_dir, first = _drafted_post(db, settings, "post-01-k1")
    second_dir, _ = _drafted_post(db, settings, "post-02-k2")

    report = _save(settings, db, [first_dir, second_dir], FakeDriver([declined, saved]))

    assert [outcome.result for outcome in report.outcomes] == ["DECLINED", "NOT_STARTED"]
    assert _saves(db) == [("DECLINED", None, 0, None)]
    assert _post(db, first)[0] == "DRAFTED"


@dataclass
class AskingDriver:
    moments: list[datetime]
    answers: list[bool] = field(default_factory=list)

    def save(
        self,
        target: SaveTarget,
        *,
        shots_dir: Path,
        before_click: Callable[[int], None],
        confirm: Callable[[str], bool] | None,
        own_resume: Callable[[datetime], bool],
    ) -> DriverResult:
        self.answers = [own_resume(moment) for moment in self.moments]
        return saved(before_click)


def test_driver_asks_about_earlier_attempts_only(settings: Settings, db: sqlite3.Connection) -> None:
    post_dir, _ = _drafted_post(db, settings, "post-01-k1")
    run_id = start_run(
        db, run_key="earlier", command="SAVE", trigger_type="MANUAL", started_at="2026-11-19T09:00:00+09:00"
    )
    earlier = start_save(
        db, run_id=run_id, post_id=None, post_dir="p", title="t", started_at="2026-11-19T09:00:10+09:00"
    )
    db.execute("UPDATE saves SET FINISHED_AT = '2026-11-19T09:01:40+09:00', RESULT = 'FAILED' WHERE ID = ?", (earlier,))
    driver = AskingDriver([datetime(2026, 11, 19, 9, 1, tzinfo=KST), datetime(2026, 11, 19, 10, 0, tzinfo=KST)])

    _save(settings, db, [post_dir], driver)

    assert driver.answers == [True, False]


def _click_at(db: sqlite3.Connection, clicked_at: str) -> None:
    run_id = start_run(db, run_key=f"old-{clicked_at}", command="SAVE", trigger_type="MANUAL", started_at=clicked_at)
    save_id = start_save(db, run_id=run_id, post_id=None, post_dir="old", title="old", started_at=clicked_at)
    mark_clicked(db, save_id, clicked_at=clicked_at, draft_count_before=0)


def test_limit_already_reached_does_not_open_the_browser(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, limit=1)
    db = connect(settings.paths.db_file)
    post_dir, _ = _drafted_post(db, settings, "post-01-k1")
    _click_at(db, "2026-11-19T08:00:00+09:00")
    opened = Opened()

    report = _save(settings, db, [post_dir], FakeDriver([saved]), opened)
    db.close()

    assert [(outcome.result, outcome.failure) for outcome in report.outcomes] == [("NOT_STARTED", FailureKind.LIMIT)]
    assert opened.count == 0


def test_limit_reached_mid_run_stops_the_rest(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, limit=1)
    db = connect(settings.paths.db_file)
    first_dir, _ = _drafted_post(db, settings, "post-01-k1")
    second_dir, _ = _drafted_post(db, settings, "post-02-k2")
    _click_at(db, "2026-11-18T23:59:59+09:00")
    driver = FakeDriver([saved, saved])

    report = _save(settings, db, [first_dir, second_dir], driver)
    db.close()

    assert [(outcome.result, outcome.failure) for outcome in report.outcomes] == [
        ("SAVED", None),
        ("NOT_STARTED", FailureKind.LIMIT),
    ]
    assert len(driver.calls) == 1


def test_browser_failure_leaves_every_post_not_started(settings: Settings, db: sqlite3.Connection) -> None:
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")
    run_id = start_run(db, run_key="save-run", command="SAVE", trigger_type="MANUAL", started_at=iso(NOW))
    run_log = RunLog(settings.paths.runs_dir, "save-run", known_secrets=(), now=lambda: NOW)
    target = load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=db)

    def broken(_: Settings) -> contextlib.AbstractContextManager[PostDriver]:
        raise ChromeError("전용 프로필을 쓰는 크롬이 이미 열려 있습니다")

    report = save_posts(
        settings,
        db,
        run_id=run_id,
        run_log=run_log,
        targets=[target],
        confirm=None,
        driver_factory=broken,
        now=lambda: NOW,
    )

    assert [outcome.result for outcome in report.outcomes] == ["NOT_STARTED"]
    assert report.error == "전용 프로필을 쓰는 크롬이 이미 열려 있습니다"
    assert _post(db, post_id)[0] == "DRAFTED"


def test_package_in_runs_is_linked_to_its_post(settings: Settings, db: sqlite3.Connection) -> None:
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")

    target = load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=db)

    assert (target.post_id, target.stored_dir, target.already_saved) == (
        post_id,
        "20261119-0900-aaaa/post-01-k1",
        False,
    )


def test_package_outside_runs_has_no_post(settings: Settings, db: sqlite3.Connection, tmp_path: Path) -> None:
    post_dir = tmp_path / "elsewhere" / "p12-package"
    _write_package(post_dir, _package("[테스트] 시험 패키지"))

    target = load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=db)

    assert target.post_id is None
    assert target.stored_dir == str(post_dir.resolve())


@pytest.mark.parametrize(
    ("package", "with_images", "word"),
    [
        (_package("t"), False, "그림 파일이 없습니다"),
        (
            _package(
                "t",
                [
                    ParagraphBlock(type="paragraph", text="앞", align="left", source_ids=[], emphasis=[]),
                    ImageBlock(type="image", kind="illustration", spec="s", alt="a", caption=None),
                ],
            ),
            True,
            "그림이 없습니다",
        ),
        (_package("t", [HeadingBlock(type="heading", text="소제목")]), True, "첫 블록은 문단"),
        (
            _package("t", [ParagraphBlock(type="paragraph", text=" ", align="left", source_ids=[], emphasis=[])]),
            True,
            "글자가 없습니다",
        ),
        (
            _package(
                "t", [ParagraphBlock(type="paragraph", text="문단", align="left", source_ids=[], emphasis=[])]
            ).model_copy(update={"tags": ["정기 신청"]}),
            True,
            "태그",
        ),
        (
            _package(
                "t", [ParagraphBlock(type="paragraph", text="문단", align="left", source_ids=[], emphasis=[])]
            ).model_copy(update={"theme": "공연 · 전시"}),
            True,
            "글 주제",
        ),
    ],
    ids=[
        "missing_image_file",
        "image_block_without_png",
        "untested_shape",
        "empty_paragraph",
        "tag_with_space",
        "theme_not_a_naver_label",
    ],
)
def test_unsavable_package_is_refused_before_the_browser(
    settings: Settings, db: sqlite3.Connection, tmp_path: Path, package: PostPackage, with_images: bool, word: str
) -> None:
    post_dir = tmp_path / "pkg"
    _write_package(post_dir, package, with_images=with_images)

    with pytest.raises(TargetError, match=word):
        load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=db)


def test_broken_post_json_is_refused(settings: Settings, db: sqlite3.Connection, tmp_path: Path) -> None:
    post_dir = tmp_path / "pkg"
    post_dir.mkdir()
    (post_dir / "post.json").write_text('{"blocks": []}', encoding="utf-8")

    with pytest.raises(TargetError, match="글 패키지 모양"):
        load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=db)


@dataclass
class AddressPage:
    url: str


def test_still_on_the_editor_after_save_passes_even_with_a_category_number() -> None:
    page = AddressPage("https://blog.naver.com/myblog/postwrite?categoryNo=8")

    check_still_writing(cast(Page, page), "myblog")


@pytest.mark.parametrize(
    "url",
    ["https://blog.naver.com/myblog/100000000001", "https://blog.naver.com/other/postwrite"],
    ids=["published_post", "another_blog_editor"],
)
def test_leaving_the_editor_after_save_stops_everything_as_possibly_published(url: str) -> None:
    with pytest.raises(SaveStop, match="발행됐을 수 있습니다") as caught:
        check_still_writing(cast(Page, AddressPage(url)), "myblog")

    assert caught.value.kind is FailureKind.AUTH
    assert caught.value.input_started


@pytest.mark.parametrize(
    ("stamp", "near"),
    [
        ("2026.11.25 10:00", True),
        ("2026.11.25 10:01", True),
        ("2026.11.25 10:02", False),
        ("2026.11.25 09:59", False),
        ("2026.11.24 10:00", False),
    ],
    ids=["clicked_minute", "next_minute", "two_minutes_later", "minute_before", "same_time_yesterday"],
)
def test_only_the_clicked_or_next_minute_counts_as_this_save(stamp: str, near: bool) -> None:
    clicked_at = datetime(2026, 11, 25, 10, 0, 59, tzinfo=KST)

    assert entry_near([f"연말정산 정리 {stamp}"], "연말정산 정리", clicked_at) is near


DRAFT_LIST_SNAPSHOT = "\n".join(
    [
        r'- button "청년 \"월세\" 지원 2026.11.25 10:00"',
        r'- button "경로 C:\\자료 정리 2026.11.25 10:00"',
        r'- button "따옴표 \\\" 섞임 2026.11.25 10:00"',
        r'- button "연말정산 정리 2026.11.25 10:00"',
    ]
)


@dataclass
class SnapshotPage:
    snapshot: str

    def locator(self, selector: str) -> "SnapshotPage":
        return self

    def aria_snapshot(self) -> str:
        return self.snapshot


@pytest.mark.parametrize(
    "title",
    ['청년 "월세" 지원', "경로 C:\\자료 정리", '따옴표 \\" 섞임', "연말정산 정리"],
    ids=["double_quotes", "backslash", "backslash_then_quote", "plain"],
)
def test_title_with_quotes_or_backslashes_is_confirmed_in_the_draft_list(title: str) -> None:
    page = SnapshotPage(DRAFT_LIST_SNAPSHOT)

    entries = list_entries(cast(Page, page), title)

    assert entries == [f"{title} 2026.11.25 10:00"]
    assert entry_near(entries, title, datetime(2026, 11, 25, 10, 0, 30, tzinfo=KST))


def test_unreadable_entry_time_is_not_this_save() -> None:
    clicked_at = datetime(2026, 11, 25, 10, 0, tzinfo=KST)

    assert not entry_near(["연말정산 정리 작성중", "다른 제목 2026.11.25 10:00"], "연말정산 정리", clicked_at)
