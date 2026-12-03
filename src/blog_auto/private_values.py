import re
import sqlite3
import subprocess
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from blog_auto.agent.accounts import list_accounts
from blog_auto.config import REPO_ROOT, ConfigError, Settings, load_settings
from blog_auto.db.connection import DatabaseError, open_existing
from blog_auto.images.cloudflare_keys import CloudflareKeyError, key_files, read_key
from blog_auto.style.sample import SAMPLES_DIR_NAME, load_samples
from blog_auto.style_packs import STYLE_PACKS_DIR

ID_EDGE = "A-Za-z0-9_-"
DIGIT_EDGE = "0-9"
ID_MIN_CHARS = 4
NAME_MIN_CHARS = 2
TEXT_MIN_CHARS = 10
BINARY_PROBE_BYTES = 8192
STAGED_SUFFIX = " (스테이징된 버전)"
GITLINK_MODE = "160000"
INVISIBLE_CODE_POINTS = (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF)
INVISIBLE = re.compile("[" + "".join(chr(point) for point in INVISIBLE_CODE_POINTS) + "]")
SPACES = re.compile(r"\s+")


def flatten(text: str) -> str:
    return SPACES.sub(" ", INVISIBLE.sub("", text)).strip()


@dataclass(frozen=True)
class Kind:
    label: str
    min_chars: int
    edge: str | None


MY_BLOG = Kind("내 블로그 ID", ID_MIN_CHARS, ID_EDGE)
MY_BLOG_NAME = Kind("내 블로그명", NAME_MIN_CHARS, None)
ACCOUNT = Kind("계정 이름", ID_MIN_CHARS, ID_EDGE)
CLOUDFLARE_EMAIL = Kind("Cloudflare 계정 이메일", ID_MIN_CHARS, ID_EDGE)
CLOUDFLARE_ACCOUNT_ID = Kind("Cloudflare 계정 ID", ID_MIN_CHARS, ID_EDGE)
MY_TITLE = Kind("내 글 제목", TEXT_MIN_CHARS, None)
MY_COMMENT = Kind("내가 등록한 댓글", TEXT_MIN_CHARS, None)
OTHER_BLOG = Kind("남의 블로그 ID", ID_MIN_CHARS, ID_EDGE)
OTHER_LOG_NO = Kind("남의 글번호", ID_MIN_CHARS, DIGIT_EDGE)
OTHER_TITLE = Kind("남의 글 제목", TEXT_MIN_CHARS, None)


@dataclass(frozen=True)
class PrivateValue:
    kind: Kind
    value: str

    def pattern(self) -> re.Pattern[str]:
        escaped = re.escape(self.value)
        if self.kind.edge is None:
            return re.compile(escaped)
        flags = re.IGNORECASE if self.kind.edge == ID_EDGE else 0
        return re.compile(f"(?<![{self.kind.edge}]){escaped}(?![{self.kind.edge}])", flags)


@dataclass(frozen=True)
class Hit:
    path: str
    kind: str
    count: int

    def describe(self) -> str:
        return f"[개인 값] {self.path} — {self.kind} {self.count}곳"


def searchable(values: Iterable[PrivateValue]) -> tuple[list[PrivateValue], int]:
    cleaned = (PrivateValue(value.kind, _clean(value)) for value in values)
    unique = list(dict.fromkeys(value for value in cleaned if value.value))
    kept = [value for value in unique if len(value.value) >= value.kind.min_chars]
    return kept, len(unique) - len(kept)


def _clean(value: PrivateValue) -> str:
    return value.value.strip() if value.kind.edge is not None else flatten(value.value)


def settings_values(settings: Settings) -> list[PrivateValue]:
    return [
        PrivateValue(MY_BLOG, settings.blog.blog_id),
        PrivateValue(MY_BLOG_NAME, settings.blog.name),
        *(PrivateValue(ACCOUNT, name) for name in settings.agent.accounts),
        *(PrivateValue(ACCOUNT, account.name) for account in list_accounts(settings.agent.token_file)),
        *cloudflare_values(settings.agent.token_file),
    ]


def cloudflare_values(token_file: Path) -> list[PrivateValue]:
    values: list[PrivateValue] = []
    for path in key_files(token_file):
        try:
            account_id = read_key(path).account_id
        except CloudflareKeyError as exc:
            raise CloudflareKeyError(f"Cloudflare 키 파일 {path.name} — {exc}") from exc
        values += [PrivateValue(CLOUDFLARE_EMAIL, path.name), PrivateValue(CLOUDFLARE_ACCOUNT_ID, account_id)]
    return values


def db_values(db_file: Path) -> list[PrivateValue]:
    if not db_file.is_file():
        return []
    connection = open_existing(db_file)
    try:
        values = [PrivateValue(ACCOUNT, row[0]) for row in _column(connection, "ACCOUNT", "agent_calls")]
        values += [PrivateValue(MY_TITLE, row[0]) for row in _column(connection, "TITLE", "posts")]
        values += [PrivateValue(MY_TITLE, row[0]) for row in _column(connection, "TITLE", "saves")]
        values += [PrivateValue(OTHER_BLOG, row[0]) for row in _column(connection, "BLOG_ID", "comments")]
        values += [PrivateValue(OTHER_LOG_NO, str(row[0])) for row in _column(connection, "LOG_NO", "comments")]
        values += [PrivateValue(OTHER_TITLE, row[0]) for row in _column(connection, "TITLE", "comments")]
        values += [PrivateValue(MY_COMMENT, row[0]) for row in _column(connection, "COMMENT", "comments")]
        if _has_table(connection, "buddy_requests"):
            values += [PrivateValue(MY_COMMENT, row[0]) for row in _column(connection, "MESSAGE", "buddy_requests")]
        if _has_table(connection, "photo_calls"):
            values += [PrivateValue(CLOUDFLARE_EMAIL, row[0]) for row in _column(connection, "ACCOUNT", "photo_calls")]
    finally:
        connection.close()
    return values


