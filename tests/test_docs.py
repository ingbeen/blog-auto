import re
from pathlib import Path

import pytest

from blog_auto.config import DEFAULT_LOCAL_FILE, REPO_ROOT

LOCAL_ONLY = {DEFAULT_LOCAL_FILE.relative_to(REPO_ROOT).as_posix()}
INDEX = REPO_ROOT / "CLAUDE.md"
SETUP = REPO_ROOT / "docs" / "SETUP.md"
DOCS = sorted((REPO_ROOT / "docs").glob("*.md"))
RULES = sorted((REPO_ROOT / ".claude" / "rules").glob("*.md"))
DOCS_WITH_LINKS = [
    INDEX,
    REPO_ROOT / "README.md",
    *DOCS,
    *RULES,
    REPO_ROOT / "style_packs" / "_template" / "README.md",
    REPO_ROOT / "assets" / "fonts" / "README.md",
]
HANDOFFS = sorted((REPO_ROOT / "handoff").glob("*.md"))
MESSAGE_SOURCES = [*sorted((REPO_ROOT / "src").rglob("*.py")), *sorted((REPO_ROOT / "scripts").glob("*.sh"))]
INDEX_ROW = re.compile(r"^\| `(docs/[\w-]+\.md)` \|", re.M)
REPO_PATH = re.compile(
    r"(?<![\w/~.])(?:\.claude/rules|docs|src|agent|config|scripts|style_packs|templates|tests|prompts|handoff|assets)"
    r"/[\w./-]*\w\.(?:md|py|toml|sh|json|html)"
)
TITLE_POINTER = re.compile(
    r"`?((?:\.claude/rules|docs|agent|style_packs|handoff)/[\w./-]*\w\.md|CLAUDE\.md|README\.md)`?\s?「([^」\n]+)」"
)
FENCED_BLOCK = re.compile(r"^```.*?^```", re.M | re.S)
HEADING = re.compile(r"^#{1,6} (?:\d+(?:\.\d+)*(?:~\d+)?\.? )?(.+?)\s*$", re.M)
TABLE_FIRST_CELL = re.compile(r"^\| ([^|\n]+?) \|", re.M)
SETUP_POINTER = re.compile(r"docs/SETUP\.md`? (?:§(\d+)(?: ~ (\d+))?|「([^」]+)」)")
SETUP_HEADING = re.compile(r"^#{2,3} (?:(\d+)(?:~(\d+))?\. )?(.+)$", re.M)
DESIGN = REPO_ROOT / "docs" / "DESIGN.md"
DESIGN_HEADING = re.compile(r"^#{2,3} (\d+(?:\.\d+)?)\.? ", re.M)
SECTION_IN_DESIGN = re.compile(r"(SETUP(?:\.md)?`?\s*)?§\s*(\d+(?:\.\d+)?)")
DESIGN_POINTER = re.compile(r"DESIGN(?:\.md)?`?\s*§\s*(\d+(?:\.\d+)?)")
OLD_NUMBER = re.compile(r"\b(?:D\d{2,3}|P\d{1,2})\b")
DECISION_DATE = re.compile(r"\d{4}-\d{2}-\d{2} 확정")
REPO_TEXTS = [
    *DOCS_WITH_LINKS,
    REPO_ROOT / ".gitignore",
    REPO_ROOT / "config" / "config.toml",
    *MESSAGE_SOURCES,
    *sorted((REPO_ROOT / "agent").rglob("*.md")),
    *sorted((REPO_ROOT / "style_packs").rglob("*.md")),
    *sorted((REPO_ROOT / "style_packs").glob("*/profile.json")),
    *sorted((REPO_ROOT / "templates").glob("*.html")),
    *sorted((REPO_ROOT / "tests").glob("*.py")),
    *HANDOFFS,
]


def index_section() -> str:
    return INDEX.read_text(encoding="utf-8").split("## 문서 색인", 1)[1].split("\n## ", 1)[0]


