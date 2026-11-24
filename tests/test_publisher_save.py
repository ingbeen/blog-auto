"""임시저장 흐름 — 패키지 검사 · 하루 상한 · 상태 · 실패 뒤 멈춤 (DESIGN §7.6 · §9, D65 · D103 · D105).

브라우저 쪽은 가짜 드라이버로 바꾼다 — 누르기 직전 기록 · 결과에 따른 DB 상태 · 남은 글을 멈추는지를 본다.
"""

import contextlib
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from blog_auto.agent.failures import FailureKind
from blog_auto.browser.chrome import PROFILE_LOCK_NAME, ChromeError
from blog_auto.clock import KST, iso
from blog_auto.config import BrowserConfig, Settings, load_settings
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
        created_at=iso(NOW),
    )


def _write_package(post_dir: Path, package: PostPackage, *, with_images: bool = True) -> None:
    (post_dir / "images").mkdir(parents=True)
    (post_dir / "post.json").write_text(package.model_dump_json(), encoding="utf-8")
    if with_images:
        for relative in package.images.values():
            (post_dir / relative).write_bytes(b"\x89PNG fake")


def _drafted_post(db: sqlite3.Connection, settings: Settings, name: str) -> tuple[Path, int]:
    """runs/ 안의 글 패키지와 DRAFTED posts 행."""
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


# ---------------------------------------------------------------- 결과에 따른 기록


def test_saved_post_records_the_click_and_status(settings: Settings, db: sqlite3.Connection) -> None:
    """저장되면 시도 기록에 누른 시각 · 저장 뒤 글 수가 남고 글은 SAVED 가 된다.

    Given: DRAFTED 글 하나, 누르고 확인까지 하는 드라이버
    When: 저장하면
    Then: 결과 SAVED, saves 한 행(SAVED · 누름 · 6), posts SAVED + 저장 시각
    """
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")

    report = _save(settings, db, [post_dir], FakeDriver([saved]))

    assert [outcome.result for outcome in report.outcomes] == ["SAVED"]
    assert _saves(db) == [("SAVED", None, 1, 6)]
    assert _post(db, post_id) == ("SAVED", None, iso(NOW))


def test_failure_after_input_marks_post_and_stops_the_rest(settings: Settings, db: sqlite3.Connection) -> None:
    """입력을 시작한 뒤 실패하면 그 글은 SAVE_FAILED, 남은 글은 시작하지 않는다 (D109).

    Given: DRAFTED 글 둘, 첫 글에서 입력 뒤 멈추는 드라이버
    When: 저장하면
    Then: 첫 글 FAILED · SAVE_FAILED(사유), 둘째 글 NOT_STARTED · DRAFTED 그대로, 드라이버는 한 번만 불림
    """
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
    """입력 전에 멈추면(로그인 화면 · 팝업) 글 상태는 그대로 — 에디터에 아무것도 남지 않았다.

    Given: DRAFTED 글 하나, 진입에서 auth 로 멈추는 드라이버
    When: 저장하면
    Then: FAILED · auth, saves 에 누른 기록 없음, posts DRAFTED
    """
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")

    report = _save(settings, db, [post_dir], FakeDriver([stopped(FailureKind.AUTH, input_started=False)]))

    assert [(outcome.result, outcome.failure) for outcome in report.outcomes] == [("FAILED", FailureKind.AUTH)]
    assert _saves(db) == [("FAILED", "auth", 0, None)]
    assert _post(db, post_id)[0] == "DRAFTED"


@pytest.mark.parametrize("blocks", [True, False], ids=["popup_stays", "other_stop"])
def test_stop_that_blocks_next_run_is_marked(settings: Settings, db: sqlite3.Connection, blocks: bool) -> None:
    """「취소」 뒤에도 남는 이어쓰기 팝업처럼 사람이 정리해야 다음 실행이 도는 멈춤만 표시된다 (알림의 「조치 필요」).

    Given: DRAFTED 글 하나, 진입에서 멈추는 드라이버 (다음 실행을 막는 멈춤 / 그 밖의 멈춤)
    When: 저장하면
    Then: 결과의 blocks_next_run 이 드라이버가 알린 그대로
    """
    post_dir, _ = _drafted_post(db, settings, "post-01-k1")
    driver = FakeDriver([stopped(FailureKind.OTHER, input_started=False, blocks_next_run=blocks)])

    report = _save(settings, db, [post_dir], driver)

    assert [outcome.blocks_next_run for outcome in report.outcomes] == [blocks]


