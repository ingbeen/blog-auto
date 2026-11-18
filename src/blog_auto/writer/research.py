"""리서치 — 프롬프트 변수와, 열리지 않는 출처를 뺀 리서치 (DESIGN §7.2 · §7.3)."""

from collections.abc import Collection, Mapping, Sequence
from datetime import date
from typing import Any

from blog_auto.config import Topic
from blog_auto.gates.sources import UrlCheck
from blog_auto.models import Research

STEP_RESEARCH = "RESEARCH"


def research_variables(
    *,
    today: date,
    keyword: str,
    fmt: Topic,
    search_intent: str,
    official_domains: Collection[str],
    retry_feedback: Sequence[str],
) -> dict[str, Any]:
    return {
        "today": today.isoformat(),
        "keyword": keyword,
        "format": fmt,
        "search_intent": search_intent,
        "official_domains": ", ".join(official_domains),
        "retry_feedback": "\n".join(f"- {reason}" for reason in retry_feedback),
    }


def drop_dead_sources(research: Research, checks: Mapping[str, UrlCheck]) -> tuple[Research, list[str]]:
    """열리지 않는 출처(404 · 410 · 접속 불가)를 빼고, 그 출처에만 기댄 사실도 뺀다. (정리된 리서치, 뺀 것 설명)."""
    dead = {source.id: checks[str(source.url)] for source in research.sources if checks[str(source.url)].is_dead}
    if not dead:
        return research, []
    removed = [f"출처 {source_id} 를 뺌 — {check.status} ({check.detail})" for source_id, check in dead.items()]
    facts = []
    for fact in research.facts:
        kept = [source_id for source_id in fact.source_ids if source_id not in dead]
        if fact.source_ids and not kept:
            removed.append(f"사실 「{fact.claim}」을 뺌 — 근거 출처가 모두 열리지 않음")
            continue
        facts.append(fact.model_copy(update={"source_ids": kept}))
    sources = [source for source in research.sources if source.id not in dead]
    return research.model_copy(update={"sources": sources, "facts": facts}), removed
