"""로그 · 알림 · 실행 폴더에 비밀값이 섞이지 않게 가린다 (DESIGN §10)."""

import re
from collections.abc import Iterable

MASK = "***"
# 짧은 값까지 바꾸면 같은 숫자 · 낱말이 든 본문이 망가짐
MIN_KNOWN_SECRET_LENGTH = 8

_TOKEN_PATTERNS = (
    # Anthropic API 키 · OAuth 토큰
    re.compile(r"sk-ant-[A-Za-z0-9_-]+"),
    # 텔레그램 봇 토큰 — URL 의 `bot<토큰>` 도 잡도록 앞에 단어 경계를 두지 않음
    re.compile(r"(?<![0-9])[0-9]{6,12}:[A-Za-z0-9_-]{30,}"),
    # Authorization 헤더 — 방식 이름(Bearer)은 남김
    re.compile(r"(?i)(?<=bearer )[A-Za-z0-9._~+/=-]+"),
)


def mask_secrets(text: str, known_secrets: Iterable[str] = ()) -> str:
    masked = text
    # 긴 값부터 — 짧은 값이 긴 값의 일부를 먼저 바꾸면 나머지가 남음
    for value in sorted({s for s in known_secrets if len(s) >= MIN_KNOWN_SECRET_LENGTH}, key=len, reverse=True):
        masked = masked.replace(value, MASK)
    for pattern in _TOKEN_PATTERNS:
        masked = pattern.sub(MASK, masked)
    return masked