@pytest.mark.parametrize("maybe_saved", [True, False], ids=["count_rose", "other_stop"])
def test_stop_after_the_count_rose_is_marked_but_recorded_as_failed(
    settings: Settings, db: sqlite3.Connection, maybe_saved: bool
) -> None:
    """글 수 +1 을 본 뒤 확인하다 멈춘 것은 결과에 「저장됐을 수 있음」으로 표시되고, 기록은 다른 실패와 같다.

    Given: DRAFTED 글 하나, 입력 뒤 멈추는 드라이버 (글 수 +1 을 본 뒤 / 그 밖의 멈춤)
    When: 저장하면
    Then: 결과의 maybe_saved 가 드라이버가 알린 그대로, 둘 다 saves FAILED · other · posts SAVE_FAILED
    """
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
    """이어쓰기 팝업은 누구 것이든 「취소」하고, 사람의 보관이면 저장 안 한 수정이 사라졌을 수 있다고 알린다 (D118).

    보관은 계정에 남아 다른 브라우저에서 글을 열었다 닫아도 뜬다 ([실측] 2026-11-20 10:44).

    Given: 이 프로그램의 앞선 시도 시각 · 사람의 시각 · 읽지 못한 시각
    When: 알림 문구를 만들면
    Then: 우리 것은 「앞선 저장 시도」, 사람 것 · 모르는 것은 「사람이 남긴 … 사라졌습니다」
    """
    note = resume_note(moment, ours=ours)

    assert note.startswith(expected)
    assert ("저장하지 않은 수정이 있었다면 사라졌습니다" in note) is not ours


@dataclass
class FakeQuitter:
    """켜 둔 전용 크롬 끄기 — closes 면 잠금을 지우고, 아니면 끄지 못했다고 실패한다."""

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
    """끄는 함수를 받았고(예약 실행) 전용 크롬이 켜져 있으면 끄고 저장한다 — 결과에 끈 사실이 남는다 (D119).

    Given: 잠긴 전용 프로필, 잠금을 지우는 가짜 끄기, 저장하는 드라이버
    When: 저장하면
    Then: 끄기 한 번, closed_chrome, 글 SAVED, run.jsonl 에 closed_running_chrome
    """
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
    """끄는 함수가 없으면(수동 실행) 켜져 있어도 끄지 않고, 잠금이 없으면 끄는 함수가 있어도 부르지 않는다.

    Given: ① 잠긴 프로필 + 끄는 함수 없음 ② 잠금 없음 + 가짜 끄기
    When: 저장하면
    Then: 끄지 않고 closed_chrome 은 False
    """
    post_dir, _ = _drafted_post(db, settings, "post-01-k1")
    lock = _lock_profile(settings) if locked else settings.browser.profile_dir / PROFILE_LOCK_NAME
    quitter = FakeQuitter(lock)

    report = _save(settings, db, [post_dir], FakeDriver([saved]), chrome_quitter=quitter if with_quitter else None)

    assert (report.closed_chrome, quitter.calls) == (False, 0)


def test_chrome_that_will_not_close_stops_saving(settings: Settings, db: sqlite3.Connection) -> None:
    """켜진 전용 크롬을 끄지 못하면 저장하지 않는다 — 글 하나에 속하지 않는 브라우저 실패로 남긴다.

    Given: 잠긴 프로필, 끄지 못하는 가짜 끄기, DRAFTED 글 하나
    When: 저장하면
    Then: report.error 에 「강제로 끄지 않았습니다」, 글은 NOT_STARTED, 드라이버는 열지 않음
    """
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
    """누른 뒤 죽어도 누른 기록은 남아 하루 상한에 센다 — 누르기 직전에 커밋하므로 (D103).

    Given: 누른 직후 모르는 예외로 죽는 드라이버
    When: 저장하면
    Then: FAILED · other, 오늘 누른 수 1, posts SAVE_FAILED (에디터에 글이 남았는지 모름)
    """
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")

    report = _save(settings, db, [post_dir], FakeDriver([click_then_crash]))

    assert report.outcomes[0].failure == FailureKind.OTHER
    assert count_clicks_since(db, MIDNIGHT) == 1
    assert _post(db, post_id)[0] == "SAVE_FAILED"


def test_declined_save_keeps_post_and_stops(settings: Settings, db: sqlite3.Connection) -> None:
    """사람이 누르지 않기로 하면(--confirm) 글은 그대로, 남은 글은 시작하지 않는다 (D105).

    Given: DRAFTED 글 둘, 첫 글에서 거절
    When: 저장하면
    Then: DECLINED · NOT_STARTED, saves 에 DECLINED 한 행, posts DRAFTED
    """
    first_dir, first = _drafted_post(db, settings, "post-01-k1")
    second_dir, _ = _drafted_post(db, settings, "post-02-k2")

    report = _save(settings, db, [first_dir, second_dir], FakeDriver([declined, saved]))

    assert [outcome.result for outcome in report.outcomes] == ["DECLINED", "NOT_STARTED"]
    assert _saves(db) == [("DECLINED", None, 0, None)]
    assert _post(db, first)[0] == "DRAFTED"


