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
    run_key = new_run_key(MOMENT, "a1b2")

    assert run_key == "20261118-0005-a1b2"
    assert run_key.isascii()


def test_event_line_is_json_with_secret_masked(tmp_path: Path) -> None:
    run_log = _run_log(tmp_path)

    run_log.event("collect", "warning", message=f"key={SECRET}")

    lines = (run_log.run_dir / RUN_LOG_NAME).read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    assert len(lines) == 1
    assert record == {"at": "2026-11-18T00:05:30+09:00", "step": "collect", "event": "warning", "message": "key=***"}


def test_raw_api_record_is_gzip_json_with_secret_masked(tmp_path: Path) -> None:
    run_log = _run_log(tmp_path)

    first = run_log.save_raw_api("SEARCH", {"response": {"body": f"echo {SECRET}"}})
    second = run_log.save_raw_api("ECOS", {"response": {"body": "ok"}})

    record = json.loads(gzip.decompress((tmp_path / first).read_bytes()).decode("utf-8"))
    assert first == f"20261118-0005-a1b2/{RAW_API_DIR.as_posix()}/0001-search.json.gz"
    assert second.endswith("/0002-ecos.json.gz")
    assert record == {"response": {"body": "echo ***"}}
