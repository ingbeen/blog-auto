"""DB 백업 · 내보내기 — 덮어쓰지 않고, CSV 는 BOM · `\\N` 규약을 지킨다 (CLAUDE.md 「코드 규칙」)."""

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
    """백업 사본은 원본과 행 수가 같다.

    Given: 키워드 2행 DB
    When: 백업하면
    Then: 사본의 keywords 도 2행
    """
    out = tmp_path / "backups" / "blog-20261118.db"

    backup(connection, out)

    copy = sqlite3.connect(out)
    count = copy.execute("SELECT COUNT(*) FROM keywords").fetchone()[0]
    copy.close()
    assert count == 2


def test_backup_refuses_existing_file(connection: sqlite3.Connection, tmp_path: Path) -> None:
    """이미 있는 파일은 덮어쓰지 않는다.

    Given: 같은 경로에 있는 파일
    When: 백업하면
    Then: DatabaseError, 기존 파일 내용 그대로
    """
    out = tmp_path / "blog.bak"
    out.write_text("keep", encoding="utf-8")

    with pytest.raises(DatabaseError, match="덮어쓰지 않습니다"):
        backup(connection, out)

    assert out.read_text(encoding="utf-8") == "keep"


def test_csv_export_has_bom_and_null_mark(connection: sqlite3.Connection, tmp_path: Path) -> None:
    """CSV 는 utf-8-sig(BOM)이고 NULL 은 `\\N` 이다 — 빈 칸과 구분되게.

    Given: STATUS_REASON 이 NULL 인 행과 값이 있는 행
    When: keywords 를 CSV 로 내보내면
    Then: BOM 으로 시작, 첫 행 사유는 \\N, 둘째 행 사유는 원문
    """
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
    """JSON 내보내기는 NULL 을 null 로 둔다.

    Given: 키워드 2행
    When: JSON 으로 내보내면
    Then: 2개 객체, 첫 행 STATUS_REASON 은 None
    """
    out = tmp_path / "keywords.json"

    export_table(connection, "keywords", "json", out)

    records = json.loads(out.read_text(encoding="utf-8"))
    assert [record["KEYWORD"] for record in records] == ["연말정산", "선거공약"]
    assert records[0]["STATUS_REASON"] is None


def test_unknown_table_is_rejected(connection: sqlite3.Connection, tmp_path: Path) -> None:
    """없는 테이블 이름(SQL 이 섞인 값 포함)은 거부하고 있는 테이블을 알려 준다.

    Given: 'keywords; DROP TABLE runs' 라는 이름
    When: 내보내면
    Then: DatabaseError, 메시지에 실제 테이블 이름, runs 는 그대로
    """
    with pytest.raises(DatabaseError, match="keyword_snapshots"):
        export_table(connection, "keywords; DROP TABLE runs", "csv", tmp_path / "x.csv")

    assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
