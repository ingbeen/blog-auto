"""동시 실행 잠금 — `blog run` · `collect` · `write` · `save` 가 같은 잠금 파일을 잡는다 (DESIGN §7.9).

같은 날 수집이 겹치면 그날 결과를 통째로 바꾸는 규칙(D77)이 서로의 행을 지우고, 사용 한도를 두 배로 쓴다.
잠금 파일은 지우지 않는다 — 지우면 다른 프로세스가 새 파일을 잠가 둘이 동시에 돈다.
"""

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from blog_auto.fileio import PRIVATE_FILE_MODE

LOCK_FILE_NAME = "run.lock"


class LockError(Exception):
    """잠금을 잡지 못함 — 메시지를 사용자에게 그대로 보여 준다."""


def lock_path(home_dir: Path) -> Path:
    return home_dir / LOCK_FILE_NAME


@contextmanager
def run_lock(path: Path) -> Iterator[None]:
    """기다리지 않는다 — 다른 실행이 잡고 있으면 바로 LockError."""
    try:
        # 폴더는 만들지 않는다 — 저장소 밖 폴더는 권한 700 으로 사람이 만든다 (docs/SETUP.md §2)
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT, PRIVATE_FILE_MODE)
    except OSError as exc:
        raise LockError(
            f"잠금 파일을 열지 못했습니다: {path} → docs/SETUP.md §2 의 폴더가 있는지 확인하세요 ({exc})"
        ) from exc
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        os.close(descriptor)
        raise LockError(
            f"다른 blog 실행(run · collect · write · save)이 진행 중입니다 → 끝난 뒤 다시 실행하세요 (잠금: {path})"
        ) from exc
    try:
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)
