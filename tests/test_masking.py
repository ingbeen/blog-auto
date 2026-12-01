import pytest

from blog_auto.masking import MASK, MIN_KNOWN_SECRET_LENGTH, mask_secrets

TELEGRAM_TOKEN = "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw0"


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("키: sk-ant-api03-AbC_dEf-123456 로 요청", "sk-ant-api03-AbC_dEf-123456"),
        ("CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-XyZ987654321", "sk-ant-oat01-XyZ987654321"),
        (f"POST https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage", TELEGRAM_TOKEN),
        ("Authorization: Bearer abc.DEF-123_xyz", "abc.DEF-123_xyz"),
    ],
)
def test_token_shapes_are_masked(text: str, secret: str) -> None:
    masked = mask_secrets(text)

    assert secret not in masked
    assert MASK in masked


def test_bearer_scheme_name_is_kept() -> None:
    text = "Authorization: Bearer abc.DEF-123_xyz"

    masked = mask_secrets(text)

    assert masked == f"Authorization: Bearer {MASK}"


def test_known_secret_values_are_masked() -> None:
    text = "client_secret=abcd1234efgh 요청 실패"

    masked = mask_secrets(text, ["abcd1234efgh"])

    assert masked == f"client_secret={MASK} 요청 실패"


def test_known_values_shorter_than_minimum_are_left_untouched() -> None:
    short = "x" * (MIN_KNOWN_SECRET_LENGTH - 1)
    exact = "y" * MIN_KNOWN_SECRET_LENGTH

    masked = mask_secrets(f"{short} {exact}", [short, exact])

    assert masked == f"{short} {MASK}"


@pytest.mark.parametrize(
    "form",
    ["https://x/y?serviceKey=ab%2Bcd%2Fef%3D%3D+gh", "https://x/y?serviceKey=ab%2Bcd%2Fef%3D%3D%20gh"],
)
def test_a_known_value_is_masked_in_its_url_encoded_forms(form: str) -> None:
    masked = mask_secrets(f"연결 실패: {form}", ["ab+cd/ef== gh"])

    assert masked == f"연결 실패: https://x/y?serviceKey={MASK}"


def test_longer_known_value_is_masked_before_its_prefix() -> None:
    text = "token=abcdefgh1234"

    masked = mask_secrets(text, ["abcdefgh", "abcdefgh1234"])

    assert masked == f"token={MASK}"


def test_text_without_secrets_is_unchanged() -> None:
    text = (
        '{"usage": {"input_tokens": 1234, "cache_read_input_tokens": 56}, '
        '"session_id": "4f1c2d3e-5a6b-7c8d-9e0f-112233445566", "result": "기준금리는 연 2.50% 입니다"}'
    )

    masked = mask_secrets(text, [])

    assert masked == text
