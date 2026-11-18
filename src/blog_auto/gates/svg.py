"""SVG 검사 — 에이전트가 낸 일러스트를 렌더해도 되는지 (DESIGN §7.3, D41 · D46). 실패하면 그 이미지만 뺀다."""

import re
from xml.etree import ElementTree

SVG_NS = "http://www.w3.org/2000/svg"
SVG_MAX_BYTES = 200_000
# 정지 이미지에 필요 없고 스크립트 실행 · 외부 불러오기 · 속성 바꿔치기(애니메이션)의 길이 되는 요소
FORBIDDEN_SVG_ELEMENTS = frozenset(
    {
        "script",
        "foreignObject",
        "image",
        "feImage",
        "iframe",
        "object",
        "embed",
        "a",
        "animate",
        "animateMotion",
        "animateTransform",
        "set",
        "audio",
        "video",
    }
)
_URL_REFERENCE = re.compile(r"url\(\s*['\"]?\s*([^)'\"\s]*)", re.IGNORECASE)
_DOCTYPE_OR_ENTITY = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


def check_svg(svg: str) -> list[str]:
    size = len(svg.encode("utf-8"))
    if size > SVG_MAX_BYTES:
        return [f"크기 {size}바이트가 상한 {SVG_MAX_BYTES} 를 넘습니다"]
    # 엔티티 확장(billion laughs) · 외부 엔티티의 길 — 파싱 전에 거부
    if _DOCTYPE_OR_ENTITY.search(svg):
        return ["DOCTYPE · ENTITY 선언이 있습니다"]
    if "javascript:" in svg.lower():
        return ["javascript: 가 있습니다"]
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as exc:
        return [f"XML 로 파싱하지 못했습니다 — {exc}"]
    reasons: list[str] = []
    if root.tag != f"{{{SVG_NS}}}svg":
        reasons.append(f"최상위 요소가 SVG 네임스페이스의 svg 가 아닙니다: {root.tag}")
    for element in root.iter():
        if not element.tag.startswith(f"{{{SVG_NS}}}"):
            reasons.append(f"SVG 가 아닌 요소: {element.tag}")
            continue
        name = _local_name(element.tag)
        if name in FORBIDDEN_SVG_ELEMENTS:
            reasons.append(f"쓰면 안 되는 요소: <{name}>")
        for attribute, value in element.attrib.items():
            attribute_name = _local_name(attribute)
            if attribute_name.lower().startswith("on"):
                reasons.append(f"이벤트 속성: <{name} {attribute_name}>")
            if attribute_name == "href" and not value.startswith("#"):
                reasons.append(f"<{name}> 의 href 가 문서 밖을 가리킵니다: {value}")
            reasons += _url_reasons(value, f"<{name} {attribute_name}>")
        if name == "style" and element.text:
            if "@import" in element.text.lower():
                reasons.append("<style> 에 @import 가 있습니다")
            reasons += _url_reasons(element.text, "<style>")
    return reasons


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _url_reasons(text: str, where: str) -> list[str]:
    return [
        f"{where} 이 외부를 가리킵니다: url({target})"
        for target in _URL_REFERENCE.findall(text)
        if not target.startswith("#")
    ]