def setup_sections() -> tuple[set[int], set[str]]:
    numbers: set[int] = set()
    titles: set[str] = set()
    for first, last, title in SETUP_HEADING.findall(SETUP.read_text(encoding="utf-8")):
        if first:
            numbers |= set(range(int(first), int(last or first) + 1))
        titles.add(title.strip())
    return numbers, titles


def has_title(doc: Path, title: str) -> bool:
    if not doc.is_file():
        return False
    text = FENCED_BLOCK.sub("", doc.read_text(encoding="utf-8"))
    terms = {part.strip() for cell in TABLE_FIRST_CELL.findall(text) for part in cell.split("·")}
    return title in terms or any(
        heading == title or heading.startswith(f"{title} ") for heading in HEADING.findall(text)
    )


def test_index_lists_exactly_the_docs_in_the_docs_folder() -> None:
    indexed = set(INDEX_ROW.findall(index_section()))

    assert indexed
    assert indexed == {f"docs/{path.name}" for path in DOCS}


@pytest.mark.parametrize(
    "doc", DOCS_WITH_LINKS, ids=[path.relative_to(REPO_ROOT).as_posix() for path in DOCS_WITH_LINKS]
)
def test_repo_paths_named_in_a_doc_exist(doc: Path) -> None:
    named = set(REPO_PATH.findall(doc.read_text(encoding="utf-8")))

    missing = sorted(path for path in named - LOCAL_ONLY if not (REPO_ROOT / path).exists())

    assert missing == []


def test_titles_named_after_a_doc_path_exist_in_that_doc() -> None:
    pointers = [
        (source.relative_to(REPO_ROOT).as_posix(), target, title)
        for source in [*DOCS_WITH_LINKS, *HANDOFFS, *MESSAGE_SOURCES]
        for target, title in TITLE_POINTER.findall(source.read_text(encoding="utf-8"))
    ]

    missing = [pointer for pointer in pointers if not has_title(REPO_ROOT / pointer[1], pointer[2])]

    assert pointers
    assert missing == []


def test_paths_that_docs_may_name_without_the_file_are_ignored_by_git() -> None:
    ignored = set((REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())

    assert LOCAL_ONLY <= ignored


def test_setup_sections_pointed_to_by_messages_and_docs_exist() -> None:
    numbers, titles = setup_sections()
    pointers = [
        (source.name, match)
        for source in [*MESSAGE_SOURCES, *DOCS_WITH_LINKS]
        for match in SETUP_POINTER.findall(source.read_text(encoding="utf-8"))
    ]

    missing = [
        (name, first or title)
        for name, (first, last, title) in pointers
        if (title and title not in titles) or (first and not set(range(int(first), int(last or first) + 1)) <= numbers)
    ]

    assert any(name.endswith(".py") for name, _ in pointers)
    assert missing == []


def test_no_decision_or_poc_numbers_are_left_in_the_repo() -> None:
    found = [
        (path.relative_to(REPO_ROOT).as_posix(), number)
        for path in REPO_TEXTS
        for number in OLD_NUMBER.findall(path.read_text(encoding="utf-8"))
    ]

    assert found == []


def test_no_decision_dates_are_left_in_the_repo() -> None:
    found = [
        (path.relative_to(REPO_ROOT).as_posix(), date)
        for path in REPO_TEXTS
        for date in DECISION_DATE.findall(path.read_text(encoding="utf-8"))
    ]

    assert found == []


def test_design_sections_pointed_to_exist() -> None:
    design = DESIGN.read_text(encoding="utf-8")
    sections = set(DESIGN_HEADING.findall(design))
    pointed = {section for other, section in SECTION_IN_DESIGN.findall(design) if not other} | {
        section
        for path in REPO_TEXTS
        if path != DESIGN
        for section in DESIGN_POINTER.findall(path.read_text(encoding="utf-8"))
    }

    assert sections
    assert pointed
    assert sorted(pointed - sections) == []
