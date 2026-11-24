"""글자 비교 · 정리 — 검사 · 저장 전 대조 · 수집이 같은 방식으로 글자를 맞춘다."""

import re

_NON_WORD = re.compile(r"[^0-9A-Za-z가-힣]")


def one_line(text: str) -> str:
    """공백(줄바꿈 포함)을 하나로 줄이고 앞뒤를 뗀다."""
    return " ".join(text.split())


def reader_lines(*texts: str) -> list[str]:
    """독자가 읽는 줄 — 줄마다 `one_line`, 빈 줄은 버린다."""
    return [normalized for text in texts for line in text.split("\n") if (normalized := one_line(line))]


def compact(text: str) -> str:
    """띄어쓰기 · 문장부호를 뺀 대문자 — 키워드끼리 비교할 때."""
    return _NON_WORD.sub("", text).upper()
