"""동시 실행 잠금 — 잡혀 있으면 기다리지 않고 거부, 놓으면 다시 잡히고, 잠금 파일은 남는다 (DESIGN §7.9)."""

from pathlib import Path

import pytest

from blog_auto.lock import LockError, lock_path, run_lock


def test_second_holder_is_refused_while_first_holds(tmp_path: Path) -> None:
    """잡고 있는 동안 다른 쪽은 기다리지 않고 LockError 로 거부된다 — 같은 날 수집 두 개가 겹치지 않게.

    Given: 잠금을 잡은 실행 하나
    When: 같은 잠금 파일을 또 잡으려 하면
    Then: LockError, 메시지에 무엇을 하면 되는지
    """
    path = lock_path(tmp_path)

    with run_lock(path), pytest.raises(LockError, match="끝난 뒤 다시 실행"), run_lock(path):
        pass


def test_lock_is_free_again_after_release_and_file_stays(tmp_path: Path) -> None:
    """놓으면 다시 잡히고, 잠금 파일은 지우지 않는다 — 지우면 다른 프로세스가 새 파일을 잠가 둘이 같이 돈다.

    Given: 한 번 잡았다 놓은 잠금
    When: 다시 잡으면
    Then: 잡히고, 놓은 뒤에도 파일이 남아 있다 (권한 600)
    """
    path = lock_path(tmp_path)
    with run_lock(path):
        pass

    with run_lock(path):
        pass

    assert path.is_file()
    assert path.stat().st_mode & 0o777 == 0o600


def test_released_even_when_the_body_fails(tmp_path: Path) -> None:
    """안에서 예외가 나도 잠금은 풀린다.

    Given: 잡은 채 예외가 난 실행
    When: 다시 잡으면
    Then: 잡힌다
    """
    path = lock_path(tmp_path)
    with pytest.raises(RuntimeError), run_lock(path):
        raise RuntimeError("실행 중 실패")

    with run_lock(path):
        pass


def test_missing_folder_is_not_created(tmp_path: Path) -> None:
    """저장소 밖 폴더는 사람이 권한 700 으로 만든다 — 없으면 만들지 않고 알린다.

    Given: 없는 폴더 안의 잠금 경로
    When: 잡으려 하면
    Then: LockError(SETUP 안내), 폴더는 여전히 없음
    """
    path = lock_path(tmp_path / "missing")

    with pytest.raises(LockError, match="SETUP"), run_lock(path):
        pass

    assert not path.parent.exists()
