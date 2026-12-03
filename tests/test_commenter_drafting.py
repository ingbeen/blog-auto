from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pydantic import BaseModel

from blog_auto.agent.prompts import render_prompt
from blog_auto.commenter.drafting import (
    COMMENT_PROMPT,
    CUT_MARK,
    PostText,
    body_chars,
    check_comment,
    comment_variables,
    draft_comment,
    load_buddy_message_rules,
    load_comment_rules,
    prompt_body,
)
from blog_auto.config import REPO_ROOT, Settings, StepConfig, load_settings
from blog_auto.models import CommentDraft, CommentSkipReason, ThemeCommentDraft

RULES = load_comment_rules()
BUDDY_RULES = load_buddy_message_rules()
CHARS_MIN = 40
CHARS_MAX = 150
OVERLAP = 15
NO_BODY = PostText(title="제목", body="")

APPROVED_FILE = Path(__file__).parent / "fixtures" / "commenter" / "approved_comments.txt"
APPROVED_PREVIEW = APPROVED_FILE.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize(
    "text", APPROVED_PREVIEW, ids=[f"preview-{index:02d}" for index in range(len(APPROVED_PREVIEW))]
)
def test_comments_the_user_approved_pass_every_check(text: str) -> None:
    reasons = check_comment(
        text, NO_BODY, rules=RULES, chars_min=CHARS_MIN, chars_max=CHARS_MAX, overlap_min_chars=OVERLAP
    )

    assert reasons == []


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("아드님이 육회가 진짜 맛있다고 했다니 귀여워요 ㅎㅎ 고기를 직접 골라 구워 먹는다니 좋네요.", "가족 · 지인"),
        ("논알콜 하이볼도 있어서 술 약한 친구랑 같이 가기에도 좋겠네요. 피자 도우가 얇아 보여요.", "가족 · 지인"),
        ("생일에 이어 이번에도 몰래 준비해 주신 남편분 정말 다정하세요. 케이크가 귀엽네요.", "가족 · 지인"),
        ("어머님도 촉촉하다고 하셨다니 요즘 같은 계절에 잘 맞겠어요. 제형이 신기하네요.", "가족 · 지인"),
        ("저도 여기 가봤는데 비빔모밀이 정말 맛있었어요. 고명이 푸짐한 게 그대로네요.", "가 본 것처럼"),
        ("순두부찌개가 그렇게 칼칼하다니 또 가고 싶어지는 곳이네요. 연탄불 고기도 좋아요.", "가 본 것처럼"),
        ("재방문 의사 백 프로예요! 사장님 센스가 정말 대단하시고 서비스도 푸짐하네요.", "가 본 것처럼"),
        ("@윤순무 님 대학로 동선이 정말 알차네요. 연극 이야기가 궁금해졌어요 정말로요.", "소환(@) · 링크"),
        ("가습기 비교 정말 유용해요. 자세한 건 https://blog.naver.com/example 에도 있어요.", "소환(@) · 링크"),
        ("의자 비교 잘 봤어요! 제 블로그에도 놀러 오세요. 서이추 신청하고 갈게요 감사합니다.", "내 블로그 홍보"),
        ("수능 할인이 11월 25일까지라니 서둘러야겠네요. 패밀리 사이즈가 2만원대라니 좋아요.", "시점 표현"),
        ("오늘 마감이라니 아쉽네요. 키오스크 해피포인트 버튼 하나로 할인되는 게 신기해요.", "시점 표현"),
        ("지금 가면 붕어빵도 있겠네요. 떡볶이 5천원에 야채김밥까지라니 가성비가 좋아요.", "시점 표현"),
    ],
)
def test_expressions_the_user_ruled_out_fail_the_check(text: str, rule: str) -> None:
    reasons = check_comment(text, NO_BODY, rules=RULES, chars_min=20, chars_max=200, overlap_min_chars=OVERLAP)

    assert any(rule in reason for reason in reasons), reasons


SMILE = chr(0x1F60A)
HEART = chr(0x2665)


KEYCAP_ONE = "1" + chr(0xFE0F) + chr(0x20E3)


@pytest.mark.parametrize("symbol", [SMILE, HEART, KEYCAP_ONE], ids=["emoji", "heart_symbol", "keycap"])
def test_emoji_and_decorative_symbols_fail_the_check(symbol: str) -> None:
    text = f"창가 룸이라니 아기 동반으로 가기 편하겠어요{symbol} 방 번호만 알려 주면 된다는 점도 센스 있네요."

    reasons = check_comment(text, NO_BODY, rules=RULES, chars_min=20, chars_max=200, overlap_min_chars=OVERLAP)

    assert any("이모지" in reason for reason in reasons), reasons


