import gzip
import json
import secrets
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from blog_auto.clock import iso
from blog_auto.fileio import write_bytes_atomic
from blog_auto.masking import mask_secrets

RUN_LOG_NAME = "run.jsonl"
RAW_API_DIR = Path("raw") / "api"


def new_run_key(moment: datetime, token: str | None = None) -> str:
    return f"{moment:%Y%m%d-%H%M}-{token if token is not None else secrets.token_hex(2)}"


class EventLog(Protocol):
    def event(self, step: str, event: str, **data: object) -> None: ...


class RunLog:
    def __init__(
        self, runs_dir: Path, run_key: str, *, known_secrets: Sequence[str], now: Callable[[], datetime]
    ) -> None:
        self.runs_dir = runs_dir
        self.run_key = run_key
        self.run_dir = runs_dir / run_key
        self._secrets = tuple(known_secrets)
        self._now = now
        self._raw_count = 0
        self.run_dir.mkdir(parents=True, exist_ok=False)

    def event(self, step: str, event: str, **data: Any) -> None:
        record = {"at": iso(self._now()), "step": step, "event": event, **data}
        line = self._mask(json.dumps(record, ensure_ascii=False, default=str))
        with (self.run_dir / RUN_LOG_NAME).open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def save_raw_api(self, api: str, record: Mapping[str, Any]) -> str:
        self._raw_count += 1
        relative = Path(self.run_key) / RAW_API_DIR / f"{self._raw_count:04d}-{api.lower()}.json.gz"
        text = self._mask(json.dumps(record, ensure_ascii=False, default=str))
        write_bytes_atomic(self.runs_dir / relative, gzip.compress(text.encode("utf-8"), mtime=0))
        return relative.as_posix()

    def _mask(self, text: str) -> str:
        return mask_secrets(text, self._secrets)
