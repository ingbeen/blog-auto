"""리서치 검사 — 검색어 다양성 · 출처 수 · 정책 글의 공식 출처 · 사실의 출처 연결 (DESIGN §7.3, D31).

실패하면 리서치를 1회 다시 한다. 열리지 않는 출처는 이 검사 전에 뺀다 — 뺀 뒤의 개수로 센다.
"""

from collections.abc import Collection

from blog_auto.config import Topic
from blog_auto.gates.sources import official_sources
from blog_auto.models import Research
from blog_auto.text import one_line


def check_research(
    research: Research,
    *,
    fmt: Topic,
    min_queries: int,
    min_sources: int,
    policy_min_official: int,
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
    if fmt == "policy":
        official = official_sources(research.sources, official_domains)
        if len(official) < policy_min_official:
            reasons.append(
                f"정책 글인데 공식 출처(정부 · 공공기관 도메인)가 {len(official)}개입니다 — "
                f"{policy_min_official}개 이상 필요합니다"
            )
    if not research.facts:
        reasons.append("사실(facts)이 하나도 없습니다")
    known = set(ids)
    for number, fact in enumerate(research.facts, start=1):
        unknown = [source_id for source_id in fact.source_ids if source_id not in known]
        if unknown or not fact.source_ids:
            reasons.append(f"사실 {number} 「{fact.claim}」의 출처 연결이 틀렸습니다 (source_ids {fact.source_ids})")
    return reasons