@pytest.mark.parametrize("unit", [chr(0x2103), chr(0x33A1), chr(0x00B0)], ids=["celsius", "square_meter", "degree"])
def test_unit_symbols_next_to_numbers_pass(unit: str) -> None:
    text = f"전용 84{unit} 구조를 평면도로 정리해 주셔서 한눈에 들어오네요. 수납 공간 비교도 정말 유용했어요."

    assert check_comment(text, NO_BODY, rules=RULES, chars_min=20, chars_max=200, overlap_min_chars=OVERLAP) == []


def test_one_laughter_mark_passes_and_two_fail() -> None:
    base = "창가 룸이라니 아기 동반으로 가기 편하겠어요. 방 번호만 알려 주면 된다는 점도 센스 있네요"

    def reasons(tail: str) -> list[str]:
        return check_comment(base + tail, NO_BODY, rules=RULES, chars_min=20, chars_max=200, overlap_min_chars=OVERLAP)

    assert reasons(" ㅎㅎ") == []
    assert any("ㅎㅎ" in reason for reason in reasons(" ㅎㅎ ㅋㅋ"))
    assert any("^^" in reason for reason in reasons(" ^^ ㅎㅎ"))


def test_strawberry_is_not_read_as_a_daughter() -> None:
    text = "딸기 케이크가 정말 귀엽고 레터링까지 되는 구성이라니 기념일마다 부담 없이 챙기기 좋겠어요."

    assert check_comment(text, NO_BODY, rules=RULES, chars_min=20, chars_max=200, overlap_min_chars=OVERLAP) == []


def test_comment_at_the_length_limits_passes_and_one_outside_fails() -> None:
    def reasons(length: int) -> list[str]:
        return check_comment(
            "가" * length, NO_BODY, rules=RULES, chars_min=CHARS_MIN, chars_max=CHARS_MAX, overlap_min_chars=OVERLAP
        )

    assert reasons(CHARS_MIN) == []
    assert reasons(CHARS_MAX) == []
    assert any("길이" in reason for reason in reasons(CHARS_MIN - 1))
    assert any("길이" in reason for reason in reasons(CHARS_MAX + 1))


def test_comment_copying_a_body_sentence_fails() -> None:
    post = PostText(title="평화식당", body="양념과 밥을 비벼 먹으면 양념게장이 필요없을 정도의 밥도둑이에요.")
    text = "양념과 밥을 비벼 먹으면 양념게장이 필요없을 정도라니 궁금해지네요. 아구불고기라는 메뉴도 신기해요."

    reasons = check_comment(text, post, rules=RULES, chars_min=20, chars_max=200, overlap_min_chars=OVERLAP)

    assert any("겹칩니다" in reason for reason in reasons)


@dataclass
class FakeCaller:
    responses: list[CommentDraft]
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
        response = self.responses.pop(0)
        assert isinstance(response, output_model)
        return response, f"session-{len(self.prompts)}"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", tmp_path / ".env")


POST = PostText(title="수서역밥집 서래향", body="창가 쪽 개별룸으로 안내해 주셔서 유모차도 방 안에 둘 수 있었어요.")
GOOD = (
    "유모차를 방 안에 둘 수 있는 창가 룸이라니 아기 동반으로 가기 정말 편하겠어요."
    " 방 번호를 일행에게 알려 주면 된다는 점도 좋네요."
)


def test_comment_that_passes_on_the_first_try_is_returned_after_one_call(settings: Settings, tmp_path: Path) -> None:
    caller = FakeCaller([CommentDraft(comment=f"  {GOOD}\n", skip_reason=None)])

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path)

    assert (drafted.comment, drafted.skip_reason, drafted.attempts) == (GOOD, None, 1)


def test_comment_caught_by_the_check_is_rewritten_once_with_the_reasons(settings: Settings, tmp_path: Path) -> None:
    caught = "아드님이 좋아했다니 다행이에요. 유모차를 방 안에 둘 수 있는 창가 룸이라니 편하겠어요."
    caller = FakeCaller([CommentDraft(comment=caught, skip_reason=None), CommentDraft(comment=GOOD, skip_reason=None)])

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path)

    assert (drafted.comment, drafted.attempts) == (GOOD, 2)
    assert "「아드님」" in caller.prompts[1]
    assert "앞 댓글이 걸린 사유" not in caller.prompts[0]


