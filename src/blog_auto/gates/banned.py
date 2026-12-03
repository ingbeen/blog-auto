import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from blog_auto.config import REPO_ROOT

BANNED_FILE = REPO_ROOT / "agent" / "rules" / "banned_phrases.toml"
BASIS_PARTICLES = "으로|로|이에요|이예요|예요|입니다|이고|이며|이라|이다|이죠|이었|였|의|에서|에|은|는|까지|부터"
DATE_AS_BASIS = re.compile(
    r"(?:(?:(?P<year>\d{4})[^\S\n]*년[^\S\n]*)?(?<!\d)(?P<month>\d{1,2})[^\S\n]*월[^\S\n]*(?P<day>\d{1,2})[^\S\n]*일"
    r"|(?<!\d)(?P<dot_year>\d{4})[^\S\n]*[./-][^\S\n]*(?P<dot_month>\d{1,2})[^\S\n]*[./-][^\S\n]*"
    r"(?P<dot_day>\d{1,2})(?!\d)\.?)"
    r"(?:[^\S\n]*\([^\S\n]*[월화수목금토일](?:요일)?[^\S\n]*\))?"
    r"[^\S\n]*(?:에[^\S\n]*)?(?:확인[^\S\n]*(?:한[^\S\n]*)?)?(?:기준|현재)"
    rf"(?:(?={BASIS_PARTICLES})|(?![가-힣]))"
)


@dataclass(frozen=True)
class PatternRule:
    description: str
    patterns: tuple[re.Pattern[str], ...]


@dataclass(frozen=True)
class CountRule:
    description: str
    max_count: int
    phrases: tuple[str, ...]


Rule = PatternRule | CountRule


def load_banned_rules(path: Path = BANNED_FILE, *, skip: frozenset[str] = frozenset()) -> tuple[Rule, ...]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"금지 표현 파일을 읽지 못했습니다: {path} — {exc}") from exc
    missing = sorted(skip - data.keys())
    if missing:
        raise ValueError(f"{path} 에 빼고 읽으려는 묶음이 없습니다: {missing}")
    return tuple(_rule(name, section, path) for name, section in data.items() if name not in skip)


def banned_md(rules: tuple[Rule, ...]) -> str:
    lines = []
    for rule in rules:
        if isinstance(rule, PatternRule):
            patterns = ", ".join(f"`{pattern.pattern}`" for pattern in rule.patterns)
            lines.append(f"- {rule.description} — 1건이라도 있으면 실패. 걸리는 꼴(정규식): {patterns}")
        else:
            phrases = ", ".join(rule.phrases)
            lines.append(f"- {rule.description} — 글 전체에서 {rule.max_count}개를 넘으면 실패: {phrases}")
    return "\n".join(lines)


def check_banned(text: str, rules: tuple[Rule, ...]) -> list[str]:
    reasons = []
    for rule in rules:
        if isinstance(rule, PatternRule):
            hits = [match.group(0) for pattern in rule.patterns for match in pattern.finditer(text)]
            if hits:
                reasons.append(
                    f"{rule.description} {len(hits)}건: {_quoted(hits)} → 빼거나 정보 전달 문장으로 바꾸세요"
                )
        else:
            hits = [phrase for phrase in rule.phrases for _ in range(text.count(phrase))]
            if len(hits) > rule.max_count:
                reasons.append(
                    f"{rule.description} {len(hits)}개 (상한 {rule.max_count}): {_quoted(hits)} → 다른 말로 바꾸세요"
                )
    return reasons


def check_written_date(text: str, today: date) -> list[str]:
    hits = [match.group(0) for match in DATE_AS_BASIS.finditer(text) if _is_written_date(match, today)]
    if not hits:
        return []
    return [
        f"쓴 날의 날짜를 기준일로 씀 {len(hits)}건: {_quoted(hits)} → 사람은 다른 날 발행합니다. "
        f"「{today.year}년 {today.month}월 기준」처럼 월까지만 쓰고, 자료 자체의 날짜면 "
        "그 날짜가 무엇의 날짜인지(발표 · 보도 · 마감 · 시각) 출처에 맞는 말을 붙여 쓰세요"
    ]


def _is_written_date(match: re.Match[str], today: date) -> bool:
    year = match.group("year") or match.group("dot_year")
    month = int(match.group("month") or match.group("dot_month"))
    day = int(match.group("day") or match.group("dot_day"))
    return (month, day) == (today.month, today.day) and (year is None or int(year) == today.year)


def _quoted(hits: list[str]) -> str:
    return " · ".join(f"「{hit}」" for hit in hits)


def _rule(name: str, section: Any, path: Path) -> Rule:
    if not isinstance(section, Mapping):
        raise ValueError(f"{path} 의 [{name}] 가 표가 아닙니다")
    description = section.get("description")
    severity = section.get("severity")
    if not isinstance(description, str) or not description:
        raise ValueError(f"{path} 의 [{name}] 에 description 이 없습니다")
    if severity == "fail":
        patterns = section.get("patterns")
        if not isinstance(patterns, list) or not patterns or not all(isinstance(p, str) for p in patterns):
            raise ValueError(f"{path} 의 [{name}] 에 patterns(글자 목록)가 없습니다")
        try:
            return PatternRule(description, tuple(re.compile(pattern) for pattern in patterns))
        except re.error as exc:
            raise ValueError(f"{path} 의 [{name}] 패턴을 정규식으로 읽지 못했습니다 — {exc}") from exc
    if severity == "count":
        max_count = section.get("max_count")
        phrases = section.get("phrases")
        if not isinstance(max_count, int) or isinstance(max_count, bool) or max_count < 0:
            raise ValueError(f"{path} 의 [{name}] 에 max_count(0 이상 정수)가 없습니다")
        if not isinstance(phrases, list) or not phrases or not all(isinstance(p, str) and p for p in phrases):
            raise ValueError(f"{path} 의 [{name}] 에 phrases(글자 목록)가 없습니다")
        return CountRule(description, max_count, tuple(phrases))
    raise ValueError(f"{path} 의 [{name}] severity 는 fail · count 중 하나여야 합니다 (받은 값: {severity!r})")
