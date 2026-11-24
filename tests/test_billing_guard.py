import pytest

from blog_auto.agent.billing_guard import BillingGuardError, ensure_no_api_key


def test_passes_when_key_is_absent() -> None:
    environ = {"PATH": "/usr/bin", "HOME": "/home/user"}

    ensure_no_api_key(environ)


@pytest.mark.parametrize("value", ["", "sk-ant-api03-not-a-real-key"])
def test_rejects_when_key_is_present_even_if_empty(value: str) -> None:
    environ = {"ANTHROPIC_API_KEY": value}

    with pytest.raises(BillingGuardError, match="ANTHROPIC_API_KEY"):
        ensure_no_api_key(environ)


def test_rejection_message_does_not_contain_value() -> None:
    environ = {"ANTHROPIC_API_KEY": "sk-ant-api03-secret-value"}

    with pytest.raises(BillingGuardError) as excinfo:
        ensure_no_api_key(environ)

    assert "secret-value" not in str(excinfo.value)
