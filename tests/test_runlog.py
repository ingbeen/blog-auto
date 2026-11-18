"""실행 폴더 — 폴더 이름은 ASCII, 단계 로그 · 호출 원문은 비밀값을 가린다 (DESIGN §6.2, D78)."""

import gzip
import json
from datetime import datetime
from pathlib import Path

from blog_auto.clock import KST
from blog_auto.runlog import RAW_API_DIR, RUN_LOG_NAME, RunLog, new_run_key

MOMENT = datetime(2026, 11, 18, 0, 5, 30, tzinfo=KST)
SECRET = "secret-value-1234"


def _run_log(tmp_path: Path) -> RunLog:
    return RunLog(tmp_path, new_run_key(MOMENT, "a1b2"), known_secrets=(SECRET,), now=lambda: MOMENT)


def test_run_key_is_ascii_timestamp_and_token() -> None:
    """실행 폴더 이름은 `YYYYMMDD-HHMM-<토큰>` ASCII 다 (DESIGN §6.2).

    Given: 2026-11-18 00:05 KST, 토큰 a1b2
    When: 실행 키를 만들면
    Then: 20261118-0005-a1b2
    """
    run_key = new_run_key(MOMENT, "a1b2")

    assert run_key == "20261118-0005-a1b2"
    assert run_key.isascii()


def test_event_line_is_json_with_secret_masked(tmp_path: Path) -> None:
    """단계 로그는 한 줄 JSON 이고 비밀값은 가려진다.

    Given: 비밀값이 든 메시지
    When: event 를 남기면
    Then: run.jsonl 한 줄, 비밀값 대신 ***
    """
    run_log = _run_log(tmp_path)

    run_log.event("collect", "warning", message=f"key={SECRET}")

    lines = (run_log.run_dir / RUN_LOG_NAME).read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    assert len(lines) == 1
    assert record == {"at": "2026-11-18T00:05:30+09:00", "step": "collect", "event": "warning", "message": "key=***"}


def test_raw_api_record_is_gzip_json_with_secret_masked(tmp_path: Path) -> None:
    """호출 원문은 실행 폴더의 raw/api 아래 순번 붙은 gzip JSON 이고 비밀값은 가려진다.

    Given: 본문에 비밀값이 든 기록 두 개
    When: 차례로 저장하면
    Then: 0001 · 0002 경로, 압축을 풀면 원래 구조이고 비밀값만 ***
    """
    run_log = _run_log(tmp_path)

    first = run_log.save_raw_api("SEARCH", {"response": {"body": f"echo {SECRET}"}})
    second = run_log.save_raw_api("ECOS", {"response": {"body": "ok"}})

    record = json.loads(gzip.decompress((tmp_path / first).read_bytes()).decode("utf-8"))
    assert first == f"20261118-0005-a1b2/{RAW_API_DIR.as_posix()}/0001-search.json.gz"
    assert second.endswith("/0002-ecos.json.gz")
    assert record == {"response": {"body": "echo ***"}}
