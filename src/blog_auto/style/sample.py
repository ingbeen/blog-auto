import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from blog_auto.fileio import write_text_atomic

SAMPLES_DIR_NAME = "samples"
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
    text: str
    align: str | None
    visual_lines: int


class StickerRef(BaseModel):
    pack: str
    seq: int

    @property
    def item(self) -> str:
        return f"{self.pack}-{self.seq}"


class SampleComponent(BaseModel):
    type: ComponentType
    classes: str
    lines: list[SampleLine]
    caption: str | None
    sticker: StickerRef | None
    links: list[str]


class FontFacts(BaseModel):
    font_size: str
    line_height: str
    paragraph_width: int


class Sample(BaseModel):
    blog_id: str
    log_no: str
    url: str
    title: str | None
    published_at: str | None
    category: str | None
    extracted_at: str
    viewport_width: int
    font: FontFacts | None
    components: list[SampleComponent]


def pack_dir(packs_dir: Path, name: str) -> Path:
    if not PACK_NAME.match(name):
        raise ValueError(
            f"팩 이름 「{name}」은 쓸 수 없습니다 → 영문 · 숫자 · _ · - 로, 영문이나 숫자로 시작하게 (예: casual)"
        )
    return packs_dir / name


def samples_dir(packs_dir: Path, name: str) -> Path:
    return pack_dir(packs_dir, name) / SAMPLES_DIR_NAME


def sample_file(directory: Path, log_no: str) -> Path:
    return directory / f"{log_no}.json"


def write_sample(directory: Path, sample: Sample, container_html: str) -> Path:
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
    paths = sorted((path for path in directory.glob("*.json") if path.stem.isdigit()), key=lambda path: int(path.stem))
    return [read_sample(path) for path in paths]


def sample_text(sample: Sample) -> str:
    texts = []
    for component in sample.components:
        texts += [line.text for line in component.lines if line.text]
        if component.caption:
            texts.append(component.caption)
    return "\n".join(texts)


def load_reference_texts(packs_dir: Path) -> tuple[list[tuple[str, str]], list[str]]:
    references: list[tuple[str, str]] = []
    problems: list[str] = []
    for directory in sorted(packs_dir.glob(f"*/{SAMPLES_DIR_NAME}")):
        for path in sorted(path for path in directory.glob("*.json") if path.stem.isdigit()):
            try:
                references.append((f"{directory.parent.name}/{path.stem}", sample_text(read_sample(path))))
            except ValueError as exc:
                problems.append(str(exc))
    return references, problems