@dataclass
class AskingDriver:
    """이어쓰기 팝업 시각들을 우리 것인지 물어보고 기록한 뒤 저장한다."""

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
    """이어쓰기 팝업이 우리 것인지는 앞선 시도로만 판단한다 — 지금 시도의 시작 분은 우리 것이 아니다 (D107).

    Given: 09:00:10 ~ 09:01:40 에 끝난 앞선 시도, 10:00 에 시작하는 지금 저장
    When: 드라이버가 09:01 · 10:00 의 보관을 물으면
    Then: 09:01 만 우리 것
    """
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


# ---------------------------------------------------------------- 하루 상한


def _click_at(db: sqlite3.Connection, clicked_at: str) -> None:
    run_id = start_run(db, run_key=f"old-{clicked_at}", command="SAVE", trigger_type="MANUAL", started_at=clicked_at)
    save_id = start_save(db, run_id=run_id, post_id=None, post_dir="old", title="old", started_at=clicked_at)
    mark_clicked(db, save_id, clicked_at=clicked_at, draft_count_before=0)


def test_limit_already_reached_does_not_open_the_browser(write_config: WriteConfig, tmp_path: Path) -> None:
    """오늘 누른 수가 상한이면 크롬을 띄우지 않고 모든 글을 limit 로 남긴다 (D64).

    Given: 상한 1, 오늘 이미 1번 누름
    When: 글 하나를 저장하면
    Then: NOT_STARTED · limit, 드라이버를 열지 않음
    """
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
    """상한에 닿으면 그 뒤 글은 시작하지 않는다 — 어제 누른 것은 세지 않는다(경계).

    Given: 상한 1, 어제 23:59 에 1번 누름, 글 둘
    When: 저장하면
    Then: 첫 글 SAVED, 둘째 글 NOT_STARTED · limit, 드라이버는 한 번만 불림
    """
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
    """크롬을 띄우지 못하면(프로필 잠금 등) 모든 글이 그대로 남고 까닭이 보인다.

    Given: 띄울 때 ChromeError 를 내는 드라이버
    When: 글 하나를 저장하면
    Then: NOT_STARTED, 보고서 오류에 그 메시지
    """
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


# ---------------------------------------------------------------- 브라우저 전 검사


def test_package_in_runs_is_linked_to_its_post(settings: Settings, db: sqlite3.Connection) -> None:
    """runs/ 안의 패키지는 글 폴더로 posts 행을 찾는다.

    Given: DRAFTED 글의 패키지
    When: 읽으면
    Then: 그 글 번호, runs/ 기준 경로
    """
    post_dir, post_id = _drafted_post(db, settings, "post-01-k1")

    target = load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=db)

    assert (target.post_id, target.stored_dir, target.already_saved) == (
        post_id,
        "20261119-0900-aaaa/post-01-k1",
        False,
    )


def test_package_outside_runs_has_no_post(settings: Settings, db: sqlite3.Connection, tmp_path: Path) -> None:
    """runs/ 밖의 패키지(손으로 만든 시험 패키지)도 저장할 수 있다 — posts 는 건드리지 않는다 (D106).

    Given: runs/ 밖의 패키지
    When: 읽으면
    Then: 글 번호 없음, 절대 경로
    """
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
    ],
    ids=["missing_image_file", "image_block_without_png", "untested_shape", "empty_paragraph", "tag_with_space"],
)
def test_unsavable_package_is_refused_before_the_browser(
    settings: Settings, db: sqlite3.Connection, tmp_path: Path, package: PostPackage, with_images: bool, word: str
) -> None:
    """그림이 없거나 시험하지 않은 모양 · 빈 블록 · 태그 칸에 칠 수 없는 태그면 브라우저를 띄우기 전에 거부한다
    (사람이 고친 post.json, D137).

    Given: 그런 패키지
    When: 읽으면
    Then: TargetError — 무엇이 문제인지
    """
    post_dir = tmp_path / "pkg"
    _write_package(post_dir, package, with_images=with_images)

    with pytest.raises(TargetError, match=word):
        load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=db)


def test_broken_post_json_is_refused(settings: Settings, db: sqlite3.Connection, tmp_path: Path) -> None:
    """post.json 이 글 패키지 모양이 아니면 거부한다.

    Given: 제목이 없는 JSON
    When: 읽으면
    Then: TargetError(글 패키지 모양)
    """
    post_dir = tmp_path / "pkg"
    post_dir.mkdir()
    (post_dir / "post.json").write_text('{"blocks": []}', encoding="utf-8")

    with pytest.raises(TargetError, match="글 패키지 모양"):
        load_target(post_dir, runs_dir=settings.paths.runs_dir, connection=db)
