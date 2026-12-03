from datetime import date
from pathlib import Path

import pytest

from blog_auto.gates.banned import (
    CountRule,
    PatternRule,
    banned_md,
    check_banned,
    check_written_date,
    load_banned_rules,
)

RULES = load_banned_rules()
WRITTEN_ON = date(2026, 12, 3)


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


@pytest.mark.parametrize(
    ("text", "hit"),
    [
        ("티빙 작품 페이지에 등급 표기가 없었어요. 2026년 12월 3일 확인 기준이에요.", "2026년 12월 3일 확인 기준"),
        ("이 글을 쓰는 12월 3일 기준으로 8일 남았습니다.", "12월 3일 기준"),
        ("2026년 12월 3일 현재 국회 의결 여부는 알 수 없어요.", "2026년 12월 3일 현재"),
        ("주요 숫자 (2026년 12월 3일 기준)", "2026년 12월 3일 기준"),
        ("12월 3일(수) 기준 금리는 연 3%예요.", "12월 3일(수) 기준"),
        ("2026. 12. 3. 기준 공시를 봤어요.", "2026. 12. 3. 기준"),
        ("12월 03일 기준으로 정리했어요.", "12월 03일 기준"),
        ("12월 3일에 확인한 기준이에요.", "12월 3일에 확인한 기준"),
        ("표는 12월 3일 현재예요.", "12월 3일 현재"),
        ("신청자는 12월 3일 현재까지 30만 가구예요.", "12월 3일 현재"),
    ],
    ids=[
        "checked_on",
        "short_date",
        "as_of_now",
        "caption",
        "weekday",
        "dotted",
        "zero_padded",
        "checked_by",
        "as_of_now_copula",
        "as_of_now_until",
    ],
)
def test_writing_date_as_the_basis_date_fails(text: str, hit: str) -> None:
    reasons = check_written_date(text, WRITTEN_ON)

    assert len(reasons) == 1
    assert f"「{hit}」" in reasons[0]


@pytest.mark.parametrize(
    "text",
    [
        "2026년 12월 기준으로 정리했어요.",
        "재산세는 6월 1일 기준 소유자에게 나와요.",
        "12월 13일 기준 잔액이 남아요.",
        "12월 31일 기준 보유분이 대상이에요.",
        "2025년 12월 3일 기준 금리는 연 3%였어요.",
        "새 제도는 12월 3일부터 시행돼요.",
        "엔화 환율 (12월 3일 마감 기준 정리)",
        "12월 3일 보도 기준, 예매는 아직이에요.",
        "예매율은 12월 3일 오후 3시 기준이에요.",
        "2026.12.31 기준 잔액",
        "한국은행은 2026년 12월 3일 기준금리를 연 2.5%로 묶었어요.",
        "12월 3일 현재가는 1,000원이에요.",
        "신청 마감: 12월 3일\n현재 신청자는 많아요.",
        "발표 · 12월 3일\n기준금리 · 동결",
    ],
    ids=[
        "month_only",
        "other_day",
        "longer_day",
        "month_end",
        "other_year",
        "today_without_basis",
        "market_close",
        "news_date",
        "snapshot_time",
        "dotted_other_day",
        "policy_rate_compound",
        "current_price_compound",
        "basis_on_next_line",
        "compound_on_next_card_line",
    ],
)
def test_dates_that_are_not_the_writing_date_basis_pass(text: str) -> None:
    assert check_written_date(text, WRITTEN_ON) == []


def test_writing_date_reason_counts_every_hit_and_names_the_month_to_write() -> None:
    text = "2026년 12월 3일 기준 금리예요. 표는 12월 3일 현재예요."

    reasons = check_written_date(text, WRITTEN_ON)

    assert len(reasons) == 1
    assert "2건" in reasons[0]
    assert "「2026년 12월 3일 기준」 · 「12월 3일 현재」" in reasons[0]
    assert "「2026년 12월 기준」" in reasons[0]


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
