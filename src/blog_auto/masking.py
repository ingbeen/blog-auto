import re
from collections.abc import Iterable

MASK = "***"
MIN_KNOWN_SECRET_LENGTH = 8

_TOKEN_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_-]+"),
    re.compile(r"(?<![0-9])[0-9]{6,12}:[A-Za-z0-9_-]{30,}"),
    re.compile(r"(?i)(?<=bearer )[A-Za-z0-9._~+/=-]+"),
)


def mask_secrets(text: str, known_secrets: Iterable[str] = ()) -> str:
    masked = text
    for value in sorted({s for s in known_secrets if len(s) >= MIN_KNOWN_SECRET_LENGTH}, key=len, reverse=True):
        masked = masked.replace(value, MASK)
    for pattern in _TOKEN_PATTERNS:
        masked = pattern.sub(MASK, masked)
    return masked
