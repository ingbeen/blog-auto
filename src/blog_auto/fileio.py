"""파일 쓰기 — 임시 파일 → rename 으로 반쯤 쓴 파일이 완성본 자리에 남지 않게 한다 (CLAUDE.md 「코드 규칙」)."""

import json
import os
import tempfile
from pathlib import Path

# 소유자만 읽고 쓰는 파일 — 키 · 토큰 · .env · 실행 잠금
PRIVATE_FILE_MODE = 0o600


def write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        temp_path.replace(path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def write_text_atomic(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    write_bytes_atomic(path, text.encode(encoding))


def write_json(path: Path, value: object) -> None:
    """사람이 읽는 기록 — 들여쓰기 2, 한글 그대로, JSON 이 아닌 값은 str."""
    write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")
