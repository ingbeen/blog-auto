import contextlib
import random
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pydantic import BaseModel

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.commenter.command import comment_exit_code
from blog_auto.commenter.flow import (
    BuddyResult,
    BuddyState,
    Commenter,
    CommentReport,
    CommentStop,
    CommentsView,
    LikeView,
    Posted,
    PostView,
    run_comments,
    visit_cap,
)
from blog_auto.commenter.theme import ThemePost
from blog_auto.config import Settings, StepConfig, load_settings
from blog_auto.db import comments as comment_db
from blog_auto.db.connection import connect
from blog_auto.db.runs import start_run
from blog_auto.models import CommentDraft, ThemeCommentDraft
from blog_auto.runlog import RunLog

WriteConfig = Callable[[dict[str, str]], Path]
Key = tuple[str, str]
NOW = datetime(2026, 11, 26, 0, 50, tzinfo=KST)
OWNER = "me_blog"
BODY = "창가 쪽 개별룸으로 안내해 주셔서 유모차도 방 안에 둘 수 있었어요. " * 20
STATES_AFTER_THE_LAST_NEXT: tuple[BuddyState, ...] = ("REQUESTED", "SPAM_BLOCKED")


@dataclass
class FakePost:
    readable: bool = True
    like: LikeView = "off"
    comment_box_found: bool = True
    mine: bool = False
    stop_on_open: bool = False
    fail_on_open: bool = False
    fail_before_click: bool = False
    stop_after_click: bool = False
    fail_after_click: bool = False
    interrupt_after_click: bool = False
    fail_after_posted: bool = False
    stop_after_posted: bool = False
    body: str | None = None
    comment_count: int | None = 0
    buddy_label: str | None = "이웃추가"
    buddy: BuddyState = "REQUESTED"
    buddy_error: Exception | None = None


@dataclass
class FakeDriver:
    posts: dict[Key, FakePost] = field(default_factory=dict)
    latest: dict[str, str] = field(default_factory=dict)
    pages: list[list[ThemePost]] = field(default_factory=list)
    theme_error: Exception | None = None
    theme_asked: list[int] = field(default_factory=list)
    opened: list[Key] = field(default_factory=list)
    dwelled: list[float] = field(default_factory=list)
    posted: list[str] = field(default_factory=list)
    current: FakePost = field(default_factory=FakePost)
    commenters: list[Commenter] = field(default_factory=list)
    commenters_error: Exception | None = None
    asked: list[tuple[str, datetime]] = field(default_factory=list)
    looked_up: list[str] = field(default_factory=list)
    requested: list[str] = field(default_factory=list)

    def recent_commenters(self, blog_id: str, since: datetime) -> list[Commenter]:
        self.asked.append((blog_id, since))
        if self.commenters_error is not None:
            raise self.commenters_error
        return self.commenters

    def theme_posts(self, page: int) -> list[ThemePost]:
        self.theme_asked.append(page)
        if self.theme_error is not None:
            raise self.theme_error
        return self.pages[page - 1] if page <= len(self.pages) else []

    def latest_log_no(self, blog_id: str) -> str | None:
        self.looked_up.append(blog_id)
        return self.latest.get(blog_id)

    def open_post(self, blog_id: str, log_no: str, *, shots_dir: Path) -> PostView:
        self.opened.append((blog_id, log_no))
        self.current = self.posts.get((blog_id, log_no), FakePost())
        if self.current.stop_on_open:
            raise CommentStop(FailureKind.AUTH, "로그인 화면으로 넘어갔습니다")
        if self.current.fail_on_open:
            raise RuntimeError("화면이 바뀌었습니다")
        body = BODY if self.current.body is None else self.current.body
        return PostView(
            title=f"{blog_id} 글",
            body=body,
            readable=self.current.readable,
            like=self.current.like,
            comment_count=self.current.comment_count,
            buddy_label=self.current.buddy_label,
        )

    def dwell(self, seconds: float) -> None:
        self.dwelled.append(seconds)

    def open_comments(self) -> CommentsView:
        if not self.current.comment_box_found:
            raise RuntimeError("댓글 쓰기 칸을 찾지 못했습니다")
        return CommentsView(mine=self.current.mine)

    def post_comment(
        self,
        text: str,
        *,
        shots_dir: Path,
        before_click: Callable[[], None],
        after_posted: Callable[[], None],
    ) -> Posted:
        if self.current.fail_before_click:
            raise RuntimeError("「등록」을 누르지 않았습니다 — 입력칸 글자가 댓글과 다릅니다")
        before_click()
        self.posted.append(text)
        if self.current.stop_after_click:
            raise CommentStop(FailureKind.AUTH, "캡차가 떴습니다")
        if self.current.interrupt_after_click:
            raise KeyboardInterrupt
        if self.current.fail_after_click:
            raise RuntimeError("「등록」 뒤 내 댓글이 보이지 않았습니다 — 등록됐을 수 있습니다")
        after_posted()
        if self.current.stop_after_posted:
            raise CommentStop(FailureKind.AUTH, "가드가 누르지 않았습니다 — 이미 눌린 공감입니다")
        if self.current.fail_after_posted:
            raise RuntimeError("공감 버튼을 기다리다 시간이 다 됐습니다")
        return Posted(liked=True)

    def request_buddy(
        self,
        message: str,
        *,
        shots_dir: Path,
        before_click: Callable[[], None],
    ) -> BuddyResult:
        self.requested.append(message)
        if self.current.buddy_error is not None:
            raise self.current.buddy_error
        if self.current.buddy not in STATES_AFTER_THE_LAST_NEXT:
            return BuddyResult(self.current.buddy, f"{self.current.buddy} 꼴")
        before_click()
        return BuddyResult(self.current.buddy)


def _message(number: int) -> str:
    return f"{number}번째 창가 룸 글 잘 봤어요 우리 서로이웃 해요"


def _good(number: int) -> str:
    return (
        f"{number}번째로 읽은 글인데 창가 룸이라니 아기 동반으로 가기 편하겠어요."
        " 방 번호만 알려 주면 된다는 점도 센스 있네요."
    )