def _has_table(connection: sqlite3.Connection, table: str) -> bool:
    row = connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    return row is not None


def _column(connection: sqlite3.Connection, column: str, table: str) -> list[sqlite3.Row]:
    return connection.execute(f"SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL").fetchall()


def sample_values(packs_dir: Path) -> list[PrivateValue]:
    values: list[PrivateValue] = []
    for directory in sorted(packs_dir.glob(f"*/{SAMPLES_DIR_NAME}")):
        for sample in load_samples(directory):
            values += [PrivateValue(OTHER_BLOG, sample.blog_id), PrivateValue(OTHER_LOG_NO, sample.log_no)]
            if sample.title is not None:
                values.append(PrivateValue(OTHER_TITLE, sample.title))
    return values


def find_hits(files: Iterable[tuple[str, str]], values: Iterable[PrivateValue]) -> list[Hit]:
    patterns = [(value.kind, value.pattern()) for value in values]
    hits: list[Hit] = []
    for path, text in files:
        flat = flatten(text)
        counts: dict[str, int] = {}
        shown = path
        for kind, pattern in patterns:
            found = len(pattern.findall(text if kind.edge is not None else flat)) + len(pattern.findall(path))
            if found:
                counts[kind.label] = counts.get(kind.label, 0) + found
                shown = pattern.sub(f"<{kind.label}>", shown)
        hits += [Hit(path=shown, kind=label, count=count) for label, count in sorted(counts.items())]
    return hits


def repo_files(repo_root: Path) -> list[tuple[str, str]]:
    listed = _git(repo_root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").decode("utf-8")
    worktree: dict[str, bytes] = {}
    for path in sorted({name for name in listed.split("\0") if name}):
        full = repo_root / path
        if full.is_file():
            worktree[path] = full.read_bytes()
    files = [(path, _text_or_empty(data)) for path, data in worktree.items()]
    return files + staged_versions(worktree, _staged_blobs(repo_root))


def staged_versions(worktree: Mapping[str, bytes], staged: Iterable[tuple[str, bytes]]) -> list[tuple[str, str]]:
    return [(f"{path}{STAGED_SUFFIX}", _text_or_empty(data)) for path, data in staged if worktree.get(path) != data]


def _staged_blobs(repo_root: Path) -> list[tuple[str, bytes]]:
    changed = set(
        _git(repo_root, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRT").decode("utf-8").split("\0")
    )
    entries: list[tuple[str, str]] = []
    for record in _git(repo_root, "ls-files", "-z", "--stage").decode("utf-8").split("\0"):
        if not record:
            continue
        info, path = record.split("\t", 1)
        mode, sha, _ = info.split(" ")
        if path in changed and mode != GITLINK_MODE:
            entries.append((path, sha))
    if not entries:
        return []
    output = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=repo_root,
        input="".join(f"{sha}\n" for _, sha in entries).encode("ascii"),
        capture_output=True,
        check=True,
    ).stdout
    blobs: list[tuple[str, bytes]] = []
    offset = 0
    for path, _ in entries:
        end = output.index(b"\n", offset)
        header = output[offset:end].decode("ascii").split(" ")
        if len(header) != 3 or header[1] != "blob":
            raise ValueError(f"인덱스의 파일을 읽지 못했습니다: {path} ({' '.join(header[1:])})")
        start = end + 1
        size = int(header[2])
        blobs.append((path, output[start : start + size]))
        offset = start + size + 1
    return blobs


def _git(repo_root: Path, *args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=repo_root, capture_output=True, check=True).stdout


def _text_or_empty(data: bytes) -> str:
    if b"\0" in data[:BINARY_PROBE_BYTES]:
        return ""
    return data.decode("utf-8", errors="replace")


def main() -> int:
    try:
        settings = load_settings()
        values, skipped = searchable(
            [
                *settings_values(settings),
                *db_values(settings.paths.db_file),
                *sample_values(STYLE_PACKS_DIR),
            ]
        )
        files = repo_files(REPO_ROOT)
    except (
        ConfigError,
        CloudflareKeyError,
        DatabaseError,
        sqlite3.Error,
        ValueError,
        OSError,
        subprocess.CalledProcessError,
    ) as exc:
        print(f"개인 값 검사를 하지 못했습니다 — {exc}")
        return 1
    hits = find_hits(files, values)
    for hit in hits:
        print(hit.describe())
    note = f" (짧아서 찾지 않은 값 {skipped}개)" if skipped else ""
    if hits:
        print(
            f"개인 값 {len(values)}개 중 git 에 올라갈 파일에 든 것이 있습니다{note}"
            " → 위 파일에서 그 값을 지어낸 값으로 바꾸세요 (.claude/rules/private-values.md 「안전 · 보안」)"
        )
        return 1
    staged = sum(1 for path, _ in files if path.endswith(STAGED_SUFFIX))
    versions = f" · 스테이징된 버전 {staged}개" if staged else ""
    print(f"개인 값 {len(values)}개 — git 에 올라갈 파일 {len(files) - staged}개{versions}에 없음{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
