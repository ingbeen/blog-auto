import re

_NON_WORD = re.compile(r"[^0-9A-Za-z가-힣]")


def one_line(text: str) -> str:
    return " ".join(text.split())


def reader_lines(*texts: str) -> list[str]:
    return [normalized for text in texts for line in text.split("\n") if (normalized := one_line(line))]


def compact(text: str) -> str:
    return _NON_WORD.sub("", text).upper()
