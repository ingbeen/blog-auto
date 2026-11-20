"""P12 — 08 완료 확인용 시험 글 패키지 (D106). 운영 코드가 아니다.

실제 패키지에 없는 모양 · 이음을 손으로 쓴 블록에 담아 운영 조립(`writer.assemble`)으로 패키지를 만든다 — AI 호출 없음.
이미지는 운영의 그리는 쪽(헤드리스 시스템 크롬 · 임시 프로필, D46)으로 그린다: 제목 카드 · 차트 · 이미지 표 · 일러스트.
스티커는 시험용 말투 팩 `style_packs/p12-test/` 의 매핑을 쓴다 — git 에 넣지 않고 확인이 끝나면 지운다.

  있는 스티커(cafe_001-1) · 패널에 없는 스티커(cafe_001-999 → 미리 확인에서 빠짐) · 매핑 없는 감정(→ 뺌)

실행: uv run python poc/editor_p12_package.py   → poc/out/p12-package-<시각>/ (blog save --post-dir 로 저장)
"""

import json
from datetime import datetime

from editor_common import OUT_DIR, run_stamp

from blog_auto.clock import KST, iso
from blog_auto.config import REPO_ROOT, load_settings
from blog_auto.db.connection import connect
from blog_auto.gates.structure import check_editor_shape
from blog_auto.gates.svg import check_svg
from blog_auto.models import (
    DisclaimerBlock,
    DividerBlock,
    HeadingBlock,
    ImageBlock,
    ListBlock,
    ParagraphBlock,
    PostDraft,
    QuoteBlock,
    Research,
    StickerBlock,
    TableBlock,
)
from blog_auto.publisher.plan import plan_editor
from blog_auto.writer.assemble import ChromePainter, assemble, write_package

TONE = "p12-test"
STICKER_MAP = {
    "emotions": ["반가움", "놀람", "웃김"],
    "map": {
        "반가움": [{"pack": "cafe_001", "item": "cafe_001-1"}],
        "놀람": [{"pack": "cafe_001", "item": "cafe_001-999"}],
    },
}
ILLUSTRATION_INDEX = 5
# 손으로 쓴 시험 그림 — 검사(check_svg)를 통과하는 단순한 도형과 글자
SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540" viewBox="0 0 960 540">
  <rect x="0" y="0" width="960" height="540" fill="#E8E8E8"/>
  <rect x="120" y="170" width="200" height="200" rx="24" fill="#1F3A5F"/>
  <rect x="380" y="170" width="200" height="200" rx="24" fill="#4A90C2"/>
  <rect x="640" y="170" width="200" height="200" rx="24" fill="#F2C14E"/>
  <text x="480" y="460" font-size="36" text-anchor="middle" fill="#333333">시험 일러스트 — 세 단계</text>
</svg>"""


def _p(text: str, align: str = "left") -> ParagraphBlock:
    return ParagraphBlock.model_validate({"type": "paragraph", "text": text, "align": align, "source_ids": []})


def blocks() -> list:
    return [
        _p("[테스트] 08 시험 패키지입니다. 발행하지 않습니다.\n임시저장 흐름을 확인하려고 만든 글이에요."),
        _p("가운데 정렬 문단이에요.", "center"),
        _p("왼쪽으로 되돌린 문단이에요."),
        QuoteBlock(type="quote", text="인용구 첫 줄이에요.\n인용구 둘째 줄이에요.", source_ids=[]),
        _p("인용구 뒤 문단이에요."),
        ImageBlock(
            type="image",
            kind="illustration",
            spec="세 단계",
            alt="세 단계 그림",
            caption="시험 일러스트의 사진 설명이에요",
        ),
        ListBlock(type="list", items=["일러스트 뒤 목록 하나", "일러스트 뒤 목록 둘"], ordered=False, source_ids=[]),
        _p("목록 뒤 문단이에요."),
        ImageBlock(
            type="image", kind="chart", spec="base_rate", alt="기준금리 차트", caption="기준금리 추이 (시험용 캡션)"
        ),
        TableBlock(
            type="table",
            headers=["항목", "내용"],
            rows=[["차트 뒤 표", "에디터 표"], ["캡션", "표 아래 회색 문단"]],
            caption="에디터 표 캡션 (시험)",
            render="native",
            source_ids=[],
        ),
        _p("표 뒤 문단이에요."),
        TableBlock(
            type="table",
            headers=["구분", "값"],
            rows=[["이미지 표", "그림으로 들어감"]],
            caption="이미지 표 캡션 (그림 안)",
            render="image",
            source_ids=[],
        ),
        _p("이미지 표 뒤 문단이에요."),
        StickerBlock(type="sticker", emotion="반가움"),
        _p("스티커 뒤 문단이에요."),
        StickerBlock(type="sticker", emotion="놀람"),
        _p("패널에 없는 스티커 자리 뒤 문단이에요."),
        StickerBlock(type="sticker", emotion="웃김"),
        _p("매핑 없는 스티커 자리 뒤 문단이에요."),
        DividerBlock(type="divider"),
        _p("구분선 뒤 문단이에요."),
        HeadingBlock(type="heading", text="마지막 소제목"),
        _p("소제목 뒤 문단이에요."),
        DisclaimerBlock(type="disclaimer", text="이 글은 임시저장 시험용이에요. 발행하지 않아요."),
    ]


def main() -> None:
    settings = load_settings()
    pack_dir = REPO_ROOT / "style_packs" / TONE
    pack_dir.mkdir(exist_ok=True)
    (pack_dir / "sticker_map.json").write_text(
        json.dumps(STICKER_MAP, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    stamp = run_stamp()
    draft = PostDraft(
        title=f"[테스트] 08 시험 패키지 {stamp}",
        title_candidates=[],
        tags=["시험"],
        summary="임시저장 흐름 시험용 글",
        blocks=blocks(),
    )
    problems = check_editor_shape(draft.blocks) + check_svg(SVG)
    if problems:
        raise SystemExit(f"시험 패키지가 시험한 모양이 아닙니다: {problems}")
    post_dir = OUT_DIR / f"p12-package-{stamp}"
    connection = connect(settings.paths.db_file)
    painter = ChromePainter(settings, connection)
    try:
        assembled = assemble(
            draft,
            research=Research(queries=[], sources=[], facts=[], reader_questions=[], conflicts=[], unverified=[]),
            keyword="시험",
            fmt="policy",
            search_intent="임시저장 흐름 시험",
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
    # 미리 확인에서 빠질 스티커(15 · 17)를 뺀 계획 — 실제 실행과 같아야 한다
    plan = plan_editor(draft.title, assembled.package.blocks, skip={15, 17})
    expected = plan.expected
    if expected is None:
        raise SystemExit(f"계획이 없습니다: {plan.problems}")
    print(f"패키지: {post_dir}")
    print(f"images: {assembled.package.images}")
    print(f"대조 기준(스티커 15 · 17 뺌): 줄 {len(expected.lines)} · 빈 문단 {expected.blanks}")
    print(f"컴포넌트: {dict(expected.components)}")
    print(f"이미지: {expected.images}")


if __name__ == "__main__":
    main()
