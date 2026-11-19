"""스타일 샘플 — `blog style extract` 가 남기고 분석 · 유사도 검사가 읽는 남의 글 한 편 (DESIGN §7.7).

샘플은 `style_packs/<팩>/samples/` 에만 둔다 — git 제외, 패턴만 쓴다 (D53).
"""

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from blog_auto.fileio import write_text_atomic

SAMPLES_DIR_NAME = "samples"
# 팩 이름은 폴더 이름 — ASCII 만 (D15). `_template` 같은 밑줄 시작은 예약
PACK_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")

ComponentType = Literal[
    "text",
    "heading",
    "quote",
    "divider",
    "image",
    "image_strip",
    "image_group",
    "sticker",
    "table",
    "link",
    "map",
    "video",
    "other",
]


class SampleLine(BaseModel):
    text: str  # 폭 없는 공백(\u200b)을 뺀 글자 — 빈 줄은 ""
    align: str | None  # left · center · right · justify. 정렬 클래스가 비면 None
    visual_lines: int  # 390px 화면에서 접힌 줄 수 — 빈 줄은 0


class StickerRef(BaseModel):
    pack: str  # 글 화면 data-linkdata 의 packCode
    seq: int

    @property
    def item(self) -> str:
        # 에디터 스티커 패널의 이름표 꼴 — 그림 주소 <팩>/original_<순번> 이 양쪽에서 같다 (docs/POC.md P13)
        return f"{self.pack}-{self.seq}"


class SampleComponent(BaseModel):
    type: ComponentType
    classes: str  # 원래 클래스 — other 를 가를 근거
    lines: list[SampleLine]  # text · heading · quote 의 줄, table 은 칸마다 한 줄
    caption: str | None
    sticker: StickerRef | None  # type 이 sticker 인데 None 이면 식별 정보를 읽지 못함
    links: list[str]


class FontFacts(BaseModel):
    font_size: str
    line_height: str
    paragraph_width: int  # px


class Sample(BaseModel):
    blog_id: str
    log_no: str
    url: str
    title: str | None
    published_at: str | None  # RSS pubDate 원문 — 주소 파일로 읽으면 None
    category: str | None
    extracted_at: str
    viewport_width: int
    font: FontFacts | None
    components: list[SampleComponent]


def pack_dir(packs_dir: Path, name: str) -> Path:
    if not PACK_NAME.match(name):
        raise ValueError(
            f"팩 이름 「{name}」은 쓸 수 없습니다 → 영문 · 숫자 · _ · - 로, 영문이나 숫자로 시작하게 (예: smy375)"
        )
    return packs_dir / name


def samples_dir(packs_dir: Path, name: str) -> Path:
    return pack_dir(packs_dir, name) / SAMPLES_DIR_NAME


def sample_file(directory: Path, log_no: str) -> Path:
    return directory / f"{log_no}.json"


def write_sample(directory: Path, sample: Sample, container_html: str) -> Path:
    """샘플 JSON 과 본문 원문 HTML — 원문이 있으면 다시 방문하지 않고 다시 뽑을 수 있다."""
    write_text_atomic(directory / f"{sample.log_no}.html", container_html)
    path = sample_file(directory, sample.log_no)
    write_text_atomic(path, sample.model_dump_json(indent=2) + "\n")
    return path


def read_sample(path: Path) -> Sample:
    try:
        return Sample.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValidationError) as exc:
        raise ValueError(f"샘플을 읽지 못했습니다: {path} — {exc}") from exc


def load_samples(directory: Path) -> list[Sample]:
    """글번호 순으로 — 이름이 글번호(숫자)인 JSON 만 샘플이다 (sticker_contexts.json 등은 아님)."""
    paths = sorted((path for path in directory.glob("*.json") if path.stem.isdigit()), key=lambda path: int(path.stem))
    return [read_sample(path) for path in paths]


def sample_text(sample: Sample) -> str:
    """독자가 읽는 글자 전부 — 줄 · 표 칸 · 사진 설명. 참고 샘플 겹침 검사(D53)가 대조한다."""
    texts = []
    for component in sample.components:
        texts += [line.text for line in component.lines if line.text]
        if component.caption:
            texts.append(component.caption)
    return "\n".join(texts)


def load_reference_texts(packs_dir: Path) -> tuple[list[tuple[str, str]], list[str]]:
    """모든 팩의 samples/ — (「<팩>/<글번호>」, 글자). 읽지 못한 샘플은 문제 목록으로 (그 샘플만 대조하지 못함)."""
    references: list[tuple[str, str]] = []
    problems: list[str] = []
    for directory in sorted(packs_dir.glob(f"*/{SAMPLES_DIR_NAME}")):
        for path in sorted(path for path in directory.glob("*.json") if path.stem.isdigit()):
            try:
                references.append((f"{directory.parent.name}/{path.stem}", sample_text(read_sample(path))))
            except ValueError as exc:
                problems.append(str(exc))
    return references, problems
