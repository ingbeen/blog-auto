import re
from pathlib import Path

import pytest

from blog_auto.config import REPO_ROOT

INDEX = REPO_ROOT / "CLAUDE.md"
SETUP = REPO_ROOT / "docs" / "SETUP.md"
DOCS = sorted((REPO_ROOT / "docs").glob("*.md"))
DOCS_WITH_LINKS = [INDEX, REPO_ROOT / "README.md", *DOCS]
MESSAGE_SOURCES = [*sorted((REPO_ROOT / "src").rglob("*.py")), *sorted((REPO_ROOT / "scripts").glob("*.sh"))]
INDEX_ROW = re.compile(r"^\| `(docs/[\w-]+\.md)` \|", re.M)
REPO_PATH = re.compile(
    r"(?<![\w/~.])(?:docs|src|agent|config|scripts|style_packs|templates|tests|prompts)/[\w./-]*\w\.(?:md|py|toml|sh|json|html)"
)
SETUP_POINTER = re.compile(r"docs/SETUP\.md`? (?:§(\d+)(?: ~ (\d+))?|「([^」]+)」)")
SETUP_HEADING = re.compile(r"^#{2,3} (?:(\d+)(?:~(\d+))?\. )?(.+)$", re.M)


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


def test_index_lists_exactly_the_docs_in_the_docs_folder() -> None:
    indexed = set(INDEX_ROW.findall(index_section()))

    assert indexed
    assert indexed == {f"docs/{path.name}" for path in DOCS}


@pytest.mark.parametrize("doc", DOCS_WITH_LINKS, ids=[path.name for path in DOCS_WITH_LINKS])
def test_repo_paths_named_in_a_doc_exist(doc: Path) -> None:
    named = set(REPO_PATH.findall(doc.read_text(encoding="utf-8")))

    missing = sorted(path for path in named if not (REPO_ROOT / path).exists())

    assert missing == []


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
