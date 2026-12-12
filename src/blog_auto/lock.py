import fcntl
import math
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from blog_auto.fileio import PRIVATE_FILE_MODE

LOCK_FILE_NAME = "run.lock"
WAIT_POLL_SECONDS = 30


class LockError(Exception):
    pass


def lock_path(home_dir: Path) -> Path:
    return home_dir / LOCK_FILE_NAME


@contextmanager
def run_lock(path: Path, *, wait_seconds: float = 0, sleep: Callable[[float], None] = time.sleep) -> Iterator[None]:
    try:
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT, PRIVATE_FILE_MODE)
    except OSError as exc:
        raise LockError(
            f"잠금 파일을 열지 못했습니다: {path} → docs/SETUP.md §2 의 폴더가 있는지 확인하세요 ({exc})"
        ) from exc
    retries = math.ceil(wait_seconds / WAIT_POLL_SECONDS)
    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError as exc:
            if retries <= 0:
                os.close(descriptor)
                waited = f"{wait_seconds / 60:g}분을 기다려도 " if wait_seconds > 0 else ""
                raise LockError(
                    "다른 blog 실행(run · post · comment · collect · scrape · write · rewrite · save"
                    f" · season --refresh · account use)이 {waited}진행 중입니다"
                    f" → 끝난 뒤 다시 실행하세요 (잠금: {path})"
                ) from exc
            retries -= 1
            sleep(WAIT_POLL_SECONDS)
    try:
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)