def test_comment_caught_twice_is_given_up_with_the_last_reasons(settings: Settings, tmp_path: Path) -> None:
    caught = "아드님이 좋아했다니 다행이에요. 유모차를 방 안에 둘 수 있는 창가 룸이라니 편하겠어요."
    caller = FakeCaller(
        [CommentDraft(comment=caught, skip_reason=None), CommentDraft(comment=caught, skip_reason=None)]
    )

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path)

    assert drafted.comment is None
    assert drafted.skip_reason is None
    assert any("가족 · 지인" in problem for problem in drafted.problems)


def test_skip_from_the_model_is_returned_without_a_second_call(settings: Settings, tmp_path: Path) -> None:
    caller = FakeCaller([CommentDraft(comment=None, skip_reason="heavy")])

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path)

    assert (drafted.comment, drafted.skip_reason, len(caller.prompts)) == (None, "heavy", 1)


def test_skip_reason_wins_even_when_a_comment_came_with_it(settings: Settings, tmp_path: Path) -> None:
    caller = FakeCaller([CommentDraft(comment=GOOD, skip_reason="heavy")])

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path)

    assert (drafted.comment, drafted.skip_reason, len(caller.prompts)) == (None, "heavy", 1)


def test_empty_answer_without_a_skip_reason_is_asked_again(settings: Settings, tmp_path: Path) -> None:
    caller = FakeCaller([CommentDraft(comment=None, skip_reason=None), CommentDraft(comment=GOOD, skip_reason=None)])

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path)

    assert (drafted.comment, drafted.attempts) == (GOOD, 2)


def test_lines_made_only_of_hashtags_are_left_out_of_the_body_and_its_count() -> None:
    body = "창가 룸이 좋았어요\n#수서역맛집 #개별룸\n끝 줄 #태그 섞인 문장"

    shown = prompt_body(body, chars_max=2000, tail_chars=600)

    assert shown == "창가 룸이 좋았어요\n끝 줄 #태그 섞인 문장"
    assert body_chars(body) == len("창가룸이좋았어요끝줄#태그섞인문장")


def _ten_char_lines(count: int) -> list[str]:
    return [f"줄{index:02d}가나다라마바사" for index in range(count)]


def test_body_at_the_limit_is_passed_whole() -> None:
    lines = _ten_char_lines(5)

    shown = prompt_body("\n".join(lines), chars_max=50, tail_chars=20)

    assert shown == "\n".join(lines)


def test_longer_body_keeps_whole_lines_from_the_start_and_the_end_around_a_cut_mark() -> None:
    lines = _ten_char_lines(10)

    shown = prompt_body("\n".join(lines), chars_max=50, tail_chars=20)

    assert shown.splitlines() == [*lines[:3], CUT_MARK, *lines[-2:]]


def test_a_line_longer_than_its_share_is_cut_inside_the_line_rather_than_dropped() -> None:
    body = "가 " * 40 + "\n" + "나" * 80

    shown = prompt_body(body, chars_max=50, tail_chars=20)

    head, mark, tail = shown.splitlines()
    assert (body_chars(head), mark, tail) == (30, CUT_MARK, "나" * 20)


def test_a_share_already_half_full_stops_at_the_line_boundary_instead_of_cutting_a_line() -> None:
    lines = ["가" * 20, "나" * 15, "다" * 15, "라" * 12]

    shown = prompt_body("\n".join(lines), chars_max=50, tail_chars=20)

    assert shown.splitlines() == ["가" * 20, CUT_MARK, "라" * 12]


def test_one_long_paragraph_still_gives_the_ai_its_start_and_its_end() -> None:
    shown = prompt_body("가" * 1500 + "나" * 1500, chars_max=2000, tail_chars=600)

    assert shown.splitlines() == ["가" * 1400, CUT_MARK, "나" * 600]


def test_a_short_line_beside_a_long_paragraph_does_not_use_up_the_share() -> None:
    body = "안녕하세요\n" + "나" * 3000 + "\n감사합니다"

    lines = prompt_body(body, chars_max=2000, tail_chars=600).splitlines()

    cut = lines.index(CUT_MARK)
    assert (body_chars("\n".join(lines[:cut])), body_chars("\n".join(lines[cut + 1 :]))) == (1400, 600)
    assert (lines[0], lines[-1]) == ("안녕하세요", "감사합니다")


MIDDLE = "양념과 밥을 비벼 먹으면 양념게장이 필요없을 정도의 밥도둑이에요."
COPYING_MIDDLE = "양념과 밥을 비벼 먹으면 양념게장이 필요없을 정도라니 궁금해지네요. 아구불고기라는 메뉴도 신기해요."


