"""금지 표현 — `agent/rules/banned_phrases.toml` 을 작성 프롬프트와 이 검사가 같이 읽는다 (DESIGN §7.3)."""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from blog_auto.config import REPO_ROOT

BANNED_FILE = REPO_ROOT / "agent" / "rules" / "banned_phrases.toml"


@dataclass(frozen=True)
class PatternRule:
    """1건이라도 있으면 실패 (경험 꾸며내기 · 투자 권유)."""

    description: str
    patterns: tuple[re.Pattern[str], ...]


@dataclass(frozen=True)
class CountRule:
    """글 전체에서 max_count 개를 넘으면 실패 (상투어)."""

    description: str
    max_count: int
    phrases: tuple[str, ...]


Rule = PatternRule | CountRule


def load_banned_rules(path: Path = BANNED_FILE) -> tuple[Rule, ...]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"금지 표현 파일을 읽지 못했습니다: {path} — {exc}") from exc
    return tuple(_rule(name, section, path) for name, section in data.items())


def banned_md(rules: tuple[Rule, ...]) -> str:
    """작성 프롬프트의 「피할 표현」 — 검사와 같은 목록을 사람이 읽는 꼴로."""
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
