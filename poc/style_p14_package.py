"""P14 — 스티커 · 이미지 가운데 정렬(D57)과 팩 탭 넘김을 실제 에디터에서 확인할 시험 글 패키지. 운영 코드가 아니다.

손으로 쓴 블록을 운영 조립(`writer.assemble`)으로 패키지로 만든다 — AI 호출 없음. 그림은 운영의 그리는 쪽(D46).
스티커는 실제 말투 팩 `smy375` 의 매핑 — 「강조」(clip_001, 탭 줄 맨 오른쪽) 다음 「웃김」(motion2d_01, 맨 왼쪽)이라
오른쪽 탭을 누른 뒤 왼쪽 탭을 눌러야 한다 (docs/POC.md P13 의 넘김 줄).

실행: uv run python poc/style_p14_package.py   → poc/out/p14-package-<시각>/ (blog save --post-dir … --confirm)
"""

from datetime import datetime

from editor_common import OUT_DIR, run_stamp

from blog_auto.clock import KST, iso
from blog_auto.config import load_settings
from blog_auto.db.connection import connect
from blog_auto.gates.structure import check_editor_shape
from blog_auto.gates.svg import check_svg
from blog_auto.models import (
    HeadingBlock,
    ImageBlock,
    ParagraphBlock,
    PostDraft,
    Research,
    StickerBlock,
)
from blog_auto.publisher.plan import plan_editor
from blog_auto.writer.assemble import ChromePainter, assemble, write_package

TONE = "smy375"
ILLUSTRATION_INDEX = 9
SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540" viewBox="0 0 960 540">
  <rect x="0" y="0" width="960" height="540" fill="#E8E8E8"/>
  <rect x="120" y="170" width="200" height="200" rx="24" fill="#1F3A5F"/>
  <rect x="380" y="170" width="200" height="200" rx="24" fill="#4A90C2"/>
  <rect x="640" y="170" width="200" height="200" rx="24" fill="#F2C14E"/>
  <text x="480" y="460" font-size="36" text-anchor="middle" fill="#333333">시험 일러스트 — 가운데 정렬</text>
</svg>"""


def _p(text: str) -> ParagraphBlock:
    return ParagraphBlock.model_validate({"type": "paragraph", "text": text, "align": "left", "source_ids": []})


def blocks() -> list:
    return [
        _p(
            "[테스트] 09 정렬 시험 패키지입니다. 발행하지 않습니다.\n"
            "스티커와 이미지가 가운데로 들어가는지 보려고 만든 글이에요."
        ),
        StickerBlock(type="sticker", emotion="반가움"),
        _p("반가움 스티커 뒤 문단이에요."),
        ImageBlock(type="image", kind="chart", spec="base_rate", alt="기준금리 차트", caption="기준금리 추이 (시험용)"),
        _p("차트 뒤 문단이에요."),
        StickerBlock(type="sticker", emotion="강조"),
        _p("강조 스티커 뒤 문단이에요. 이 스티커는 탭 줄 맨 오른쪽 팩이에요."),
        StickerBlock(type="sticker", emotion="웃김"),
        _p("웃김 스티커 뒤 문단이에요. 이 스티커는 탭 줄 맨 왼쪽 팩이에요."),
        ImageBlock(type="image", kind="illustration", spec="세 단계", alt="세 단계 그림", caption="시험 일러스트 설명"),
        _p("일러스트 뒤 문단이에요."),
        HeadingBlock(type="heading", text="마지막 소제목"),
        _p("소제목 뒤 문단이에요."),
        StickerBlock(type="sticker", emotion="마무리"),
        _p("마무리 스티커 뒤 문단이에요. 본문은 왼쪽 정렬 그대로예요."),
    ]


def main() -> None:
    settings = load_settings()
    stamp = run_stamp()
    draft = PostDraft(
        title=f"[테스트] 09 정렬 시험 {stamp}",
        title_candidates=[],
        tags=["시험"],
        summary="스티커 · 이미지 가운데 정렬 시험용 글",
        blocks=blocks(),
    )
    problems = check_editor_shape(draft.blocks) + check_svg(SVG)
    if problems:
        raise SystemExit(f"시험 패키지가 시험한 모양이 아닙니다: {problems}")
    post_dir = OUT_DIR / f"p14-package-{stamp}"
    connection = connect(settings.paths.db_file)
    painter = ChromePainter(settings, connection)
    try:
        assembled = assemble(
            draft,
            research=Research(queries=[], sources=[], facts=[], reader_questions=[], conflicts=[], unverified=[]),
            keyword="시험",
            fmt="policy",
            search_intent="스티커 · 이미지 가운데 정렬 시험",
            tone=TONE,
            variation={},
            svgs={ILLUSTRATION_INDEX: SVG},
            omitted={},
            painter=painter,
            post_dir=post_dir,
            today=datetime.now(KST).date(),
            created_at=iso(datetime.now(KST)),
        )
    finally:
        painter.close()
        connection.close()
    write_package(
        assembled,
        post_dir,
        category=settings.blog.categories["policy"],
        should_fix=(),
        dismissed_numbers=(),
        notes=(),
        rewrites=0,
    )
    plan = plan_editor(draft.title, assembled.package.blocks)
    if plan.expected is None:
        raise SystemExit(f"계획이 없습니다: {plan.problems}")
    print(f"패키지: {post_dir}")
    print(f"동작 끝 정렬: {[action for action in plan.actions if type(action).__name__ == 'AlignPicture']}")
    print(f"컴포넌트: {dict(plan.expected.components)}")


if __name__ == "__main__":
    main()
