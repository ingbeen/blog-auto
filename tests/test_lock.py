from pathlib import Path

import pytest

from blog_auto.lock import LockError, lock_path, run_lock


def test_second_holder_is_refused_while_first_holds(tmp_path: Path) -> None:
    path = lock_path(tmp_path)

    with run_lock(path), pytest.raises(LockError, match="끝난 뒤 다시 실행"), run_lock(path):
        pass


def test_lock_is_free_again_after_release_and_file_stays(tmp_path: Path) -> None:
    path = lock_path(tmp_path)
    with run_lock(path):
        pass

    with run_lock(path):
        pass

    assert path.is_file()
    assert path.stat().st_mode & 0o777 == 0o600


def test_released_even_when_the_body_fails(tmp_path: Path) -> None:
    path = lock_path(tmp_path)
    with pytest.raises(RuntimeError), run_lock(path):
        raise RuntimeError("실행 중 실패")

    with run_lock(path):
        pass


def test_missing_folder_is_not_created(tmp_path: Path) -> None:
    path = lock_path(tmp_path / "missing")

    with pytest.raises(LockError, match="SETUP"), run_lock(path):
        pass

    assert not path.parent.exists()
