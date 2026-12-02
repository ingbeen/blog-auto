from pathlib import Path

import pytest

from blog_auto.gates.banned import CountRule, PatternRule, banned_md, check_banned, load_banned_rules

RULES = load_banned_rules()


def _cliche_rule() -> CountRule:
    rules = [rule for rule in RULES if isinstance(rule, CountRule)]
    assert len(rules) == 1
    return rules[0]


@pytest.mark.parametrize(
    ("text", "hit"),
    [
        ("직접 신청해 보니 생각보다 간단했어요.", "신청해 보니"),
        ("제 후기를 정리해 볼게요.", "제 후기"),
        ("내돈내산으로 가입했습니다.", "내돈내산"),
        ("저희 가족도 받았어요.", "저희 가족"),
    ],
)
def test_fabricated_experience_fails_on_one_hit(text: str, hit: str) -> None:
    reasons = check_banned(text, RULES)

    assert len(reasons) == 1
    assert f"「{hit}」" in reasons[0]


@pytest.mark.parametrize(
    ("text", "hit"),
    [
        ("지금 사야 할 때입니다.", "지금 사야"),
        ("이 상품은 수익 보장이 됩니다.", "수익 보장"),
        ("매수 추천 종목을 알려 드려요.", "매수 추천"),
        ("금리가 급락 임박이라는 전망이 많아요.", "급락 임박"),
    ],
)
def test_investment_advice_fails_on_one_hit(text: str, hit: str) -> None:
    reasons = check_banned(text, RULES)

    assert len(reasons) == 1
    assert f"「{hit}」" in reasons[0]


@pytest.mark.parametrize(
    ("text", "hit"),
    [
        ("일요일 오후, 잘 쉬고 계신가요?", "일요일 오후,"),
        ("주말 잘 보내고 계세요?", "주말 잘 보내"),
        ("월요일 아침이에요. 이번 달 마감부터 볼게요.", "월요일 아침이에요"),
        ("즐거운 연휴 되세요.", "즐거운 연휴"),
    ],
)
def test_dated_greeting_fails_on_one_hit(text: str, hit: str) -> None:
    reasons = check_banned(text, RULES)

    assert len(reasons) == 1
    assert f"「{hit}」" in reasons[0]


@pytest.mark.parametrize(
    "text",
    [
        "주말부부도 월세 세액공제를 받을 수 있어요.",
        "신청은 12월 1일 월요일 오후 6시까지예요.",
        "상담은 평일과 토요일 오전, 공휴일은 쉬어요.",
        "설 연휴에는 납부 마감이 다음 날로 미뤄져요.",
    ],
    ids=["compound_word", "deadline_time", "opening_hours", "holiday_fact"],
)
def test_dates_in_information_are_not_greetings(text: str) -> None:
    assert check_banned(text, RULES) == []


def test_cliches_fail_only_above_the_limit() -> None:
    rule = _cliche_rule()
    phrase = rule.phrases[0]

    at_limit = check_banned(" ".join([phrase] * rule.max_count), RULES)
    over = check_banned(" ".join([phrase] * (rule.max_count + 1)), RULES)

    assert at_limit == []
    assert len(over) == 1
    assert f"{rule.max_count + 1}개" in over[0]


def test_plain_information_passes() -> None:
    text = "국세청 안내에 따르면 신청 기간은 12월 18일까지예요. 홈택스에서 대상인지 먼저 확인해 보세요."

    assert check_banned(text, RULES) == []


def test_prompt_list_is_built_from_the_same_rules() -> None:
    text = banned_md(RULES)

    patterns = [pattern.pattern for rule in RULES if isinstance(rule, PatternRule) for pattern in rule.patterns]
    phrases = [phrase for rule in RULES if isinstance(rule, CountRule) for phrase in rule.phrases]
    assert patterns and phrases
    assert all(f"`{pattern}`" in text for pattern in patterns)
    assert all(phrase in text for phrase in phrases)
    assert f"{_cliche_rule().max_count}개를 넘으면" in text


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('[x]\ndescription = "d"\nseverity = "warn"\npatterns = ["a"]\n', "severity"),
        ('[x]\ndescription = "d"\nseverity = "fail"\npatterns = ["(열린 괄호"]\n', "정규식"),
        ('[x]\ndescription = "d"\nseverity = "count"\nphrases = ["a"]\n', "max_count"),
    ],
    ids=["unknown_severity", "broken_regex", "missing_max_count"],
)
def test_malformed_rules_are_refused(tmp_path: Path, body: str, message: str) -> None:
    path = tmp_path / "banned.toml"
    path.write_text(body, encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        load_banned_rules(path)


TWO_GROUPS = (
    '[kept]\ndescription = "남는 묶음"\nseverity = "fail"\npatterns = ["남음"]\n'
    '[left_out]\ndescription = "빠지는 묶음"\nseverity = "fail"\npatterns = ["빠짐"]\n'
)


def test_rules_can_be_read_without_a_named_group(tmp_path: Path) -> None:
    path = tmp_path / "banned.toml"
    path.write_text(TWO_GROUPS, encoding="utf-8")

    rules = load_banned_rules(path, skip=frozenset({"left_out"}))

    assert [rule.description for rule in rules] == ["남는 묶음"]


def test_leaving_out_a_group_the_file_does_not_have_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "banned.toml"
    path.write_text(TWO_GROUPS, encoding="utf-8")

    with pytest.raises(ValueError, match="빼고 읽으려는 묶음이 없습니다"):
        load_banned_rules(path, skip=frozenset({"promotin"}))
