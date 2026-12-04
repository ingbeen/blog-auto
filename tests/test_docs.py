import re
import subprocess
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
SETUP_SECTION_IN_MESSAGE = re.compile(r"docs/SETUP\.md §\d+(?: ~ \d+)?")
SIZE_LIMITS = [(INDEX, 6_000), *((path, 10_000) for path in RULES), *((path, 20_000) for path in DOCS)]
RULE_HEAD = re.compile(
    r'---\npaths:\n(?:  - "[^"\n]+"\n)+---\n\n'
    r"# [^\n]+\n\n다루는 것 — [^\n]+\n\n여기 없는 것 — [^\n]+\n"
)
RULE_PATH = re.compile(r'^  - "([^"\n]+)"$', re.M)
RULE_INDEX_HEADER = "| 영역 | 규칙 파일 |"
RULE_INDEX_NAME = re.compile(r"`([\w-]+\.md)`")
INSTRUCTION_FILES = {"CLAUDE.md", "CLAUDE.local.md", ".claude"}
SECTION_NUMBER = re.compile(r"§|(?<![\d.·])(?<!· )\d{1,2}(?: ~ \d{1,2})?절(?!기)")
RUN_FOLDER_RULE = REPO_ROOT / ".claude" / "rules" / "runs.md"
TREE_FILE_NAME = re.compile(r"[\w<>*.-]+\.(?:jsonl|json|png|html|svg|gz)\b")
FIXED_FILE_NAME = re.compile(r"[a-z]+(?:-[a-z]+)*\.[a-z]+")
OLD_NUMBER = re.compile(r"\b(?:D\d{2,3}|P\d{1,2})\b")
DECISION_DATE = re.compile(r"\d{4}-\d{2}-\d{2} 확정")
REPO_TEXTS = [
    *DOCS_WITH_LINKS,
    REPO_ROOT / ".gitignore",
    REPO_ROOT / "pyproject.toml",
    REPO_ROOT / "config" / "config.toml",
    REPO_ROOT / "tests" / "fixtures" / "config.toml",
    *sorted((REPO_ROOT / "agent").rglob("*.toml")),
    *sorted((REPO_ROOT / "style_packs").rglob("*.toml")),
    *MESSAGE_SOURCES,
    *sorted((REPO_ROOT / "agent").rglob("*.md")),
    *sorted((REPO_ROOT / "style_packs").rglob("*.md")),
    *sorted((REPO_ROOT / "style_packs").glob("*/profile.json")),
    *sorted((REPO_ROOT / "templates").glob("*.html")),
    *sorted((REPO_ROOT / "tests").glob("*.py")),
    *HANDOFFS,
]
SECTION_NUMBER_TEXTS = [
    path
    for path in dict.fromkeys(REPO_TEXTS)
    if path not in {*MESSAGE_SOURCES, *HANDOFFS} and path.parent != REPO_ROOT / "tests"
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


def files_git_would_commit() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    return [name for name in listed.split("\0") if name and (REPO_ROOT / name).is_file()]


def git_ignored_roots() -> set[str]:
    lines = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    roots = {line.rstrip("/") for line in lines if line.endswith("/")}
    return {root for root in roots if "/" not in root and "*" not in root}


def glob_regex(pattern: str) -> re.Pattern[str]:
    wildcards = {"**": ".*", "*": "[^/]*", "?": "[^/]"}
    return re.compile("".join(wildcards.get(part, re.escape(part)) for part in re.split(r"(\*\*|\*|\?)", pattern)))


def rule_paths(rule: Path) -> list[str]:
    return RULE_PATH.findall(rule.read_text(encoding="utf-8").split("---", 2)[1])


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


def test_docs_stay_within_their_size_limits() -> None:
    over = [
        (path.relative_to(REPO_ROOT).as_posix(), size, limit)
        for path, limit in SIZE_LIMITS
        if (size := len(path.read_text(encoding="utf-8"))) > limit
    ]

    assert over == []


def test_rule_files_start_with_paths_title_and_scope_lines() -> None:
    malformed = [rule.name for rule in RULES if not RULE_HEAD.match(rule.read_text(encoding="utf-8"))]

    assert RULES
    assert malformed == []


def test_every_rule_path_matches_a_file_git_would_commit() -> None:
    files = files_git_would_commit()
    ignored = git_ignored_roots()

    unmatched = [
        (rule.name, pattern)
        for rule in RULES
        for pattern in rule_paths(rule)
        if pattern.split("/", 1)[0] not in ignored and not any(glob_regex(pattern).fullmatch(name) for name in files)
    ]

    assert files
    assert unmatched == []


def test_index_lists_exactly_the_rule_files() -> None:
    table = index_section().split(RULE_INDEX_HEADER, 1)[1].split("\n\n", 1)[0]

    indexed = set(RULE_INDEX_NAME.findall(table))

    assert indexed == {rule.name for rule in RULES}


def test_no_instruction_files_under_the_pipeline_working_folder() -> None:
    found = sorted(
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "agent").rglob("*")
        if path.name in INSTRUCTION_FILES
    )

    assert found == []


def test_repo_texts_point_by_title_not_section_number() -> None:
    found = [
        (path.relative_to(REPO_ROOT).as_posix(), number)
        for path in SECTION_NUMBER_TEXTS
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if SECTION_NUMBER.search(line)
    ]

    assert found == []


@pytest.mark.parametrize("text", ["(5절)", "값은 7 ~ 11절에서", "`docs/SETUP.md` 3절", "docs/DESIGN.md §2"])
def test_section_number_pattern_catches_section_pointers(text: str) -> None:
    assert SECTION_NUMBER.search(text)


@pytest.mark.parametrize("text", ["3·1절 연휴", "3 · 1절", "24절기", "광복절"])
def test_section_number_pattern_skips_holiday_names(text: str) -> None:
    assert not SECTION_NUMBER.search(text)


def test_messages_use_section_numbers_only_for_setup() -> None:
    found = [
        (path.relative_to(REPO_ROOT).as_posix(), number)
        for path in MESSAGE_SOURCES
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "§" in SETUP_SECTION_IN_MESSAGE.sub("", line)
    ]

    assert found == []


def test_fixed_file_names_in_the_run_folder_tree_are_in_the_code() -> None:
    tree = "\n".join(FENCED_BLOCK.findall(RUN_FOLDER_RULE.read_text(encoding="utf-8")))
    names = {token for token in TREE_FILE_NAME.findall(tree) if FIXED_FILE_NAME.fullmatch(token)}
    code = "\n".join(path.read_text(encoding="utf-8") for path in sorted((REPO_ROOT / "src").rglob("*.py")))

    missing = sorted(name for name in names if not re.search(rf"[\"']{re.escape(name)}[\"']", code))

    assert names
    assert missing == []
