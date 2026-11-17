"""과금 가드 — ANTHROPIC_API_KEY 가 «있으면» 값과 무관하게 거부한다 (CLAUDE.md 절대 규칙, D20)."""

import pytest

from blog_auto.agent.billing_guard import BillingGuardError, ensure_no_api_key


def test_passes_when_key_is_absent() -> None:
    """키가 없으면 통과한다.

    Given: ANTHROPIC_API_KEY 가 없는 환경
    When: 가드를 부르면
    Then: 예외가 없다
    """
    environ = {"PATH": "/usr/bin", "HOME": "/home/user"}

    ensure_no_api_key(environ)


@pytest.mark.parametrize("value", ["", "sk-ant-api03-not-a-real-key"])
def test_rejects_when_key_is_present_even_if_empty(value: str) -> None:
    """키가 있으면 빈 값이어도 거부한다 — 경계: 빈 문자열.

    Given: ANTHROPIC_API_KEY 가 (빈 값 포함) 있는 환경
    When: 가드를 부르면
    Then: BillingGuardError
    """
    environ = {"ANTHROPIC_API_KEY": value}

    with pytest.raises(BillingGuardError, match="ANTHROPIC_API_KEY"):
        ensure_no_api_key(environ)


def test_rejection_message_does_not_contain_value() -> None:
    """거부 메시지에 키 값이 실리지 않는다.

    Given: 값이 든 ANTHROPIC_API_KEY
    When: 가드가 거부하면
    Then: 메시지에 그 값이 없다
    """
    environ = {"ANTHROPIC_API_KEY": "sk-ant-api03-secret-value"}

    with pytest.raises(BillingGuardError) as excinfo:
        ensure_no_api_key(environ)

    assert "secret-value" not in str(excinfo.value)
