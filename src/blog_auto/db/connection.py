import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from blog_auto.db.schema import MIGRATIONS, SCHEMA_VERSION, apply_migration

BUSY_TIMEOUT_MS = 5000


class DatabaseError(Exception):
    pass


def connect(db_file: Path) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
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
    if not db_file.is_file():
        raise DatabaseError(f"DB 파일이 없습니다: {db_file} → 경로를 확인하거나 blog collect 로 먼저 만드세요")
    connection = sqlite3.connect(db_file, autocommit=True)
    connection.row_factory = sqlite3.Row
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return connection


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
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
