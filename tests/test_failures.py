"""에이전트 실패 분류 — DESIGN §9 의 문구는 그 갈래로, 모르는 문구는 other 로 떨어진다."""

import pytest

from blog_auto.agent.failures import FailureKind, classify_agent_failure


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("You've hit your session limit · resets 5am", FailureKind.LIMIT),
        # [실측] 2026-11-17 blog doctor 의 짧은 호출 결과 문구
        ("You've hit your session limit · resets 4pm (Asia/Seoul)", FailureKind.LIMIT),
        ("Claude AI usage limit reached", FailureKind.LIMIT),
        ("You've reached your weekly limit", FailureKind.LIMIT),
        ("Invalid auth token", FailureKind.AUTH),
        ("OAuth token has expired. Please obtain a new token", FailureKind.AUTH),
        # [실측] 2026-11-17 키 파일에 토큰이 아닌 값 — result · assistant 메시지의 문구
        ("Failed to authenticate. API Error: 401 Invalid bearer token", FailureKind.AUTH),
        ('{"type": "assistant", "error": "authentication_failed"}', FailureKind.AUTH),
        ("error_max_budget_usd", FailureKind.BUDGET),
        # [실측] 2026-11-17 예산 초과 응답의 errors · terminal_reason
        ("Reached maximum budget ($0.0001)", FailureKind.BUDGET),
        ('{"terminal_reason": "budget_exhausted"}', FailureKind.BUDGET),
    ],
)
def test_design_patterns_map_to_their_kind(text: str, expected: FailureKind) -> None:
    """§9 표의 초기 패턴은 그 갈래로 분류된다.

    Given: §9 표의 판별 문구가 든 실패 글
    When: 분류하면
    Then: 표의 갈래
    """
    kind = classify_agent_failure([text])

    assert kind is expected


def test_matching_ignores_case() -> None:
    """CLI 문구의 대소문자가 바뀌어도 같은 갈래다.

    Given: 대문자로 바뀐 인증 실패 문구
    When: 분류하면
    Then: auth
    """
    kind = classify_agent_failure(["OAUTH TOKEN HAS EXPIRED"])

    assert kind is FailureKind.AUTH


@pytest.mark.parametrize("texts", [[], [""], ["Connection reset by peer"]])
def test_unknown_or_empty_text_is_other(texts: list[str]) -> None:
    """경계: 글이 없거나 비었거나 모르는 문구면 other 다.

    Given: 빈 목록 · 빈 문자열 · 패턴에 없는 문구
    When: 분류하면
    Then: other
    """
    kind = classify_agent_failure(texts)

    assert kind is FailureKind.OTHER


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (["usage limit reached", "Invalid auth token"], FailureKind.AUTH),
        (["error_max_budget_usd", "weekly limit"], FailureKind.LIMIT),
    ],
)
def test_broader_stop_wins_when_several_match(texts: list[str], expected: FailureKind) -> None:
    """여러 갈래가 함께 걸리면 더 넓게 멈추는 쪽이 이긴다 — auth(전체 중단) > limit(남은 글 중단) > budget(그 글).

    Given: 두 갈래의 문구가 함께 든 글 (stderr 와 result 처럼 나뉘어 와도 같다)
    When: 분류하면
    Then: 더 넓게 멈추는 갈래
    """
    kind = classify_agent_failure(texts)

    assert kind is expected
