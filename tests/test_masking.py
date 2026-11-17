"""마스킹 — 토큰 형태와 알려 준 비밀값은 가리고, 그 밖의 글은 건드리지 않는다 (DESIGN §10)."""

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
    """토큰 형태 문자열은 알려 주지 않아도 가린다.

    Given: Anthropic 키 · OAuth 토큰 · URL 안의 텔레그램 봇 토큰 · Bearer 토큰이 든 글
    When: 마스킹하면
    Then: 그 토큰이 남지 않는다
    """
    masked = mask_secrets(text)

    assert secret not in masked
    assert MASK in masked


def test_bearer_scheme_name_is_kept() -> None:
    """Bearer 는 값만 가리고 방식 이름은 남긴다.

    Given: Authorization 헤더 한 줄
    When: 마스킹하면
    Then: "Bearer ***" 꼴이 된다
    """
    text = "Authorization: Bearer abc.DEF-123_xyz"

    masked = mask_secrets(text)

    assert masked == f"Authorization: Bearer {MASK}"


def test_known_secret_values_are_masked() -> None:
    """알려 준 비밀값(.env 값 등)은 형태와 무관하게 가린다.

    Given: 토큰 형태가 아닌 비밀값이 든 오류 문장
    When: 그 값을 알려 주고 마스킹하면
    Then: 값만 바뀐다
    """
    text = "client_secret=abcd1234efgh 요청 실패"

    masked = mask_secrets(text, ["abcd1234efgh"])

    assert masked == f"client_secret={MASK} 요청 실패"


def test_known_values_shorter_than_minimum_are_left_untouched() -> None:
    """경계: 최소 길이보다 1자 짧은 값은 바꾸지 않고, 정확히 최소 길이인 값은 바꾼다.

    Given: 최소 길이 - 1 자와 최소 길이 자의 값
    When: 둘 다 알려 주고 마스킹하면
    Then: 짧은 값만 남는다
    """
    short = "x" * (MIN_KNOWN_SECRET_LENGTH - 1)
    exact = "y" * MIN_KNOWN_SECRET_LENGTH

    masked = mask_secrets(f"{short} {exact}", [short, exact])

    assert masked == f"{short} {MASK}"


def test_longer_known_value_is_masked_before_its_prefix() -> None:
    """한 값이 다른 값의 앞부분이어도 긴 값이 통째로 가려진다.

    Given: "abcdefgh" 와 "abcdefgh1234" 두 비밀값
    When: 마스킹하면
    Then: 긴 값의 꼬리("1234")가 남지 않는다
    """
    text = "token=abcdefgh1234"

    masked = mask_secrets(text, ["abcdefgh", "abcdefgh1234"])

    assert masked == f"token={MASK}"


def test_text_without_secrets_is_unchanged() -> None:
    """비밀값이 없는 글은 그대로다 — 사용량 숫자 · 세션 UUID · 한글 본문.

    Given: 에이전트 응답 꼴의 JSON 문자열
    When: 마스킹하면
    Then: 한 글자도 바뀌지 않는다
    """
    text = (
        '{"usage": {"input_tokens": 1234, "cache_read_input_tokens": 56}, '
        '"session_id": "4f1c2d3e-5a6b-7c8d-9e0f-112233445566", "result": "기준금리는 연 2.50% 입니다"}'
    )

    masked = mask_secrets(text, [])

    assert masked == text