def test_long_body_reaches_the_ai_cut_but_the_overlap_check_reads_the_whole_body(
    settings: Settings, tmp_path: Path
) -> None:
    lines = [f"문단{index:03d}가나다라마바사아자차" for index in range(300)]
    lines.insert(150, MIDDLE)
    post = PostText(title="평화식당", body="\n".join(lines))
    caller = FakeCaller(
        [CommentDraft(comment=COPYING_MIDDLE, skip_reason=None), CommentDraft(comment=GOOD, skip_reason=None)]
    )

    drafted = draft_comment(caller, settings, post, recent=[], rules=RULES, raw_dir=tmp_path)

    assert CUT_MARK in caller.prompts[0]
    assert MIDDLE not in caller.prompts[0]
    assert "겹칩니다" in caller.prompts[1]
    assert drafted.comment == GOOD


def test_recent_comments_reach_the_prompt_and_none_is_spelled_out() -> None:
    common = {"chars_min": CHARS_MIN, "chars_max": CHARS_MAX, "banned": "- 금지", "retry_feedback": []}

    with_recent = render_prompt(COMMENT_PROMPT, **comment_variables(POST, recent=["앞 댓글 하나"], **common))
    without = render_prompt(COMMENT_PROMPT, **comment_variables(POST, recent=[], **common))

    assert "- 앞 댓글 하나" in with_recent
    assert "\n없음\n" in without


MESSAGE = "창가 룸 이야기 정말 잘 봤어요ㅎㅎ 우리 서로이웃 해요!"


def _theme(comment: str | None, message: str | None, skip: CommentSkipReason | None = None) -> ThemeCommentDraft:
    return ThemeCommentDraft(comment=comment, skip_reason=skip, buddy_message=message)


def test_neighbor_finding_draft_returns_the_comment_with_its_request_message(
    settings: Settings, tmp_path: Path
) -> None:
    caller = FakeCaller([_theme(GOOD, f"  {MESSAGE}\n")])

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path, buddy_rules=BUDDY_RULES)

    assert (drafted.comment, drafted.buddy_message, drafted.attempts) == (GOOD, MESSAGE, 1)
    assert "## 서로이웃 신청 메시지" in caller.prompts[0]


def test_reply_visit_draft_asks_for_no_request_message(settings: Settings, tmp_path: Path) -> None:
    caller = FakeCaller([CommentDraft(comment=GOOD, skip_reason=None)])

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path)

    assert drafted.buddy_message is None
    assert "서로이웃 신청 메시지" not in caller.prompts[0]


def test_asking_for_mutual_neighbors_is_allowed_only_in_the_request_message() -> None:
    comment_reasons = check_comment(MESSAGE, POST, rules=RULES, chars_min=20, chars_max=80, overlap_min_chars=OVERLAP)
    message_reasons = check_comment(
        MESSAGE, POST, rules=BUDDY_RULES, chars_min=20, chars_max=80, overlap_min_chars=OVERLAP
    )

    assert any("이웃 요청" in reason for reason in comment_reasons)
    assert message_reasons == []


def test_request_message_still_follows_the_other_comment_rules() -> None:
    message = "아드님이랑 가기 좋겠어요. 우리 서로이웃 해요!"

    reasons = check_comment(message, POST, rules=BUDDY_RULES, chars_min=20, chars_max=80, overlap_min_chars=OVERLAP)

    assert any("가족 · 지인" in reason for reason in reasons)


@pytest.mark.parametrize(
    ("first", "reason"),
    [(None, "buddy_message 가 null"), ("서로이웃 해요", "서로이웃 메시지 — 길이 7자")],
    ids=["missing_message", "message_too_short"],
)
def test_comment_with_a_bad_request_message_is_rewritten_with_the_message_reasons(
    settings: Settings, tmp_path: Path, first: str | None, reason: str
) -> None:
    caller = FakeCaller([_theme(GOOD, first), _theme(GOOD, MESSAGE)])

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path, buddy_rules=BUDDY_RULES)

    assert (drafted.comment, drafted.buddy_message, drafted.attempts) == (GOOD, MESSAGE, 2)
    assert reason in caller.prompts[1]


def test_skipped_neighbor_finding_post_has_no_request_message(settings: Settings, tmp_path: Path) -> None:
    caller = FakeCaller([_theme(None, None, skip="heavy")])

    drafted = draft_comment(caller, settings, POST, recent=[], rules=RULES, raw_dir=tmp_path, buddy_rules=BUDDY_RULES)

    assert (drafted.skip_reason, drafted.buddy_message, len(caller.prompts)) == ("heavy", None, 1)
