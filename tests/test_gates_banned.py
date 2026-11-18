"""금지 표현 — 경험 꾸며내기 · 투자 권유는 1건이라도, 상투어는 상한을 넘으면 실패 (DESIGN §7.3, D04 · D06)."""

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
    """1인칭 경험을 지어낸 표현은 1건이라도 실패다 (D04).

    Given: 경험 꾸며내기 표현이 한 번 든 문장
    When: 검사하면
    Then: 사유 하나, 걸린 글자를 보여 준다
    """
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
    """투자 권유 · 수익 보장 · 시세 예측은 1건이라도 실패다 (D06).

    Given: 투자 권유 표현이 한 번 든 문장
    When: 검사하면
    Then: 사유 하나, 걸린 글자를 보여 준다
    """
    reasons = check_banned(text, RULES)

    assert len(reasons) == 1
    assert f"「{hit}」" in reasons[0]


def test_cliches_fail_only_above_the_limit() -> None:
    """경계: 상투어는 상한 개수까지는 통과, 하나 더 쓰면 실패다.

    Given: 상투어 하나를 상한만큼 쓴 글과 상한 + 1 만큼 쓴 글
    When: 검사하면
    Then: 앞은 통과, 뒤는 사유에 개수가 보인다
    """
    rule = _cliche_rule()
    phrase = rule.phrases[0]

    at_limit = check_banned(" ".join([phrase] * rule.max_count), RULES)
    over = check_banned(" ".join([phrase] * (rule.max_count + 1)), RULES)

    assert at_limit == []
    assert len(over) == 1
    assert f"{rule.max_count + 1}개" in over[0]


def test_plain_information_passes() -> None:
    """기관을 밝힌 정보 전달 문장은 걸리지 않는다 — 오탐 방지.

    Given: 1인칭 · 권유 없는 안내 문장
    When: 검사하면
    Then: 사유 없음
    """
    text = "국세청 안내에 따르면 신청 기간은 12월 18일까지예요. 홈택스에서 대상인지 먼저 확인해 보세요."

    assert check_banned(text, RULES) == []


def test_prompt_list_is_built_from_the_same_rules() -> None:
    """작성 프롬프트의 「피할 표현」은 검사와 같은 파일에서 나온다 — 패턴 · 상투어가 모두 실린다.

    Given: 저장소의 banned_phrases.toml
    When: 프롬프트용 목록을 만들면
    Then: 모든 정규식과 상투어, 상투어 상한이 들어 있다
    """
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
    """금지 표현 파일이 잘못되면 조용히 건너뛰지 않고 ValueError 로 멈춘다 — 검사가 빈 채로 돌지 않게.

    Given: 모르는 severity · 깨진 정규식 · max_count 없는 표
    When: 읽으면
    Then: ValueError, 무엇이 잘못됐는지 보인다
    """
    path = tmp_path / "banned.toml"
    path.write_text(body, encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        load_banned_rules(path)
