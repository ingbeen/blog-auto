"""SVG 검사 — 스크립트 · 외부 참조 · 엔티티 · 깨진 XML 을 거른다 (DESIGN §7.3, D41 · D46, docs/POC.md P10)."""

import pytest

from blog_auto.gates.svg import SVG_MAX_BYTES, check_svg

NS = 'xmlns="http://www.w3.org/2000/svg"'
GOOD = (
    f'<svg {NS} viewBox="0 0 960 540"><defs><linearGradient id="g"/></defs>'
    '<rect width="10" height="10" fill="url(#g)"/><text font-family="Pretendard">신청</text></svg>'
)


def test_plain_flat_illustration_passes() -> None:
    """도형 · 문서 안 참조(url(#id)) · 글자만 쓴 SVG 는 통과한다.

    Given: 그라데이션을 #g 로 참조하는 평면 SVG
    When: 검사하면
    Then: 사유 없음
    """
    assert check_svg(GOOD) == []


@pytest.mark.parametrize(
    "svg",
    [
        f"<svg {NS}><script>alert(1)</script></svg>",
        f'<svg {NS}><rect onload="steal()"/></svg>',
        f'<svg {NS}><image href="#a"/></svg>',
        f'<svg {NS} xmlns:xlink="http://www.w3.org/1999/xlink"><use xlink:href="http://evil.example/x.svg#a"/></svg>',
        f'<svg {NS}><rect fill="url(http://evil.example/p)"/></svg>',
        f'<svg {NS}><style>@import "http://evil.example/a.css";</style></svg>',
        f"<svg {NS}><foreignObject><div>html</div></foreignObject></svg>",
        f'<!DOCTYPE svg [<!ENTITY x "y">]><svg {NS}/>',
        "<svg><rect/></svg>",
        f'<svg {NS}><a href="javascript:alert(1)"/></svg>',
        f'<svg {NS}><set attributeName="fill" to="red"/></svg>',
        f"<svg {NS}><rect></svg>",
    ],
    ids=[
        "script",
        "event_attribute",
        "image",
        "external_href",
        "external_url",
        "style_import",
        "foreign_object",
        "entity",
        "no_namespace",
        "javascript",
        "set_animation",
        "broken_xml",
    ],
)
def test_unsafe_or_broken_svg_is_refused(svg: str) -> None:
    """렌더하면 안 되는 SVG 12종은 모두 거부된다 (P10 점검과 같은 목록).

    Given: 위험하거나 깨진 SVG 하나
    When: 검사하면
    Then: 사유가 1개 이상
    """
    assert check_svg(svg) != []


def test_size_limit_is_checked_first() -> None:
    """경계: 상한을 1바이트 넘으면 파싱하지 않고 거부한다.

    Given: 상한 + 1 바이트인 SVG
    When: 검사하면
    Then: 크기 사유 하나
    """
    padding = " " * (SVG_MAX_BYTES + 1 - len(GOOD.encode("utf-8")))
    svg = GOOD.replace("<defs>", f"{padding}<defs>")

    reasons = check_svg(svg)

    assert len(reasons) == 1
    assert "크기" in reasons[0]
