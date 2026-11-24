import csv
import io
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from blog_auto.db.connection import DatabaseError
from blog_auto.fileio import write_text_atomic

CSV_NULL = "\\N"
ExportFormat = Literal["csv", "json"]
BACKUP_DIR_NAME = "backups"
BACKUP_PREFIX = "blog-"


def backup_path(data_dir: Path, moment: datetime) -> Path:
    return data_dir / BACKUP_DIR_NAME / f"{BACKUP_PREFIX}{moment:%Y%m%d-%H%M%S}.db"


def has_backup_on(data_dir: Path, day: date) -> bool:
    return any((data_dir / BACKUP_DIR_NAME).glob(f"{BACKUP_PREFIX}{day:%Y%m%d}-*.db"))


def backup(connection: sqlite3.Connection, out: Path) -> None:
    _refuse_existing(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_name(f".{out.name}.tmp")
    temp.unlink(missing_ok=True)
    try:
        connection.execute("VACUUM INTO ?", (str(temp),))
        temp.replace(out)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def table_names(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [str(row[0]) for row in rows]


def export_table(connection: sqlite3.Connection, table: str, export_format: ExportFormat, out: Path) -> int:
    names = table_names(connection)
    if table not in names:
        raise DatabaseError(f"없는 테이블입니다: {table} — 있는 테이블: {', '.join(names)}")
    _refuse_existing(out)
    cursor = connection.execute(f'SELECT * FROM "{table}" ORDER BY rowid')
    columns = [description[0] for description in cursor.description]
    rows = cursor.fetchall()
    if export_format == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows([CSV_NULL if value is None else value for value in row] for row in rows)
        write_text_atomic(out, buffer.getvalue(), encoding="utf-8-sig")
    else:
        records = [dict(zip(columns, row, strict=True)) for row in rows]
        write_text_atomic(out, json.dumps(records, ensure_ascii=False, indent=2) + "\n")
    return len(rows)


def _refuse_existing(out: Path) -> None:
    if out.exists():
        raise DatabaseError(f"파일이 이미 있습니다: {out} — 덮어쓰지 않습니다. 다른 경로를 주세요")
