import contextlib
import random
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pydantic import BaseModel

from blog_auto.agent.calls import AgentStepError
from blog_auto.agent.failures import FailureKind
from blog_auto.clock import KST
from blog_auto.commenter.flow import (
    Commenter,
    CommentReport,
    CommentStop,
    CommentsView,
    Confirm,
    LikeView,
    Posted,
    PostView,
    run_comments,
    visit_cap,
)
from blog_auto.config import Settings, StepConfig, load_settings
from blog_auto.db import comments as comment_db
from blog_auto.db.connection import connect
from blog_auto.db.runs import start_run
from blog_auto.models import CommentDraft
from blog_auto.runlog import RunLog

WriteConfig = Callable[[dict[str, str]], Path]
NOW = datetime(2026, 11, 26, 0, 50, tzinfo=KST)
OWNER = "me_blog"
BODY = "창가 쪽 개별룸으로 안내해 주셔서 유모차도 방 안에 둘 수 있었어요. " * 20


def _line(blog_id: str, log_no: str | None = None) -> str:
    return f"https://blog.naver.com/{blog_id}" + ("" if log_no is None else f"/{log_no}")


@dataclass
class FakePost:
    readable: bool = True
    like: LikeView = "off"
    comment_box_found: bool = True
    mine: bool = False
    stop_on_open: bool = False
    fail_on_open: bool = False
    stop_after_click: bool = False
    fail_after_click: bool = False
    interrupt_after_click: bool = False
    break_list_before_click: bool = False
    fail_after_posted: bool = False
    stop_after_posted: bool = False
    body: str | None = None
    comment_count: int | None = 0


@dataclass
class FakeDriver:
    posts: dict[tuple[str, str], FakePost] = field(default_factory=dict)
    latest: dict[str, str] = field(default_factory=dict)
    opened: list[tuple[str, str]] = field(default_factory=list)
    dwelled: list[float] = field(default_factory=list)
    posted: list[str] = field(default_factory=list)
    current: FakePost = field(default_factory=FakePost)
    targets: Path | None = None
    commenters: list[Commenter] = field(default_factory=list)
    commenters_error: Exception | None = None
    asked: list[tuple[str, datetime]] = field(default_factory=list)
    looked_up: list[str] = field(default_factory=list)

    def recent_commenters(self, blog_id: str, since: datetime) -> list[Commenter]:
        self.asked.append((blog_id, since))
        if self.commenters_error is not None:
            raise self.commenters_error
        return self.commenters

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
        confirm: Confirm | None,
    ) -> Posted:
        if confirm is not None and not confirm(text):
            return Posted(declined=True, liked=None)
        if self.current.break_list_before_click and self.targets is not None:
            self.targets.write_bytes(self.targets.read_bytes() + b"\xff\xfe\n")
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
        return Posted(declined=False, liked=True)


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
    ) -> tuple[T, str]:
        self.prompts.append(prompt)
        answer = (
            self.answers.pop(0) if self.answers else CommentDraft(comment=_good(len(self.prompts)), skip_reason=None)
        )
        if isinstance(answer, AgentStepError):
            raise answer
        assert isinstance(answer, output_model)
        return answer, "session"


@dataclass
class World:
    settings: Settings
    connection: sqlite3.Connection
    run_log: RunLog
    run_id: int
    targets: Path
    driver: FakeDriver = field(default_factory=FakeDriver)
    caller: FakeCaller = field(default_factory=FakeCaller)
    slept: list[float] = field(default_factory=list)
    launches: int = 0

    def write_targets(self, *lines: str) -> None:
        self.driver.targets = self.targets
        self.targets.write_text("# 목록\n" + "".join(f"{line}\n" for line in lines), encoding="utf-8")

    def remaining(self) -> list[str]:
        return [line for line in self.targets.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]

    def reply_to(self, *blog_ids: str) -> None:
        for number, blog_id in enumerate(blog_ids, start=1):
            self.driver.commenters.append(Commenter(blog_id, NOW - timedelta(hours=number)))
            self.driver.latest[blog_id] = str(100 + number)

    def run(self, *, confirm: Confirm | None = None, run_limit: int | None = None) -> CommentReport:
        return run_comments(
            self.settings,
            self.connection,
            run_id=self.run_id,
            run_log=self.run_log,
            caller=self.caller,
            driver_factory=self._launch,
            confirm=confirm,
            run_limit=run_limit,
            now=lambda: NOW,
            rng=random.Random(7),
            sleep=self.slept.append,
        )

    def _launch(self, _settings: Settings) -> contextlib.AbstractContextManager[FakeDriver]:
        self.launches += 1
        return contextlib.nullcontext(self.driver)

    def rows(self) -> list[tuple[str, str | None, str | None, str | None]]:
        rows = self.connection.execute("SELECT BLOG_ID, LOG_NO, RESULT, CLICKED_AT FROM comments ORDER BY ID")
        return [tuple(row) for row in rows]


