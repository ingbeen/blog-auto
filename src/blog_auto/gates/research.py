from collections.abc import Collection

from blog_auto.config import FORMAT_NAMES, Topic
from blog_auto.gates.sources import official_sources
from blog_auto.models import Research
from blog_auto.text import one_line

OFFICIAL_SOURCE_FORMATS: frozenset[Topic] = frozenset({"policy", "realestate"})


def check_research(
    research: Research,
    *,
    fmt: Topic,
    min_queries: int,
    min_sources: int,
    min_official: int,
    official_domains: Collection[str],
) -> list[str]:
    reasons = []
    queries = {one_line(query).lower() for query in research.queries if query.strip()}
    if len(queries) < min_queries:
        reasons.append(
            f"서로 다른 검색어가 {len(queries)}개입니다 — {min_queries}개 이상, 표현 · 조건을 바꿔 검색하세요"
        )
    ids = [source.id for source in research.sources]
    duplicated = sorted({source_id for source_id in ids if ids.count(source_id) > 1})
    if duplicated:
        reasons.append(f"출처 id 가 겹칩니다: {duplicated} — 출처마다 다른 id 를 쓰세요")
    if len(research.sources) < min_sources:
        reasons.append(f"열리는 출처가 {len(research.sources)}개입니다 — {min_sources}개 이상 필요합니다")
    if fmt in OFFICIAL_SOURCE_FORMATS:
        official = official_sources(research.sources, official_domains)
        if len(official) < min_official:
            reasons.append(
                f"{FORMAT_NAMES[fmt]} 글인데 공식 출처(정부 · 공공기관 도메인)가 {len(official)}개입니다 — "
                f"{min_official}개 이상 필요합니다"
            )
    if not research.facts:
        reasons.append("사실(facts)이 하나도 없습니다")
    known = set(ids)
    for number, fact in enumerate(research.facts, start=1):
        unknown = [source_id for source_id in fact.source_ids if source_id not in known]
        if unknown or not fact.source_ids:
            reasons.append(f"사실 {number} 「{fact.claim}」의 출처 연결이 틀렸습니다 (source_ids {fact.source_ids})")
    return reasons