@dataclass
class FakeCaller:
    answers: list[CommentDraft | AgentStepError] = field(default_factory=list)
    prompts: list[str] = field(default_factory=list)

    def call[T: BaseModel](
        self,
        step_name: str,
        step: StepConfig,
        prompt: str,
        output_model: type[T],
        *,
        raw_dir: Path,
        post_id: int | None = None,
        images: Sequence[Path] = (),
    ) -> tuple[T, str]:
        self.prompts.append(prompt)
        number = len(self.prompts)
        answer = self.answers.pop(0) if self.answers else CommentDraft(comment=_good(number), skip_reason=None)
        if isinstance(answer, AgentStepError):
            raise answer
        fields = answer.model_dump()
        if output_model is ThemeCommentDraft:
            fields.setdefault("buddy_message", None if answer.comment is None else _message(number))
        else:
            assert output_model is CommentDraft and not isinstance(answer, ThemeCommentDraft)
        return output_model.model_validate(fields), "session"


@dataclass
class World:
    settings: Settings
    connection: sqlite3.Connection
    run_log: RunLog
    run_id: int
    driver: FakeDriver = field(default_factory=FakeDriver)
    caller: FakeCaller = field(default_factory=FakeCaller)
    slept: list[float] = field(default_factory=list)
    launches: int = 0

    def theme(self, *keys: Key, page: int = 1, comment_count: int = 0) -> None:
        while len(self.driver.pages) < page:
            self.driver.pages.append([])
        listed = [ThemePost(blog_id, log_no, comment_count, True, True) for blog_id, log_no in keys]
        self.driver.pages[page - 1] += listed

    def reply_to(self, *blog_ids: str) -> None:
        for number, blog_id in enumerate(blog_ids, start=1):
            self.driver.commenters.append(Commenter(blog_id, NOW - timedelta(hours=number)))
            self.driver.latest[blog_id] = str(100 + number)

    def run(
        self,
        *,
        run_limit: int | None = None,
        deadline: datetime | None = None,
        now: Callable[[], datetime] = lambda: NOW,
    ) -> CommentReport:
        return run_comments(
            self.settings,
            self.connection,
            run_id=self.run_id,
            run_log=self.run_log,
            caller=self.caller,
            driver_factory=self._launch,
            run_limit=run_limit,
            deadline=deadline,
            now=now,
            rng=random.Random(7),
            sleep=self.slept.append,
        )

    def after_first_comment(self, moment: datetime) -> Callable[[], datetime]:
        return lambda: NOW if not self.driver.posted else moment

    def _launch(self, _settings: Settings) -> contextlib.AbstractContextManager[FakeDriver]:
        self.launches += 1
        return contextlib.nullcontext(self.driver)

    def rows(self) -> list[tuple[str, str | None, str | None, str | None]]:
        rows = self.connection.execute("SELECT BLOG_ID, LOG_NO, RESULT, CLICKED_AT FROM comments ORDER BY ID")
        return [tuple(row) for row in rows]

    def gaps(self) -> list[float]:
        return [seconds for seconds in self.slept if seconds >= self.settings.comment.gap_seconds_min]


@contextlib.contextmanager
def _world(write_config: WriteConfig, tmp_path: Path, **config: str) -> Iterator[World]:
    replacements = {'blog_id = ""': f'blog_id = "{OWNER}"'}
    chosen = {"theme_pages_max": "3"} | config
    replacements |= {
        f"\n{key} = {default}": f"\n{key} = {value}" for key, (default, value) in _defaults(chosen).items()
    }
    settings = load_settings(write_config(replacements), tmp_path / ".env")
    connection = connect(tmp_path / "blog.db")
    run_id = start_run(connection, run_key="r1", command="COMMENT", trigger_type="MANUAL", started_at=NOW.isoformat())
    run_log = RunLog(tmp_path / "runs", "r1", known_secrets=(), now=lambda: NOW)
    try:
        yield World(settings, connection, run_log, run_id)
    finally:
        connection.close()


def _defaults(config: dict[str, str]) -> dict[str, tuple[str, str]]:
    defaults = {
        "reply_visit_days": "7",
        "theme_pages_max": "0",
        "buddy_daily_limit": "10",
        "daily_limit": "10",
        "visits_extra_min": "10",
        "visits_extra_ratio": "0.4",
        "existing_comments_below": "100",
        "body_chars_min": "200",
    }
    return {key: (defaults[key], value) for key, value in config.items()}


@pytest.fixture
def world(write_config: WriteConfig, tmp_path: Path) -> Iterator[World]:
    with _world(write_config, tmp_path) as opened:
        yield opened


def _clicked(world: World, blog_id: str, log_no: str, clicked_at: str) -> None:
    earlier = comment_db.start_comment(
        world.connection,
        run_id=world.run_id,
        target_line="x",
        blog_id=blog_id,
        log_no=log_no,
        started_at="t",
        source="THEME",
    )
    comment_db.mark_clicked(world.connection, earlier, clicked_at=clicked_at, comment="앞서 단 댓글")


def _theme_posts(world: World, *posts: FakePost) -> list[Key]:
    keys = [(f"blog{index}", "1") for index in range(len(posts))]
    for key, post in zip(keys, posts, strict=True):
        world.driver.posts[key] = post
    world.theme(*keys)
    return keys


def test_theme_post_comment_is_recorded_liked_and_marked_as_a_theme_visit(world: World) -> None:
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["COMMENTED", "COMMENTED"]
    assert all(outcome.liked for outcome in report.outcomes)
    assert [(blog, log, result) for blog, log, result, _ in world.rows()] == [
        ("a_blog", "1", "COMMENTED"),
        ("b_blog", "2", "COMMENTED"),
    ]
    assert all(clicked is not None for *_, clicked in world.rows())
    sources = world.connection.execute("SELECT DISTINCT SOURCE FROM comments").fetchall()
    assert [tuple(row) for row in sources] == [("THEME",)]


def test_blog_listed_twice_on_the_theme_page_is_visited_once(world: World) -> None:
    world.theme(("same", "1"), ("other", "5"), ("same", "2"))

    world.run()

    assert world.driver.opened == [("same", "1"), ("other", "5")]


