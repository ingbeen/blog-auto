import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from blog_auto.db.connection import DatabaseError, connect
from blog_auto.db.keywords import save_keyword
from blog_auto.db.maintenance import backup, export_table

NOW = "2026-11-18T10:00:00+09:00"


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(tmp_path / "blog.db")
    save_keyword(opened, keyword="연말정산", topic="POLICY", exclusion_reason=None, now=NOW)
    save_keyword(opened, keyword="선거공약", topic="POLICY", exclusion_reason="제외 키워드: 선거", now=NOW)
    yield opened
    opened.close()


def test_backup_copies_all_rows(connection: sqlite3.Connection, tmp_path: Path) -> None:
    out = tmp_path / "backups" / "blog-20261118.db"

    backup(connection, out)

    copy = sqlite3.connect(out)
    count = copy.execute("SELECT COUNT(*) FROM keywords").fetchone()[0]
    copy.close()
    assert count == 2


def test_backup_refuses_existing_file(connection: sqlite3.Connection, tmp_path: Path) -> None:
    out = tmp_path / "blog.bak"
    out.write_text("keep", encoding="utf-8")

    with pytest.raises(DatabaseError, match="덮어쓰지 않습니다"):
        backup(connection, out)

    assert out.read_text(encoding="utf-8") == "keep"


def test_csv_export_has_bom_and_null_mark(connection: sqlite3.Connection, tmp_path: Path) -> None:
    out = tmp_path / "keywords.csv"

    count = export_table(connection, "keywords", "csv", out)

    raw = out.read_bytes()
    lines = raw.decode("utf-8-sig").splitlines()
    header = lines[0].split(",")
    reason_index = header.index("STATUS_REASON")
    assert count == 2
    assert raw.startswith(b"\xef\xbb\xbf")
    assert lines[1].split(",")[reason_index] == "\\N"
    assert lines[2].split(",")[reason_index] == "제외 키워드: 선거"


def test_json_export_keeps_null(connection: sqlite3.Connection, tmp_path: Path) -> None:
    out = tmp_path / "keywords.json"

    export_table(connection, "keywords", "json", out)

    records = json.loads(out.read_text(encoding="utf-8"))
    assert [record["KEYWORD"] for record in records] == ["연말정산", "선거공약"]
    assert records[0]["STATUS_REASON"] is None


def test_unknown_table_is_rejected(connection: sqlite3.Connection, tmp_path: Path) -> None:
    with pytest.raises(DatabaseError, match="keyword_snapshots"):
        export_table(connection, "keywords; DROP TABLE runs", "csv", tmp_path / "x.csv")

    assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
