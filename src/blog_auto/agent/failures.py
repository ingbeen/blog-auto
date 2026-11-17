"""실패 분류 (DESIGN §9) — 모르는 실패는 other 로 떨어뜨린다."""

import re
from collections.abc import Iterable
from enum import StrEnum


class FailureKind(StrEnum):
    LIMIT = "limit"
    AUTH = "auth"
    BUDGET = "budget"
    QUALITY = "quality"
    OTHER = "other"


# 앞의 갈래가 이김 — 더 넓게 멈추는 쪽이 먼저. 패턴은 실측 원문을 보고 추가함
_AGENT_PATTERNS: tuple[tuple[FailureKind, re.Pattern[str]], ...] = (
    (
        FailureKind.AUTH,
        re.compile(
            r"invalid auth token|oauth token has expired|invalid bearer token|failed to authenticate"
            r"|authentication_failed",
            re.IGNORECASE,
        ),
    ),
    (FailureKind.LIMIT, re.compile(r"hit your session limit|usage limit|weekly limit", re.IGNORECASE)),
    (FailureKind.BUDGET, re.compile(r"error_max_budget_usd|budget_exhausted|reached maximum budget", re.IGNORECASE)),
)


def classify_agent_failure(texts: Iterable[str]) -> FailureKind:
    joined = "\n".join(texts)
    for kind, pattern in _AGENT_PATTERNS:
        if pattern.search(joined):
            return kind
    return FailureKind.OTHER