def test_blog_whose_theme_post_was_skipped_is_not_tried_again_in_the_same_run(world: World) -> None:
    world.driver.posts[("same", "1")] = FakePost(like="on")
    world.theme(("same", "1"), ("same", "2"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED"]
    assert world.driver.opened == [("same", "1")]


def test_blog_met_before_through_any_clicked_comment_is_not_visited_from_the_theme_page(world: World) -> None:
    _clicked(world, "old_friend", "9", "2026-11-01T10:00:00+09:00")
    world.theme(("old_friend", "12"), ("a_blog", "1"))

    world.run()

    assert world.driver.opened == [("a_blog", "1")]


def test_theme_posts_that_are_mine_closed_or_crowded_in_the_list_are_never_opened(world: World) -> None:
    world.driver.pages = [
        [
            ThemePost(OWNER, "1", 0, True, True),
            ThemePost("closed", "1", 0, False, True),
            ThemePost("no_like", "1", 0, True, False),
            ThemePost("crowded", "1", world.settings.comment.existing_comments_below, True, True),
            ThemePost("a_blog", "1", 0, True, True),
        ]
    ]

    world.run()

    assert world.driver.opened == [("a_blog", "1")]


@pytest.mark.parametrize(
    ("post", "reason"),
    [
        (FakePost(like="none"), "공감"),
        (FakePost(like="on"), "이미 공감"),
        (FakePost(mine=True), "이미 내 댓글"),
    ],
    ids=["no_like_button", "already_liked", "mine_already"],
)
def test_posts_that_cannot_take_a_comment_are_skipped_without_posting(
    world: World, post: FakePost, reason: str
) -> None:
    world.driver.posts[("a_blog", "1")] = post
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert reason in (report.outcomes[0].reason or "")
    assert world.driver.posted == []


@pytest.mark.parametrize(
    "post",
    [FakePost(readable=False), FakePost(like="unknown"), FakePost(comment_box_found=False)],
    ids=["unreadable_body", "unknown_like_state", "comment_box_not_found"],
)
def test_unclear_page_states_fail_so_two_in_a_row_stop_the_run(world: World, post: FakePost) -> None:
    for blog_id in ("a_blog", "b_blog"):
        world.driver.posts[(blog_id, "1")] = post
    world.theme(("a_blog", "1"), ("b_blog", "1"), ("c_blog", "1"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "FAILED"]
    assert world.driver.posted == []
    assert ("c_blog", "1") not in world.driver.opened


def test_failure_after_clicking_still_counts_the_blog_as_commented(world: World) -> None:
    world.driver.posts[("same", "1")] = FakePost(fail_after_click=True)
    world.theme(("same", "1"), ("same", "2"), ("other", "3"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "COMMENTED"]
    assert world.driver.opened == [("same", "1"), ("other", "3")]


def test_comment_posted_in_this_run_reaches_the_next_prompt_once(world: World) -> None:
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    world.run()

    assert world.caller.prompts[1].count(_good(1)) == 1


def test_post_without_a_like_button_costs_no_ai_call(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(like="none")
    world.theme(("a_blog", "1"))

    world.run()

    assert world.caller.prompts == []


def test_post_whose_comment_box_is_not_ready_fails_without_an_ai_call(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(comment_box_found=False)
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "FAILED"
    assert world.caller.prompts == []


def test_posts_without_body_text_are_skipped_without_an_ai_call_so_three_in_a_row_stop_the_run(world: World) -> None:
    keys = _theme_posts(world, *(FakePost(body=" \n ") for _ in range(4)))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "SKIPPED", "SKIPPED"]
    assert report.stopped is not None and "같은 사유(본문 짧음)" in report.stopped
    assert world.caller.prompts == []
    assert keys[3] not in world.driver.opened


@pytest.mark.parametrize(("chars", "result"), [(9, "SKIPPED"), (10, "COMMENTED")], ids=["one_short", "at_the_setting"])
def test_post_is_commented_only_from_the_minimum_body_chars_with_hashtag_lines_not_counted(
    write_config: WriteConfig, tmp_path: Path, chars: int, result: str
) -> None:
    with _world(write_config, tmp_path, body_chars_min="10") as world:
        world.driver.posts[("a_blog", "1")] = FakePost(body="가 " * chars + "\n#해시태그 #많이 #달린 #글")
        world.theme(("a_blog", "1"))

        report = world.run()

        assert report.outcomes[0].result == result
        assert len(world.caller.prompts) == (1 if result == "COMMENTED" else 0)


@pytest.mark.parametrize(
    ("like", "reason"), [("on", "이미 공감한"), ("none", "공감 버튼이 없는")], ids=["already_liked", "no_like_button"]
)
def test_like_state_skip_reason_comes_before_the_missing_body_text(world: World, like: LikeView, reason: str) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(like=like, body="")
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert reason in (report.outcomes[0].reason or "")


def test_reply_visit_post_already_clicked_in_the_records_is_skipped_without_opening(world: World) -> None:
    world.reply_to("a_blog")
    _clicked(world, "a_blog", "101", "2026-11-20T01:00:00+09:00")

    report = world.run()

    assert (report.outcomes[0].result, report.outcomes[0].skip_kind) == ("SKIPPED", "clicked_before")
    assert world.driver.opened == []


def test_reply_visit_blog_without_a_findable_latest_post_is_skipped(world: World) -> None:
    world.reply_to("a_blog")
    del world.driver.latest["a_blog"]

    report = world.run()

    assert (report.outcomes[0].result, report.outcomes[0].skip_kind) == ("SKIPPED", "no_latest")


def test_daily_limit_counts_todays_clicks_and_leaves_the_rest_for_the_next_run(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, daily_limit="2") as world:
        _clicked(world, "z", "9", "2026-11-26T00:10:00+09:00")
        world.theme(("a_blog", "1"), ("b_blog", "2"), ("c_blog", "3"))

        report = world.run()

        assert [outcome.blog_id for outcome in report.outcomes] == ["a_blog"]
        assert (report.stop_kind, report.daily_cap) == (FailureKind.LIMIT, True)


def test_daily_limit_zero_comments_on_nothing(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, daily_limit="0") as world:
        world.theme(("a_blog", "1"))

        report = world.run()

        assert (report.outcomes, world.driver.opened, world.launches) == ([], [], 0)


@pytest.mark.parametrize(
    ("remaining", "cap"),
    [(0, 10), (10, 20), (30, 42), (50, 70), (100, 140)],
    ids=["none_left", "ten", "thirty", "fifty", "hundred"],
)
def test_visit_cap_is_the_remaining_clicks_plus_the_larger_of_the_minimum_and_ratio_margin(
    world: World, remaining: int, cap: int
) -> None:
    config = world.settings.comment.model_copy(update={"visits_extra_min": 10, "visits_extra_ratio": 0.4})

    assert visit_cap(config, remaining) == cap


@pytest.mark.parametrize(
    ("ratio", "remaining", "cap"),
    [(0.07, 100, 107), (0.14, 50, 57), (0.4, 1, 2)],
    ids=["float_product_above_seven", "float_product_above_seven_again", "fraction_rounds_up"],
)
def test_visit_cap_margin_is_the_exact_decimal_product_rounded_up(
    world: World, ratio: float, remaining: int, cap: int
) -> None:
    config = world.settings.comment.model_copy(update={"visits_extra_min": 0, "visits_extra_ratio": ratio})

    assert visit_cap(config, remaining) == cap


def test_visit_cap_stops_the_run_before_the_next_post(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, daily_limit="2", visits_extra_min="1", visits_extra_ratio="0.0") as world:
        keys = _theme_posts(world, FakePost(like="on"), FakePost(like="none"), FakePost(mine=True), FakePost())

        report = world.run()

        assert len(world.driver.opened) == 3
        assert report.stopped is not None and "여는 글 상한" in report.stopped
        assert keys[3] not in world.driver.opened


def test_visit_cap_shrinks_with_the_clicks_already_made_today(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, daily_limit="3", visits_extra_min="1", visits_extra_ratio="0.0") as world:
        _clicked(world, "z", "9", "2026-11-26T00:10:00+09:00")
        _theme_posts(world, FakePost(like="on"), FakePost(like="none"), FakePost(mine=True), FakePost(like="on"))

        report = world.run()

        assert len(world.driver.opened) == 3
        assert report.stopped is not None and "여는 글 상한" in report.stopped


def test_run_limit_stops_the_run_while_the_daily_limit_is_left(world: World) -> None:
    world.theme(("a_blog", "1"), ("b_blog", "2"), ("c_blog", "3"))

    report = world.run(run_limit=1)

    assert [outcome.blog_id for outcome in report.outcomes] == ["a_blog"]
    assert report.stopped is not None and "이 실행의 댓글 수(1개)" in report.stopped
    assert report.stop_kind is None


def test_run_limit_not_reached_ends_without_a_stop(world: World) -> None:
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    report = world.run(run_limit=5)

    assert [outcome.result for outcome in report.outcomes] == ["COMMENTED", "COMMENTED"]
    assert report.stopped is None


def test_reaching_the_end_time_opens_no_next_post_and_ends_the_run_normally(world: World) -> None:
    world.theme(("a_blog", "1"), ("b_blog", "2"), ("c_blog", "3"))
    end = NOW + timedelta(minutes=5)

    report = world.run(deadline=end, now=world.after_first_comment(end))

    assert world.driver.opened == [("a_blog", "1")]
    assert report.stopped is not None and "댓글 예약 종료 시각(00:55)이 지나 멈췄습니다" in report.stopped
    assert (report.stop_kind, comment_exit_code(report)) == (None, 0)


def test_reaching_the_end_time_during_reply_visits_opens_no_theme_page(world: World) -> None:
    world.reply_to("r_blog")
    world.theme(("a_blog", "1"))
    end = NOW + timedelta(minutes=5)

    report = world.run(deadline=end, now=world.after_first_comment(end))

    assert (world.driver.opened, world.driver.theme_asked) == ([("r_blog", "101")], [])
    assert report.stopped is not None and "종료 시각(00:55)" in report.stopped


def test_a_run_that_starts_at_its_end_time_launches_no_chrome_and_fails(world: World) -> None:
    world.theme(("a_blog", "1"))

    report = world.run(deadline=NOW)

    assert (world.launches, report.outcomes) == (0, [])
    assert report.stopped is not None and "종료 시각(00:50)이 지나 댓글을 시작하지 못했습니다" in report.stopped
    assert (report.stop_kind, comment_exit_code(report)) == (FailureKind.OTHER, 1)


def test_a_run_without_an_end_time_goes_on_however_late_it_gets(world: World) -> None:
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    report = world.run(now=world.after_first_comment(NOW + timedelta(hours=6)))

    assert [outcome.result for outcome in report.outcomes] == ["COMMENTED", "COMMENTED"]
    assert report.stopped is None


def test_daily_limit_comes_first_when_fewer_clicks_are_left_today_than_the_run_limit(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, daily_limit="2") as world:
        _clicked(world, "z", "9", "2026-11-26T00:10:00+09:00")
        world.theme(("a_blog", "1"), ("b_blog", "2"), ("c_blog", "3"))

        report = world.run(run_limit=5)

        assert [outcome.blog_id for outcome in report.outcomes] == ["a_blog"]
        assert report.stop_kind is FailureKind.LIMIT


def test_visit_cap_counts_from_the_smaller_of_todays_remaining_clicks_and_the_run_limit(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, visits_extra_min="1", visits_extra_ratio="0.0") as world:
        _theme_posts(world, FakePost(like="on"), FakePost(like="none"), FakePost(mine=True), FakePost(like="on"))

        report = world.run(run_limit=1)

        assert len(world.driver.opened) == 2
        assert report.stopped is not None and "여는 글 상한" in report.stopped


def test_click_that_ends_in_a_failure_still_counts_toward_the_run_limit(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(fail_after_click=True)
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    report = world.run(run_limit=1)

    assert [(outcome.result, outcome.clicked) for outcome in report.outcomes] == [("FAILED", True)]
    assert ("b_blog", "2") not in world.driver.opened


def test_stop_before_clicking_ends_the_run_without_a_click_record(world: World) -> None:
    world.driver.posts[("b_blog", "2")] = FakePost(stop_on_open=True)
    world.theme(("a_blog", "1"), ("b_blog", "2"), ("c_blog", "3"))

    report = world.run()

    assert report.stop_kind is FailureKind.AUTH
    assert ("c_blog", "3") not in world.driver.opened
    assert not comment_db.clicked_before(world.connection, "b_blog", "2")


def test_stop_after_clicking_keeps_the_click_record(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(stop_after_click=True)
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    report = world.run()

    assert report.stop_kind is FailureKind.AUTH
    assert ("b_blog", "2") not in world.driver.opened
    assert comment_db.clicked_before(world.connection, "a_blog", "1")


def test_two_unknown_failures_in_a_row_stop_the_run(world: World) -> None:
    keys = _theme_posts(world, FakePost(fail_on_open=True), FakePost(fail_on_open=True), FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "FAILED"]
    assert report.stopped is not None
    assert keys[2] not in world.driver.opened


def test_a_failure_followed_by_a_success_does_not_stop_the_run(world: World) -> None:
    failing = FakePost(fail_on_open=True)
    _theme_posts(world, failing, FakePost(), failing, FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "COMMENTED", "FAILED", "COMMENTED"]


def test_failures_with_only_skips_between_them_stop_the_run(world: World) -> None:
    failing = FakePost(fail_on_open=True)
    keys = _theme_posts(world, failing, FakePost(like="on"), failing, FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "SKIPPED", "FAILED"]
    assert report.stop_kind is FailureKind.OTHER
    assert keys[3] not in world.driver.opened


def test_a_post_that_passed_every_page_check_starts_the_failure_count_over(world: World) -> None:
    failing = FakePost(fail_on_open=True)
    _theme_posts(world, failing, FakePost(), failing, FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "COMMENTED", "FAILED", "COMMENTED"]
    assert report.stopped is None


@pytest.mark.parametrize(
    ("post", "answer"),
    [(FakePost(like="none"), None), (FakePost(), CommentDraft(comment=None, skip_reason="thin"))],
    ids=["like_area_not_found", "ai_finds_no_body"],
)
def test_three_skips_for_the_same_reason_without_a_comment_stop_the_run(
    world: World, post: FakePost, answer: CommentDraft | None
) -> None:
    keys = _theme_posts(world, post, post, post, post)
    if answer is not None:
        world.caller.answers = [answer, answer, answer, answer]

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "SKIPPED", "SKIPPED"]
    assert report.stop_kind is FailureKind.OTHER
    assert keys[3] not in world.driver.opened


def test_comments_that_fail_the_checks_twice_are_one_reason_even_when_the_failed_checks_differ(world: World) -> None:
    too_short = ("짧아요", "짧아요", "짧은 말", "짧은 말", "짧다", "짧다")
    world.caller.answers = [CommentDraft(comment=text, skip_reason=None) for text in too_short]
    keys = _theme_posts(world, FakePost(), FakePost(), FakePost(), FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "SKIPPED", "SKIPPED"]
    assert len({outcome.reason for outcome in report.outcomes}) == 3
    assert keys[3] not in world.driver.opened


def test_same_reason_skips_are_counted_across_failures_and_other_skips_until_a_comment(world: World) -> None:
    no_like = FakePost(like="none")
    keys = _theme_posts(world, no_like, FakePost(fail_on_open=True), no_like, FakePost(like="on"), no_like, FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "FAILED", "SKIPPED", "SKIPPED", "SKIPPED"]
    assert report.stopped is not None and "같은 사유(공감 버튼 없음)" in report.stopped
    assert keys[5] not in world.driver.opened


def test_a_comment_starts_the_same_reason_skip_count_over(world: World) -> None:
    no_like = FakePost(like="none")
    _theme_posts(world, no_like, no_like, FakePost(), no_like, no_like, FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == [
        "SKIPPED",
        "SKIPPED",
        "COMMENTED",
        "SKIPPED",
        "SKIPPED",
        "COMMENTED",
    ]
    assert report.stopped is None


def test_skips_for_different_reasons_do_not_stop_the_run(world: World) -> None:
    no_like, liked = FakePost(like="none"), FakePost(like="on")
    _theme_posts(world, no_like, liked, FakePost(mine=True), no_like, liked, FakePost(comment_count=1000))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED"] * 6
    assert report.stopped is None


@pytest.mark.parametrize(("label", "kind"), [("서로이웃", "mutual"), ("이웃", "neighbor")], ids=["mutual", "one_way"])
def test_blogger_already_a_neighbor_is_skipped_before_the_ai_and_does_not_count_toward_the_same_reason_stop(
    world: World, label: str, kind: str
) -> None:
    neighbor = FakePost(buddy_label=label)
    _theme_posts(world, neighbor, neighbor, neighbor, FakePost())

    report = world.run()

    assert [outcome.skip_kind for outcome in report.outcomes] == [kind, kind, kind, None]
    assert (report.stopped, len(world.caller.prompts), world.driver.dwelled[1:]) == (None, 1, [])
    assert [outcome.warning for outcome in report.outcomes[:3]] == [None, None, None]


@pytest.mark.parametrize("label", ["이웃 신청중", None], ids=["unknown_label", "no_visible_button"])
def test_unknown_neighbor_button_is_skipped_before_the_ai_with_a_warning(world: World, label: str | None) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(buddy_label=label)
    world.theme(("a_blog", "1"))

    report = world.run()

    outcome = report.outcomes[0]
    assert (outcome.skip_kind, world.caller.prompts) == ("buddy_unknown", [])
    assert outcome.warning is not None and "https://blog.naver.com/a_blog/1" in outcome.warning


def test_three_unknown_neighbor_buttons_in_a_row_stop_the_run(world: World) -> None:
    unknown = FakePost(buddy_label="이웃 신청중")
    keys = _theme_posts(world, unknown, unknown, unknown, FakePost())

    report = world.run()

    assert report.stopped is not None and "같은 사유(이웃 버튼 모름)" in report.stopped
    assert keys[3] not in world.driver.opened


def test_neighbor_button_of_a_reply_visit_post_is_not_checked(world: World) -> None:
    world.reply_to("x_blog")
    world.driver.posts[("x_blog", "101")] = FakePost(buddy_label="서로이웃")

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["COMMENTED"]


@pytest.mark.parametrize(
    ("below", "count", "result"), [(50, 49, "COMMENTED"), (50, 50, "SKIPPED")], ids=["just_below", "at_the_setting"]
)
def test_post_is_commented_only_while_its_comment_count_is_below_the_setting(
    write_config: WriteConfig, tmp_path: Path, below: int, count: int, result: str
) -> None:
    with _world(write_config, tmp_path, existing_comments_below=str(below)) as world:
        world.driver.posts[("a_blog", "1")] = FakePost(comment_count=count)
        world.theme(("a_blog", "1"))

        report = world.run()

        assert report.outcomes[0].result == result


def test_post_crowded_on_its_page_is_skipped_before_dwelling_or_calling_the_ai(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(comment_count=world.settings.comment.existing_comments_below)
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert (world.driver.dwelled, world.caller.prompts) == ([], [])


def test_unreadable_comment_count_fails_before_dwelling_or_calling_the_ai(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(comment_count=None)
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "FAILED"
    assert "댓글 수" in (report.outcomes[0].reason or "")
    assert (world.driver.dwelled, world.caller.prompts) == ([], [])


@pytest.mark.parametrize(
    ("post", "reason"),
    [(FakePost(like="on", comment_count=None), "이미 공감한"), (FakePost(comment_count=1000, body=""), "댓글이 이미")],
    ids=["like_state_before_unreadable_count", "crowded_before_missing_body_text"],
)
def test_skip_reasons_come_before_the_page_checks_that_follow_them(world: World, post: FakePost, reason: str) -> None:
    world.driver.posts[("a_blog", "1")] = post
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert reason in (report.outcomes[0].reason or "")


def test_reply_visit_whose_latest_post_is_crowded_is_skipped_without_looking_for_another_post(world: World) -> None:
    world.reply_to("a_blog")
    world.driver.posts[("a_blog", "101")] = FakePost(comment_count=world.settings.comment.existing_comments_below)

    report = world.run()

    assert world.driver.opened == [("a_blog", "101")]
    assert report.outcomes[0].result == "SKIPPED"


def test_ai_skip_posts_nothing(world: World) -> None:
    world.caller.answers = [CommentDraft(comment=None, skip_reason="heavy")]
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert world.driver.posted == []


def test_usage_limit_from_the_ai_stops_the_run(world: World) -> None:
    world.caller.answers = [AgentStepError("COMMENT", FailureKind.LIMIT, "여유 있는 계정이 없습니다")]
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    report = world.run()

    assert (report.stop_kind, report.daily_cap) == (FailureKind.LIMIT, False)
    assert ("b_blog", "2") not in world.driver.opened


def test_a_draft_stopped_before_the_click_still_reaches_the_next_prompt_as_a_recent_comment(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(fail_before_click=True)
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    world.run()

    assert _good(1) not in comment_db.recent_comments(world.connection, 10)
    assert _good(1) in world.caller.prompts[1]


def test_recent_clicked_comments_reach_the_prompt(world: World) -> None:
    earlier = comment_db.start_comment(
        world.connection, run_id=world.run_id, target_line="x", blog_id="z", log_no="9", started_at="t", source="THEME"
    )
    comment_db.mark_clicked(world.connection, earlier, clicked_at="2026-11-20T01:00:00+09:00", comment="지난번 댓글")
    world.theme(("a_blog", "1"))

    world.run()

    assert "- 지난번 댓글" in world.caller.prompts[0]


def test_pauses_fall_between_visits_and_reading_time_stays_in_range(world: World) -> None:
    world.theme(("a_blog", "1"), ("b_blog", "2"), ("c_blog", "3"))
    config = world.settings.comment

    world.run()

    assert len(world.gaps()) == 2
    assert all(config.gap_seconds_min <= seconds <= config.gap_seconds_max for seconds in world.gaps())
    assert len(world.driver.dwelled) == 3
    assert all(config.read_seconds_min <= seconds <= config.read_seconds_max for seconds in world.driver.dwelled)


def test_click_is_recorded_before_the_button_so_an_interrupted_run_leaves_the_blog_met(world: World) -> None:
    world.driver.posts[("same", "1")] = FakePost(interrupt_after_click=True)
    world.theme(("same", "1"), ("other", "3"))

    with pytest.raises(KeyboardInterrupt):
        world.run()

    assert comment_db.clicked_before(world.connection, "same", "1")
    assert comment_db.met_before(world.connection, "same")


def test_comment_posted_before_a_stop_still_appears_in_the_report(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(stop_after_click=True)
    world.theme(("a_blog", "1"))

    report = world.run()

    assert [(outcome.result, outcome.clicked) for outcome in report.outcomes] == [("STOPPED", True)]
    assert report.outcomes[0].comment == _good(1)


@pytest.mark.parametrize(
    ("post", "result"),
    [(FakePost(fail_after_posted=True), "FAILED"), (FakePost(stop_after_posted=True), "STOPPED")],
    ids=["failed", "stopped"],
)
def test_comment_seen_on_the_page_before_the_like_step_broke_is_reported_as_posted_with_its_text(
    world: World, post: FakePost, result: str
) -> None:
    world.driver.posts[("a_blog", "1")] = post
    world.theme(("a_blog", "1"))

    report = world.run()

    outcome = report.outcomes[0]
    assert (outcome.result, outcome.clicked, outcome.posted, outcome.comment) == (result, True, True, _good(1))


@pytest.mark.parametrize(
    ("post", "result"),
    [(FakePost(fail_after_click=True), "FAILED"), (FakePost(stop_after_click=True), "STOPPED")],
    ids=["failed", "stopped"],
)
def test_clicked_comment_not_yet_seen_on_the_page_is_not_reported_as_posted(
    world: World, post: FakePost, result: str
) -> None:
    world.driver.posts[("a_blog", "1")] = post
    world.theme(("a_blog", "1"))

    report = world.run()

    outcome = report.outcomes[0]
    assert (outcome.result, outcome.clicked, outcome.posted, outcome.comment) == (result, True, False, _good(1))


def test_no_reply_days_and_no_theme_pages_do_nothing_and_do_not_read_the_banned_expression_rules(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_rules() -> None:
        raise ValueError("금지 표현 파일을 읽지 못했습니다")

    monkeypatch.setattr("blog_auto.commenter.flow.load_comment_rules", broken_rules)
    with _world(write_config, tmp_path, reply_visit_days="0", theme_pages_max="0") as world:
        report = world.run()

        assert (report.stopped, report.outcomes, world.launches) == (None, [], 0)


def test_theme_pages_are_read_in_turn_only_while_more_posts_are_needed(world: World) -> None:
    world.driver.pages = [[ThemePost(OWNER, "1", 0, True, True)], []]
    world.theme(("a_blog", "1"), page=3)

    world.run()

    assert world.driver.theme_asked == [1, 2, 3]
    assert world.driver.opened == [("a_blog", "1")]


def test_theme_page_is_not_read_once_the_limits_are_used_up_and_the_stop_says_so(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, daily_limit="2") as world:
        world.theme(("a_blog", "1"), ("b_blog", "2"))
        world.theme(("c_blog", "3"), page=2)

        report = world.run()

        assert world.driver.theme_asked == [1]
        assert (report.daily_cap, report.theme is not None and report.theme.cut_short) == (True, True)


def test_theme_page_that_cannot_be_read_ends_only_the_neighbor_finding_and_is_reported(world: World) -> None:
    world.reply_to("x_blog")
    world.driver.theme_error = RuntimeError("주제별 보기 목록에 글 목록(result.postList)이 없습니다")

    report = world.run()

    assert [outcome.source for outcome in report.outcomes] == ["REPLY"]
    assert report.theme is not None and report.theme.error is not None and "1쪽" in report.theme.error
    assert report.stopped is None


def test_theme_page_that_lands_on_a_login_screen_stops_everything(world: World) -> None:
    world.driver.theme_error = CommentStop(FailureKind.AUTH, "블로그가 아닌 화면으로 넘어가 멈췄습니다")

    report = world.run()

    assert (report.stop_kind, world.driver.opened) == (FailureKind.AUTH, [])


def test_zero_theme_pages_visits_only_the_reply_commenters(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, theme_pages_max="0") as world:
        world.reply_to("x_blog")
        world.theme(("a_blog", "1"))

        report = world.run()

        assert (world.driver.theme_asked, report.theme) == ([], None)
        assert [outcome.source for outcome in report.outcomes] == ["REPLY"]


def test_reply_visits_go_to_each_commenters_latest_post_before_the_theme_posts(world: World) -> None:
    world.reply_to("x_blog", "y_blog")
    world.theme(("a_blog", "1"))

    report = world.run()

    assert world.driver.opened == [("x_blog", "101"), ("y_blog", "102"), ("a_blog", "1")]
    assert [outcome.source for outcome in report.outcomes] == ["REPLY", "REPLY", "THEME"]


def test_reply_visits_ask_for_the_commenters_on_my_blog_within_the_set_days(world: World) -> None:
    world.run()

    assert world.driver.asked == [(OWNER, NOW - timedelta(days=7))]


def test_reply_visit_attempts_are_recorded_as_reply_visits(world: World) -> None:
    world.reply_to("x_blog")
    world.theme(("a_blog", "1"))

    world.run()

    rows = world.connection.execute("SELECT BLOG_ID, SOURCE FROM comments ORDER BY ID").fetchall()
    assert [tuple(row) for row in rows] == [("x_blog", "REPLY"), ("a_blog", "THEME")]


def test_reply_visits_use_the_daily_limit_first_and_the_theme_posts_wait_for_what_is_left(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, daily_limit="2") as world:
        world.reply_to("x_blog", "y_blog")
        world.theme(("a_blog", "1"))

        report = world.run()

        assert [(outcome.blog_id, outcome.result) for outcome in report.outcomes] == [
            ("x_blog", "COMMENTED"),
            ("y_blog", "COMMENTED"),
        ]
        assert report.daily_cap
        assert world.driver.theme_asked == []


@pytest.mark.parametrize("post", [FakePost(like="on"), FakePost(fail_on_open=True)], ids=["skipped", "failed"])
def test_blog_the_reply_visit_already_tried_is_not_visited_again_from_the_theme_page(
    world: World, post: FakePost
) -> None:
    world.reply_to("x_blog")
    world.driver.posts[("x_blog", "101")] = post
    world.theme(("x_blog", "5"), ("a_blog", "1"))

    world.run()

    assert world.driver.opened == [("x_blog", "101"), ("a_blog", "1")]


def test_reply_visit_skips_do_not_count_toward_the_same_reason_stop(world: World) -> None:
    world.reply_to("x_blog", "y_blog", "z_blog")
    for number, blog_id in enumerate(("x_blog", "y_blog", "z_blog"), start=1):
        world.driver.posts[(blog_id, str(100 + number))] = FakePost(like="on")
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.stopped is None
    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "SKIPPED", "SKIPPED", "COMMENTED"]


def test_reply_visit_failures_still_stop_the_run_before_the_theme_posts(world: World) -> None:
    world.reply_to("x_blog", "y_blog")
    world.driver.posts[("x_blog", "101")] = FakePost(fail_on_open=True)
    world.driver.posts[("y_blog", "102")] = FakePost(fail_on_open=True)
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.stopped is not None and "모르는 오류" in report.stopped
    assert ("a_blog", "1") not in world.driver.opened


def test_admin_list_that_cannot_be_read_is_reported_and_the_theme_posts_still_run(world: World) -> None:
    world.driver.commenters_error = RuntimeError("관리 화면에서 댓글 표를 0개 찾았습니다")
    world.theme(("a_blog", "1"))

    report = world.run()

    assert report.reply is not None and report.reply.error is not None and "댓글 표" in report.reply.error
    assert [outcome.result for outcome in report.outcomes] == ["COMMENTED"]
    assert report.stopped is None


def test_admin_list_that_lands_on_a_login_screen_stops_everything(world: World) -> None:
    world.driver.commenters_error = CommentStop(FailureKind.AUTH, "로그인 화면으로 넘어갔습니다")
    world.theme(("a_blog", "1"))

    report = world.run()

    assert (report.stop_kind, report.reply) == (FailureKind.AUTH, None)
    assert (world.driver.opened, world.driver.theme_asked) == ([], [])


def test_zero_reply_days_does_not_read_the_admin_list(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, reply_visit_days="0") as world:
        world.theme(("a_blog", "1"))

        report = world.run()

        assert (world.driver.asked, report.reply) == ([], None)
        assert [outcome.result for outcome in report.outcomes] == ["COMMENTED"]


def test_no_click_left_today_ends_before_opening_the_browser(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, daily_limit="1") as world:
        _clicked(world, "z", "9", "2026-11-26T00:10:00+09:00")
        world.reply_to("x_blog")
        world.theme(("a_blog", "1"))

        report = world.run()

        assert (world.launches, report.outcomes, report.daily_cap) == (0, [], True)


def test_posts_never_opened_neither_wait_for_the_gap_nor_use_up_the_visit_cap(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, daily_limit="2", visits_extra_min="0", visits_extra_ratio="0.0") as world:
        world.reply_to("x_blog", "y_blog", "z_blog")
        _clicked(world, "x_blog", "101", "2026-11-25T10:00:00+09:00")
        _clicked(world, "y_blog", "102", "2026-11-25T10:05:00+09:00")
        world.theme(("a_blog", "1"))

        world.run()

        assert world.driver.opened == [("z_blog", "103"), ("a_blog", "1")]
        assert len(world.gaps()) == 1


def test_each_latest_post_lookup_and_theme_page_waits_a_short_pause_first(world: World) -> None:
    world.reply_to("x_blog", "y_blog")

    world.run()

    short = [seconds for seconds in world.slept if seconds < world.settings.comment.gap_seconds_min]
    assert len(world.driver.looked_up) == 2
    assert len(short) == len(world.driver.looked_up) + len(world.driver.theme_asked)
    assert all(1.5 <= seconds <= 3.5 for seconds in short)


def _buddy_rows(world: World) -> list[tuple[str, str | None, bool]]:
    rows = world.connection.execute("SELECT BLOG_ID, RESULT, CLICKED_AT FROM buddy_requests ORDER BY ID")
    return [(row[0], row[1], row[2] is not None) for row in rows]


def _requested_today(world: World, blog_id: str) -> None:
    _clicked(world, blog_id, "9", "2026-11-26T00:10:00+09:00")
    comment_id = world.connection.execute("SELECT MAX(ID) FROM comments").fetchone()[0]
    world.connection.execute(
        "INSERT INTO buddy_requests (RUN_ID, COMMENT_ID, BLOG_ID, MESSAGE, STARTED_AT, CLICKED_AT)"
        " VALUES (?, ?, ?, '앞서 보낸 메시지', 't', '2026-11-26T00:10:00+09:00')",
        (world.run_id, comment_id, blog_id),
    )


def test_theme_comment_is_followed_by_a_mutual_request_with_the_drafted_message(world: World) -> None:
    world.theme(("a_blog", "1"))

    report = world.run()

    outcome = report.outcomes[0]
    assert (outcome.result, outcome.buddy, outcome.buddy_message) == ("COMMENTED", "REQUESTED", _message(1))
    assert world.driver.requested == [_message(1)]
    assert _buddy_rows(world) == [("a_blog", "REQUESTED", True)]
    assert "## 서로이웃 신청 메시지" in world.caller.prompts[0]


def test_reply_visit_comment_asks_for_no_message_and_sends_no_request(world: World) -> None:
    world.reply_to("x_blog")

    report = world.run()

    assert (report.outcomes[0].buddy, world.driver.requested, _buddy_rows(world)) == (None, [], [])
    assert "## 서로이웃 신청 메시지" not in world.caller.prompts[0]


@pytest.mark.parametrize("state", ["NOT_ACCEPTING", "PENDING", "BUDDIES_FULL"])
def test_blogger_who_cannot_take_a_request_is_recorded_without_a_click_or_a_warning(
    world: World, state: BuddyState
) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(buddy=state)
    world.theme(("a_blog", "1"))

    report = world.run()

    outcome = report.outcomes[0]
    assert (outcome.result, outcome.buddy, outcome.warning) == ("COMMENTED", state, None)
    assert _buddy_rows(world) == [("a_blog", state, False)]
    assert comment_db.met_before(world.connection, "a_blog")


def test_spam_blocked_request_is_recorded_as_clicked_without_a_warning(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(buddy="SPAM_BLOCKED")
    world.theme(("a_blog", "1"))

    report = world.run()

    outcome = report.outcomes[0]
    assert (outcome.result, outcome.buddy, outcome.warning) == ("COMMENTED", "SPAM_BLOCKED", None)
    assert _buddy_rows(world) == [("a_blog", "SPAM_BLOCKED", True)]


def test_unknown_request_window_is_recorded_with_a_warning(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(buddy="UNKNOWN")
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    report = world.run()

    assert [outcome.buddy for outcome in report.outcomes] == ["UNKNOWN", "REQUESTED"]
    warning = report.outcomes[0].warning
    assert warning is not None and "https://blog.naver.com/a_blog/1" in warning
    assert report.stopped is None


def test_request_that_breaks_leaves_the_comment_registered_and_the_run_going(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(buddy_error=RuntimeError("완료 문구가 보이지 않았습니다"))
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    report = world.run()

    assert [(outcome.result, outcome.buddy) for outcome in report.outcomes] == [
        ("COMMENTED", "FAILED"),
        ("COMMENTED", "REQUESTED"),
    ]
    assert _buddy_rows(world)[0] == ("a_blog", "FAILED", False)


@pytest.mark.parametrize(
    "troubles",
    [
        (FakePost(buddy="UNKNOWN"), FakePost(buddy_error=RuntimeError("창이 닫혔습니다"))),
        (FakePost(buddy="UNKNOWN"), FakePost(buddy="UNKNOWN")),
    ],
    ids=["unknown_then_failed", "unknown_twice"],
)
def test_two_request_troubles_in_a_row_stop_the_run(world: World, troubles: tuple[FakePost, FakePost]) -> None:
    keys = _theme_posts(world, *troubles, FakePost())

    report = world.run()

    assert report.stopped is not None and "서로이웃 신청이 연달아 2번" in report.stopped
    assert keys[2] not in world.driver.opened


@pytest.mark.parametrize("known_end", ["NOT_ACCEPTING", "SPAM_BLOCKED", "BUDDIES_FULL"])
def test_a_request_that_reaches_a_known_end_starts_the_trouble_count_over(world: World, known_end: BuddyState) -> None:
    unknown = FakePost(buddy="UNKNOWN")
    _theme_posts(world, unknown, FakePost(buddy=known_end), unknown, FakePost())

    report = world.run()

    assert [outcome.buddy for outcome in report.outcomes] == ["UNKNOWN", known_end, "UNKNOWN", "REQUESTED"]
    assert report.stopped is None


def test_request_guard_stop_ends_the_run_and_still_reports_the_registered_comment(world: World) -> None:
    stop = CommentStop(FailureKind.AUTH, "가드가 누르지 않았습니다 — 이웃 버튼 글자가 「서로이웃」")
    world.driver.posts[("a_blog", "1")] = FakePost(buddy_error=stop)
    world.theme(("a_blog", "1"), ("b_blog", "2"))

    report = world.run()

    assert report.stop_kind is FailureKind.AUTH
    assert [(outcome.result, outcome.buddy) for outcome in report.outcomes] == [("COMMENTED", "FAILED")]
    assert ("b_blog", "2") not in world.driver.opened


@pytest.mark.parametrize("first_end", STATES_AFTER_THE_LAST_NEXT)
def test_daily_request_cap_ends_the_neighbor_finding_before_the_next_post(
    write_config: WriteConfig, tmp_path: Path, first_end: BuddyState
) -> None:
    with _world(write_config, tmp_path, buddy_daily_limit="1") as world:
        world.driver.posts[("a_blog", "1")] = FakePost(buddy=first_end)
        world.theme(("a_blog", "1"), ("b_blog", "2"))

        report = world.run()

        assert world.driver.opened == [("a_blog", "1")]
        assert report.theme is not None and report.theme.buddy_cap == 1
        assert report.stopped is None


@pytest.mark.parametrize(("cap", "earlier"), [("1", True), ("0", False)], ids=["used_up_earlier", "zero"])
def test_request_cap_already_reached_reads_no_theme_page_but_still_runs_the_reply_visits(
    write_config: WriteConfig, tmp_path: Path, cap: str, earlier: bool
) -> None:
    with _world(write_config, tmp_path, buddy_daily_limit=cap) as world:
        if earlier:
            _requested_today(world, "z_blog")
        world.reply_to("x_blog")
        world.theme(("a_blog", "1"))

        report = world.run()

        assert world.driver.theme_asked == []
        assert [outcome.source for outcome in report.outcomes] == ["REPLY"]
