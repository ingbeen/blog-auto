"""SQLite 연결 — WAL, 외래 키, 명시적 트랜잭션, 열 때 마이그레이션 (DESIGN §6.1)."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from blog_auto.db.schema import MIGRATIONS, SCHEMA_VERSION, apply_migration

BUSY_TIMEOUT_MS = 5000


class DatabaseError(Exception):
    """DB 를 쓸 수 없음 — 메시지를 사용자에게 그대로 보여 준다."""


def connect(db_file: Path) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    # autocommit=True — 묵시적 트랜잭션 없이 transaction() 으로만 묶음 (PRAGMA journal_mode 는 트랜잭션 밖에서만 됨)
    connection = sqlite3.connect(db_file, autocommit=True)
    connection.row_factory = sqlite3.Row
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        migrate(connection)
    except BaseException:
        connection.close()
        raise
    return connection


def open_existing(db_file: Path) -> sqlite3.Connection:
    """있는 DB 를 마이그레이션 없이 연다 — 백업 · 내보내기용. 스키마를 올리기 전의 사본을 뜰 수 있게 한다
    ([실측] 2026-11-18 백업이 먼저 v3 으로 올림). 없는 파일은 만들지 않는다."""
    if not db_file.is_file():
        raise DatabaseError(f"DB 파일이 없습니다: {db_file} → 경로를 확인하거나 blog collect 로 먼저 만드세요")
    connection = sqlite3.connect(db_file, autocommit=True)
    connection.row_factory = sqlite3.Row
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return connection


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    # IMMEDIATE — 쓰기 잠금을 처음에 잡아, 읽은 뒤 쓰려다 다른 쓰기와 부딪히지 않게
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


def schema_version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("PRAGMA user_version").fetchone()[0])


def migrate(connection: sqlite3.Connection) -> None:
    current = schema_version(connection)
    if current > SCHEMA_VERSION:
        raise DatabaseError(
            f"DB 스키마 버전({current})이 이 코드가 아는 버전({SCHEMA_VERSION})보다 높습니다"
            " — 저장소를 최신으로 받으세요"
        )
    for version in range(current, SCHEMA_VERSION):
        with transaction(connection):
            apply_migration(connection, MIGRATIONS[version])
            connection.execute(f"PRAGMA user_version = {version + 1}")