@contextlib.contextmanager
def _world(write_config: WriteConfig, tmp_path: Path, **config: str) -> Iterator[World]:
    targets = tmp_path / "targets.txt"
    replacements = {
        'targets_file = "data/comment_targets.txt"': f'targets_file = "{targets}"',
        'blog_id = ""': f'blog_id = "{OWNER}"',
    }
    replacements |= {f"{key} = {default}": f"{key} = {value}" for key, (default, value) in _defaults(config).items()}
    settings = load_settings(write_config(replacements), tmp_path / ".env")
    connection = connect(tmp_path / "blog.db")
    run_id = start_run(connection, run_key="r1", command="COMMENT", trigger_type="MANUAL", started_at=NOW.isoformat())
    run_log = RunLog(tmp_path / "runs", "r1", known_secrets=(), now=lambda: NOW)
    try:
        yield World(settings, connection, run_log, run_id, targets)
    finally:
        connection.close()


def _defaults(config: dict[str, str]) -> dict[str, tuple[str, str]]:
    defaults = {
        "reply_visit_days": "7",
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


def test_commented_post_is_recorded_liked_and_its_line_removed(world: World) -> None:
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["COMMENTED", "COMMENTED"]
    assert all(outcome.liked for outcome in report.outcomes)
    assert [(blog, log, result) for blog, log, result, _ in world.rows()] == [
        ("a_blog", "1", "COMMENTED"),
        ("b_blog", "2", "COMMENTED"),
    ]
    assert all(clicked is not None for *_, clicked in world.rows())
    assert world.remaining() == []


def test_other_lines_of_a_blog_just_commented_are_removed_without_a_visit(world: World) -> None:
    world.write_targets(_line("same", "1"), _line("other", "5"), _line("same", "2"), _line("same"))

    world.run()

    assert world.driver.opened == [("same", "1"), ("other", "5")]
    assert world.remaining() == []


def test_a_skipped_post_lets_the_next_line_of_the_same_blog_be_tried(world: World) -> None:
    world.driver.posts[("same", "1")] = FakePost(like="on")
    world.write_targets(_line("same", "1"), _line("same", "2"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "COMMENTED"]
    assert world.driver.opened == [("same", "1"), ("same", "2")]


@pytest.mark.parametrize(
    ("post", "reason"),
    [
        (FakePost(like="none"), "공감"),
        (FakePost(like="on"), "이미 공감"),
        (FakePost(mine=True), "이미 내 댓글"),
    ],
    ids=["no_like_button", "already_liked", "mine_already"],
)
def test_posts_that_cannot_take_a_comment_are_skipped_and_removed_without_posting(
    world: World, post: FakePost, reason: str
) -> None:
    world.driver.posts[("a_blog", "1")] = post
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert reason in (report.outcomes[0].reason or "")
    assert world.driver.posted == []
    assert world.remaining() == []


@pytest.mark.parametrize(
    "post",
    [FakePost(readable=False), FakePost(like="unknown"), FakePost(comment_box_found=False)],
    ids=["unreadable_body", "unknown_like_state", "comment_box_not_found"],
)
def test_unclear_page_states_fail_so_two_in_a_row_stop_the_run(world: World, post: FakePost) -> None:
    for blog_id in ("a_blog", "b_blog"):
        world.driver.posts[(blog_id, "1")] = post
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "1"), _line("c_blog", "1"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "FAILED"]
    assert world.driver.posted == []
    assert world.remaining() == [_line("c_blog", "1")]


def test_failure_after_clicking_still_counts_the_blog_as_commented(world: World) -> None:
    world.driver.posts[("same", "1")] = FakePost(fail_after_click=True)
    world.write_targets(_line("same", "1"), _line("same", "2"), _line("other", "3"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "COMMENTED"]
    assert world.driver.opened == [("same", "1"), ("other", "3")]
    assert world.remaining() == []


def test_stop_after_clicking_removes_every_line_of_that_blog(world: World) -> None:
    world.driver.posts[("same", "1")] = FakePost(stop_after_click=True)
    world.write_targets(_line("same", "1"), _line("same", "2"), _line("other", "3"))

    world.run()

    assert world.remaining() == [_line("other", "3")]


def test_comment_posted_in_this_run_reaches_the_next_prompt_once(world: World) -> None:
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"))

    world.run()

    assert world.caller.prompts[1].count(_good(1)) == 1


def test_unreadable_list_file_stops_without_crashing(world: World) -> None:
    world.targets.write_bytes(b"https://blog.naver.com/a_blog/1\n\xff\xfe broken\n")

    report = world.run()

    assert report.stopped is not None and "읽지 못했습니다" in report.stopped
    assert world.driver.opened == []


def test_post_without_a_like_button_costs_no_ai_call(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(like="none")
    world.write_targets(_line("a_blog", "1"))

    world.run()

    assert world.caller.prompts == []


def test_post_whose_comment_box_is_not_ready_fails_without_an_ai_call(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(comment_box_found=False)
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "FAILED"
    assert world.caller.prompts == []


def test_posts_without_body_text_are_skipped_without_an_ai_call_so_three_in_a_row_stop_the_run(world: World) -> None:
    blogs = ("a_blog", "b_blog", "c_blog", "d_blog")
    for blog_id in blogs:
        world.driver.posts[(blog_id, "1")] = FakePost(body=" \n ")
    world.write_targets(*(_line(blog_id, "1") for blog_id in blogs))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "SKIPPED", "SKIPPED"]
    assert report.stopped is not None and "같은 사유(본문 짧음)" in report.stopped
    assert world.caller.prompts == []
    assert world.remaining() == [_line("d_blog", "1")]


@pytest.mark.parametrize(("chars", "result"), [(9, "SKIPPED"), (10, "COMMENTED")], ids=["one_short", "at_the_setting"])
def test_post_is_commented_only_from_the_minimum_body_chars_with_hashtag_lines_not_counted(
    write_config: WriteConfig, tmp_path: Path, chars: int, result: str
) -> None:
    with _world(write_config, tmp_path, body_chars_min="10") as world:
        world.driver.posts[("a_blog", "1")] = FakePost(body="가 " * chars + "\n#해시태그 #많이 #달린 #글")
        world.write_targets(_line("a_blog", "1"))

        report = world.run()

        assert report.outcomes[0].result == result
        assert len(world.caller.prompts) == (1 if result == "COMMENTED" else 0)


@pytest.mark.parametrize(
    ("like", "reason"), [("on", "이미 공감한"), ("none", "공감 버튼이 없는")], ids=["already_liked", "no_like_button"]
)
def test_like_state_skip_reason_comes_before_the_missing_body_text(world: World, like: LikeView, reason: str) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(like=like, body="")
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert reason in (report.outcomes[0].reason or "")


def test_post_already_clicked_in_the_records_is_skipped_without_opening(world: World) -> None:
    earlier = comment_db.start_comment(
        world.connection, run_id=world.run_id, target_line="x", blog_id="a_blog", log_no="1", started_at="t"
    )
    comment_db.mark_clicked(world.connection, earlier, clicked_at="2026-11-20T01:00:00+09:00", comment="앞 댓글")
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert world.driver.opened == []
    assert world.remaining() == []


def test_blog_address_is_commented_on_its_latest_post(world: World) -> None:
    world.driver.latest["a_blog"] = "77"
    world.write_targets(_line("a_blog"))

    report = world.run()

    assert world.driver.opened == [("a_blog", "77")]
    assert (report.outcomes[0].log_no, report.outcomes[0].result) == ("77", "COMMENTED")


def test_blog_without_a_findable_latest_post_is_skipped(world: World) -> None:
    world.write_targets(_line("a_blog"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert world.remaining() == []


def test_daily_limit_counts_todays_clicks_and_leaves_the_rest_of_the_list(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, daily_limit="2") as world:
        earlier = comment_db.start_comment(
            world.connection, run_id=world.run_id, target_line="x", blog_id="z", log_no="9", started_at="t"
        )
        comment_db.mark_clicked(world.connection, earlier, clicked_at="2026-11-26T00:10:00+09:00", comment="오늘 앞")
        world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"), _line("c_blog", "3"))

        report = world.run()

        assert [outcome.blog_id for outcome in report.outcomes] == ["a_blog"]
        assert (report.stop_kind, report.daily_cap) == (FailureKind.LIMIT, True)
        assert world.remaining() == [_line("b_blog", "2"), _line("c_blog", "3")]


def test_daily_limit_zero_comments_on_nothing(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, daily_limit="0") as world:
        world.write_targets(_line("a_blog", "1"))

        report = world.run()

        assert (report.outcomes, world.driver.opened) == ([], [])
        assert world.remaining() == [_line("a_blog", "1")]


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


def test_visit_cap_stops_the_run_and_keeps_the_rest(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, daily_limit="2", visits_extra_min="1", visits_extra_ratio="0.0") as world:
        world.driver.posts[("a_blog", "1")] = FakePost(like="on")
        world.driver.posts[("b_blog", "1")] = FakePost(like="none")
        world.driver.posts[("c_blog", "1")] = FakePost(mine=True)
        world.write_targets(_line("a_blog", "1"), _line("b_blog", "1"), _line("c_blog", "1"), _line("d_blog", "1"))

        report = world.run()

        assert len(world.driver.opened) == 3
        assert report.stopped is not None and "여는 글 상한" in report.stopped
        assert world.remaining() == [_line("d_blog", "1")]


def test_visit_cap_shrinks_with_the_clicks_already_made_today(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, daily_limit="3", visits_extra_min="1", visits_extra_ratio="0.0") as world:
        earlier = comment_db.start_comment(
            world.connection, run_id=world.run_id, target_line="x", blog_id="z", log_no="9", started_at="t"
        )
        comment_db.mark_clicked(world.connection, earlier, clicked_at="2026-11-26T00:10:00+09:00", comment="오늘 앞")
        posts = {"a_blog": FakePost(like="on"), "b_blog": FakePost(like="none"), "c_blog": FakePost(mine=True)}
        posts["d_blog"] = FakePost(like="on")
        for blog_id, post in posts.items():
            world.driver.posts[(blog_id, "1")] = post
        world.write_targets(*(_line(blog_id, "1") for blog_id in posts))

        report = world.run()

        assert len(world.driver.opened) == 3
        assert report.stopped is not None and "여는 글 상한" in report.stopped


def test_run_limit_stops_the_run_and_keeps_the_rest_while_the_daily_limit_is_left(world: World) -> None:
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"), _line("c_blog", "3"))

    report = world.run(run_limit=1)

    assert [outcome.blog_id for outcome in report.outcomes] == ["a_blog"]
    assert report.stopped is not None and "이 실행의 댓글 수(1개)" in report.stopped
    assert report.stop_kind is None
    assert world.remaining() == [_line("b_blog", "2"), _line("c_blog", "3")]


def test_run_limit_not_reached_ends_without_a_stop(world: World) -> None:
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"))

    report = world.run(run_limit=5)

    assert [outcome.result for outcome in report.outcomes] == ["COMMENTED", "COMMENTED"]
    assert report.stopped is None


def test_daily_limit_comes_first_when_fewer_clicks_are_left_today_than_the_run_limit(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, daily_limit="2") as world:
        earlier = comment_db.start_comment(
            world.connection, run_id=world.run_id, target_line="x", blog_id="z", log_no="9", started_at="t"
        )
        comment_db.mark_clicked(world.connection, earlier, clicked_at="2026-11-26T00:10:00+09:00", comment="오늘 앞")
        world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"), _line("c_blog", "3"))

        report = world.run(run_limit=5)

        assert [outcome.blog_id for outcome in report.outcomes] == ["a_blog"]
        assert report.stop_kind is FailureKind.LIMIT
        assert world.remaining() == [_line("b_blog", "2"), _line("c_blog", "3")]


def test_visit_cap_counts_from_the_smaller_of_todays_remaining_clicks_and_the_run_limit(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, visits_extra_min="1", visits_extra_ratio="0.0") as world:
        posts = {"a_blog": FakePost(like="on"), "b_blog": FakePost(like="none"), "c_blog": FakePost(mine=True)}
        posts["d_blog"] = FakePost(like="on")
        for blog_id, post in posts.items():
            world.driver.posts[(blog_id, "1")] = post
        world.write_targets(*(_line(blog_id, "1") for blog_id in posts))

        report = world.run(run_limit=1)

        assert len(world.driver.opened) == 2
        assert report.stopped is not None and "여는 글 상한" in report.stopped
        assert world.remaining() == [_line("c_blog", "1"), _line("d_blog", "1")]


def test_declined_comment_does_not_count_toward_the_run_limit(world: World) -> None:
    answers = iter([False, True])
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"), _line("c_blog", "3"))

    report = world.run(confirm=lambda _summary: next(answers), run_limit=1)

    assert [outcome.result for outcome in report.outcomes] == ["DECLINED", "COMMENTED"]
    assert world.remaining() == [_line("a_blog", "1"), _line("c_blog", "3")]


def test_click_that_ends_in_a_failure_still_counts_toward_the_run_limit(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(fail_after_click=True)
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"))

    report = world.run(run_limit=1)

    assert [(outcome.result, outcome.clicked) for outcome in report.outcomes] == [("FAILED", True)]
    assert ("b_blog", "2") not in world.driver.opened


def test_stop_before_clicking_keeps_the_current_and_later_lines(world: World) -> None:
    world.driver.posts[("b_blog", "2")] = FakePost(stop_on_open=True)
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"), _line("c_blog", "3"))

    report = world.run()

    assert report.stop_kind is FailureKind.AUTH
    assert world.remaining() == [_line("b_blog", "2"), _line("c_blog", "3")]
    assert ("c_blog", "3") not in world.driver.opened


def test_stop_after_clicking_removes_the_current_line_and_keeps_the_click_record(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(stop_after_click=True)
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"))

    report = world.run()

    assert report.stop_kind is FailureKind.AUTH
    assert world.remaining() == [_line("b_blog", "2")]
    assert comment_db.clicked_before(world.connection, "a_blog", "1")


def test_two_unknown_failures_in_a_row_stop_the_run_before_the_list_is_emptied(world: World) -> None:
    for blog_id in ("a_blog", "b_blog"):
        world.driver.posts[(blog_id, "1")] = FakePost(fail_on_open=True)
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "1"), _line("c_blog", "1"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "FAILED"]
    assert report.stopped is not None
    assert world.remaining() == [_line("c_blog", "1")]


def test_a_failure_followed_by_a_success_does_not_stop_the_run(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(fail_on_open=True)
    world.driver.posts[("c_blog", "1")] = FakePost(fail_on_open=True)
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "1"), _line("c_blog", "1"), _line("d_blog", "1"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "COMMENTED", "FAILED", "COMMENTED"]


def _list_posts(world: World, *posts: FakePost) -> list[str]:
    lines = []
    for index, post in enumerate(posts):
        blog_id = f"blog{index}"
        world.driver.posts[(blog_id, "1")] = post
        lines.append(_line(blog_id, "1"))
    world.write_targets(*lines)
    return lines


def test_failures_with_only_skips_between_them_stop_the_run(world: World) -> None:
    failing = FakePost(fail_on_open=True)
    lines = _list_posts(world, failing, FakePost(like="on"), failing, FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "SKIPPED", "FAILED"]
    assert report.stop_kind is FailureKind.OTHER
    assert world.remaining() == lines[3:]


def test_a_post_that_passed_every_page_check_starts_the_failure_count_over(world: World) -> None:
    failing = FakePost(fail_on_open=True)
    _list_posts(world, failing, FakePost(), failing, FakePost())

    report = world.run(confirm=lambda _summary: False)

    assert [outcome.result for outcome in report.outcomes] == ["FAILED", "DECLINED", "FAILED", "DECLINED"]
    assert report.stopped is None


@pytest.mark.parametrize(
    ("post", "answer"),
    [(FakePost(like="none"), None), (FakePost(), CommentDraft(comment=None, skip_reason="thin"))],
    ids=["like_area_not_found", "ai_finds_no_body"],
)
def test_three_skips_for_the_same_reason_without_a_comment_stop_the_run_and_keep_the_rest(
    world: World, post: FakePost, answer: CommentDraft | None
) -> None:
    lines = _list_posts(world, post, post, post, post)
    if answer is not None:
        world.caller.answers = [answer, answer, answer, answer]

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "SKIPPED", "SKIPPED"]
    assert report.stop_kind is FailureKind.OTHER
    assert world.remaining() == lines[3:]


def test_comments_that_fail_the_checks_twice_are_one_reason_even_when_the_failed_checks_differ(world: World) -> None:
    too_short = ("짧아요", "짧아요", "짧은 말", "짧은 말", "짧다", "짧다")
    world.caller.answers = [CommentDraft(comment=text, skip_reason=None) for text in too_short]
    lines = _list_posts(world, FakePost(), FakePost(), FakePost(), FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "SKIPPED", "SKIPPED"]
    assert len({outcome.reason for outcome in report.outcomes}) == 3
    assert world.remaining() == lines[3:]


def test_same_reason_skips_are_counted_across_failures_and_other_skips_until_a_comment(world: World) -> None:
    no_like = FakePost(like="none")
    lines = _list_posts(world, no_like, FakePost(fail_on_open=True), no_like, FakePost(like="on"), no_like, FakePost())

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "FAILED", "SKIPPED", "SKIPPED", "SKIPPED"]
    assert report.stopped is not None and "같은 사유(공감 버튼 없음)" in report.stopped
    assert world.remaining() == lines[5:]


def test_a_comment_starts_the_same_reason_skip_count_over(world: World) -> None:
    no_like = FakePost(like="none")
    _list_posts(world, no_like, no_like, FakePost(), no_like, no_like, FakePost())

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
    _list_posts(world, no_like, liked, FakePost(mine=True), no_like, liked, FakePost(comment_count=1000))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED"] * 6
    assert report.stopped is None


def test_posts_skipped_from_the_comment_records_do_not_count_toward_the_same_reason_stop(world: World) -> None:
    _list_posts(world, FakePost(), FakePost(), FakePost(), FakePost())
    for index in range(3):
        earlier = comment_db.start_comment(
            world.connection, run_id=world.run_id, target_line="x", blog_id=f"blog{index}", log_no="1", started_at="t"
        )
        comment_db.mark_clicked(world.connection, earlier, clicked_at="2026-11-20T01:00:00+09:00", comment="앞 댓글")

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "SKIPPED", "SKIPPED", "COMMENTED"]
    assert (report.stopped, world.remaining()) == (None, [])


@pytest.mark.parametrize(
    ("below", "count", "result"), [(50, 49, "COMMENTED"), (50, 50, "SKIPPED")], ids=["just_below", "at_the_setting"]
)
def test_post_is_commented_only_while_its_comment_count_is_below_the_setting(
    write_config: WriteConfig, tmp_path: Path, below: int, count: int, result: str
) -> None:
    with _world(write_config, tmp_path, existing_comments_below=str(below)) as world:
        world.driver.posts[("a_blog", "1")] = FakePost(comment_count=count)
        world.write_targets(_line("a_blog", "1"))

        report = world.run()

        assert report.outcomes[0].result == result


def test_crowded_post_is_skipped_and_removed_before_dwelling_or_calling_the_ai(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(comment_count=world.settings.comment.existing_comments_below)
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert (world.driver.dwelled, world.caller.prompts, world.remaining()) == ([], [], [])


def test_unreadable_comment_count_fails_before_dwelling_or_calling_the_ai(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(comment_count=None)
    world.write_targets(_line("a_blog", "1"))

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
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert reason in (report.outcomes[0].reason or "")


def test_blog_address_whose_latest_post_is_crowded_is_skipped_without_looking_for_another_post(world: World) -> None:
    world.driver.latest["a_blog"] = "77"
    world.driver.posts[("a_blog", "77")] = FakePost(comment_count=world.settings.comment.existing_comments_below)
    world.write_targets(_line("a_blog"))

    report = world.run()

    assert world.driver.opened == [("a_blog", "77")]
    assert report.outcomes[0].result == "SKIPPED"
    assert world.remaining() == []


def test_ai_skip_removes_the_line_without_posting(world: World) -> None:
    world.caller.answers = [CommentDraft(comment=None, skip_reason="heavy")]
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.outcomes[0].result == "SKIPPED"
    assert world.driver.posted == []
    assert world.remaining() == []


def test_usage_limit_from_the_ai_stops_the_run_and_keeps_the_line(world: World) -> None:
    world.caller.answers = [AgentStepError("COMMENT", FailureKind.LIMIT, "여유 있는 계정이 없습니다")]
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"))

    report = world.run()

    assert (report.stop_kind, report.daily_cap) == (FailureKind.LIMIT, False)
    assert world.remaining() == [_line("a_blog", "1"), _line("b_blog", "2")]


def test_declined_comment_keeps_its_line_and_is_not_counted(world: World) -> None:
    world.write_targets(_line("a_blog", "1"))

    report = world.run(confirm=lambda _summary: False)

    assert report.outcomes[0].result == "DECLINED"
    assert world.remaining() == [_line("a_blog", "1")]
    assert comment_db.count_clicks_since(world.connection, "2026-11-26T00:00:00+09:00") == 0


def test_a_declined_draft_still_reaches_the_next_prompt_as_a_recent_comment(world: World) -> None:
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"))

    world.run(confirm=lambda _summary: False)

    assert comment_db.recent_comments(world.connection, 10) == []
    assert _good(1) in world.caller.prompts[1]


def test_recent_clicked_comments_reach_the_prompt(world: World) -> None:
    earlier = comment_db.start_comment(
        world.connection, run_id=world.run_id, target_line="x", blog_id="z", log_no="9", started_at="t"
    )
    comment_db.mark_clicked(world.connection, earlier, clicked_at="2026-11-20T01:00:00+09:00", comment="지난번 댓글")
    world.write_targets(_line("a_blog", "1"))

    world.run()

    assert "- 지난번 댓글" in world.caller.prompts[0]


def test_pauses_fall_between_visits_and_reading_time_stays_in_range(world: World) -> None:
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"), _line("c_blog", "3"))
    config = world.settings.comment

    world.run()

    assert len(world.slept) == 2
    assert all(config.gap_seconds_min <= seconds <= config.gap_seconds_max for seconds in world.slept)
    assert len(world.driver.dwelled) == 3
    assert all(config.read_seconds_min <= seconds <= config.read_seconds_max for seconds in world.driver.dwelled)


def test_missing_list_file_does_nothing(world: World) -> None:
    report = world.run()

    assert (report.list_missing, report.outcomes, world.driver.opened) == (True, [], [])


def test_lines_of_the_blog_are_gone_before_the_click_so_an_interrupted_run_cannot_comment_twice(
    world: World,
) -> None:
    world.driver.posts[("same", "1")] = FakePost(interrupt_after_click=True)
    world.write_targets(_line("same", "1"), _line("same", "2"), _line("other", "3"))

    with pytest.raises(KeyboardInterrupt):
        world.run()

    assert world.remaining() == [_line("other", "3")]
    assert comment_db.clicked_before(world.connection, "same", "1")


def test_list_that_breaks_mid_run_stops_before_clicking(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(break_list_before_click=True)
    world.write_targets(_line("a_blog", "1"), _line("b_blog", "2"))

    report = world.run()

    assert [outcome.result for outcome in report.outcomes] == ["STOPPED"]
    assert report.stopped is not None and "누르지 않았습니다" in report.stopped
    assert world.driver.posted == []
    assert not comment_db.clicked_before(world.connection, "a_blog", "1")


def test_comment_posted_before_a_stop_still_appears_in_the_report(world: World) -> None:
    world.driver.posts[("a_blog", "1")] = FakePost(stop_after_click=True)
    world.write_targets(_line("a_blog", "1"))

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
    world.write_targets(_line("a_blog", "1"))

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
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    outcome = report.outcomes[0]
    assert (outcome.result, outcome.clicked, outcome.posted, outcome.comment) == (result, True, False, _good(1))


def test_empty_list_without_reply_visits_does_not_read_the_banned_expression_rules(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_rules() -> None:
        raise ValueError("금지 표현 파일을 읽지 못했습니다")

    monkeypatch.setattr("blog_auto.commenter.flow.load_comment_rules", broken_rules)
    with _world(write_config, tmp_path, reply_visit_days="0") as world:
        world.write_targets()

        report = world.run()

        assert (report.stopped, report.remaining) == (None, 0)


def _clicked(world: World, blog_id: str, log_no: str, clicked_at: str) -> None:
    earlier = comment_db.start_comment(
        world.connection, run_id=world.run_id, target_line="x", blog_id=blog_id, log_no=log_no, started_at="t"
    )
    comment_db.mark_clicked(world.connection, earlier, clicked_at=clicked_at, comment="앞서 단 댓글")


def test_reply_visits_go_to_each_commenters_latest_post_before_the_list(world: World) -> None:
    world.reply_to("x_blog", "y_blog")
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert world.driver.opened == [("x_blog", "101"), ("y_blog", "102"), ("a_blog", "1")]
    assert [outcome.source for outcome in report.outcomes] == ["REPLY", "REPLY", "LIST"]


def test_reply_visits_ask_for_the_commenters_on_my_blog_within_the_set_days(world: World) -> None:
    world.run()

    assert world.driver.asked == [(OWNER, NOW - timedelta(days=7))]


def test_reply_visit_attempts_are_recorded_as_reply_visits(world: World) -> None:
    world.reply_to("x_blog")
    world.write_targets(_line("a_blog", "1"))

    world.run()

    rows = world.connection.execute("SELECT BLOG_ID, SOURCE FROM comments ORDER BY ID").fetchall()
    assert [tuple(row) for row in rows] == [("x_blog", "REPLY"), ("a_blog", "LIST")]


def test_reply_visits_use_the_daily_limit_first_and_the_list_waits_for_what_is_left(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, daily_limit="2") as world:
        world.reply_to("x_blog", "y_blog")
        world.write_targets(_line("a_blog", "1"))

        report = world.run()

        assert [(outcome.blog_id, outcome.result) for outcome in report.outcomes] == [
            ("x_blog", "COMMENTED"),
            ("y_blog", "COMMENTED"),
        ]
        assert report.daily_cap
        assert world.remaining() == [_line("a_blog", "1")]


def test_reply_visit_that_ends_without_a_click_keeps_the_list_line_of_that_blog(world: World) -> None:
    world.reply_to("x_blog", "y_blog")
    world.driver.posts[("x_blog", "101")] = FakePost(like="on")
    world.write_targets(_line("x_blog"))

    world.run(run_limit=1)

    assert world.remaining() == [_line("x_blog")]


@pytest.mark.parametrize("post", [FakePost(like="on"), FakePost(fail_on_open=True)], ids=["skipped", "failed"])
def test_list_line_of_a_blog_the_reply_visit_already_tried_waits_for_the_next_run(world: World, post: FakePost) -> None:
    world.reply_to("x_blog")
    world.driver.posts[("x_blog", "101")] = post
    world.write_targets(_line("x_blog"), _line("a_blog", "1"))

    world.run()

    assert world.driver.opened == [("x_blog", "101"), ("a_blog", "1")]
    assert world.remaining() == [_line("x_blog")]


def test_reply_visit_click_removes_the_list_lines_of_that_blog(world: World) -> None:
    world.reply_to("x_blog")
    world.write_targets(_line("x_blog", "5"), _line("a_blog", "1"))

    world.run()

    assert world.driver.opened == [("x_blog", "101"), ("a_blog", "1")]
    assert world.remaining() == []


def test_reply_visit_skips_do_not_count_toward_the_same_reason_stop(world: World) -> None:
    world.reply_to("x_blog", "y_blog", "z_blog")
    for number, blog_id in enumerate(("x_blog", "y_blog", "z_blog"), start=1):
        world.driver.posts[(blog_id, str(100 + number))] = FakePost(like="on")
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.stopped is None
    assert [outcome.result for outcome in report.outcomes] == ["SKIPPED", "SKIPPED", "SKIPPED", "COMMENTED"]


def test_reply_visit_failures_still_stop_the_run_and_keep_the_list(world: World) -> None:
    world.reply_to("x_blog", "y_blog")
    world.driver.posts[("x_blog", "101")] = FakePost(fail_on_open=True)
    world.driver.posts[("y_blog", "102")] = FakePost(fail_on_open=True)
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.stopped is not None and "모르는 오류" in report.stopped
    assert world.remaining() == [_line("a_blog", "1")]


def test_admin_list_that_cannot_be_read_is_reported_and_the_list_still_runs(world: World) -> None:
    world.driver.commenters_error = RuntimeError("관리 화면에서 댓글 표를 0개 찾았습니다")
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert report.reply is not None and report.reply.error is not None and "댓글 표" in report.reply.error
    assert [outcome.result for outcome in report.outcomes] == ["COMMENTED"]
    assert report.stopped is None


def test_admin_list_that_lands_on_a_login_screen_stops_everything(world: World) -> None:
    world.driver.commenters_error = CommentStop(FailureKind.AUTH, "로그인 화면으로 넘어갔습니다")
    world.write_targets(_line("a_blog", "1"))

    report = world.run()

    assert (report.stop_kind, report.reply) == (FailureKind.AUTH, None)
    assert (world.driver.opened, world.remaining()) == ([], [_line("a_blog", "1")])


def test_zero_reply_days_does_not_read_the_admin_list(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, reply_visit_days="0") as world:
        world.write_targets(_line("a_blog", "1"))

        report = world.run()

        assert (world.driver.asked, report.reply) == ([], None)
        assert [outcome.result for outcome in report.outcomes] == ["COMMENTED"]


def test_reply_visits_run_even_without_a_list_file(world: World) -> None:
    world.reply_to("x_blog")

    report = world.run()

    assert (report.list_missing, [outcome.result for outcome in report.outcomes]) == (True, ["COMMENTED"])


def test_no_click_left_today_ends_before_opening_the_browser(write_config: WriteConfig, tmp_path: Path) -> None:
    with _world(write_config, tmp_path, daily_limit="1") as world:
        _clicked(world, "z", "9", "2026-11-26T00:10:00+09:00")
        world.reply_to("x_blog")
        world.write_targets(_line("a_blog", "1"))

        report = world.run()

        assert (world.launches, report.outcomes, report.daily_cap) == (0, [], True)
        assert world.remaining() == [_line("a_blog", "1")]


def test_posts_never_opened_neither_wait_for_the_gap_nor_use_up_the_visit_cap(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    with _world(write_config, tmp_path, daily_limit="2", visits_extra_min="0", visits_extra_ratio="0.0") as world:
        world.reply_to("x_blog", "y_blog", "z_blog")
        _clicked(world, "x_blog", "101", "2026-11-25T10:00:00+09:00")
        _clicked(world, "y_blog", "102", "2026-11-25T10:05:00+09:00")
        world.write_targets(_line("a_blog", "1"))
        gap_min = world.settings.comment.gap_seconds_min

        world.run()

        assert world.driver.opened == [("z_blog", "103"), ("a_blog", "1")]
        assert len([seconds for seconds in world.slept if seconds >= gap_min]) == 1


def test_each_latest_post_lookup_waits_a_short_pause_first(world: World) -> None:
    world.reply_to("x_blog", "y_blog")

    world.run()

    short = [seconds for seconds in world.slept if seconds < world.settings.comment.gap_seconds_min]
    assert len(short) == len(world.driver.looked_up) == 2
    assert all(1.5 <= seconds <= 3.5 for seconds in short)
