import re
from collections.abc import Iterable
from enum import StrEnum

RATE_REJECTED = "rejected"


class FailureKind(StrEnum):
    LIMIT = "limit"
    AUTH = "auth"
    BUDGET = "budget"
    QUALITY = "quality"
    OTHER = "other"


_AUTH_PATTERN = re.compile(
    r"invalid auth token|oauth token has expired|invalid bearer token|failed to authenticate|authentication_failed",
    re.IGNORECASE,
)
_PATTERNS_AFTER_RATE: tuple[tuple[FailureKind, re.Pattern[str]], ...] = (
    (
        FailureKind.LIMIT,
        re.compile(r"hit your session limit|hit your 5-hour limit|usage limit|weekly limit", re.IGNORECASE),
    ),
    (FailureKind.BUDGET, re.compile(r"error_max_budget_usd|budget_exhausted|reached maximum budget", re.IGNORECASE)),
)


def classify_agent_failure(texts: Iterable[str], *, rate_status: str | None) -> FailureKind:
    joined = "\n".join(texts)
    if _AUTH_PATTERN.search(joined):
        return FailureKind.AUTH
    if rate_status == RATE_REJECTED:
        return FailureKind.LIMIT
    for kind, pattern in _PATTERNS_AFTER_RATE:
        if pattern.search(joined):
            return kind
    return FailureKind.OTHER
