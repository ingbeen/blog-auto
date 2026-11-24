import pytest

from blog_auto.agent.failures import FailureKind, classify_agent_failure


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("You've hit your session limit · resets 5am", FailureKind.LIMIT),
        ("You've hit your session limit · resets 4pm (Asia/Seoul)", FailureKind.LIMIT),
        ("Claude AI usage limit reached", FailureKind.LIMIT),
        ("You've reached your weekly limit", FailureKind.LIMIT),
        ("Invalid auth token", FailureKind.AUTH),
        ("OAuth token has expired. Please obtain a new token", FailureKind.AUTH),
        ("Failed to authenticate. API Error: 401 Invalid bearer token", FailureKind.AUTH),
        ('{"type": "assistant", "error": "authentication_failed"}', FailureKind.AUTH),
        ("error_max_budget_usd", FailureKind.BUDGET),
        ("Reached maximum budget ($0.0001)", FailureKind.BUDGET),
        ('{"terminal_reason": "budget_exhausted"}', FailureKind.BUDGET),
    ],
)
def test_known_failure_phrases_map_to_their_kind(text: str, expected: FailureKind) -> None:
    kind = classify_agent_failure([text])

    assert kind is expected


def test_matching_ignores_case() -> None:
    kind = classify_agent_failure(["OAUTH TOKEN HAS EXPIRED"])

    assert kind is FailureKind.AUTH


@pytest.mark.parametrize("texts", [[], [""], ["Connection reset by peer"]])
def test_unknown_or_empty_text_is_other(texts: list[str]) -> None:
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
    kind = classify_agent_failure(texts)

    assert kind is expected
