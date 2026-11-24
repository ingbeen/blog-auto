"""실행 폴더 — 단계 로그(`run.jsonl`)와 외부 API 호출 원문(`raw/api/*.json.gz`)을 남긴다 (DESIGN §6.2, D78).

모든 기록은 비밀값을 가린 뒤 쓴다.
"""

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
    # 실행 폴더 이름은 ASCII 만 (CLAUDE.md 「코드 규칙」)
    return f"{moment:%Y%m%d-%H%M}-{token if token is not None else secrets.token_hex(2)}"


class EventLog(Protocol):
    """`RunLog.event` 의 모양 — 테스트는 가짜로 바꾼다."""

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
        # 한 줄씩 덧붙임 — 도중에 죽으면 마지막 줄만 잘릴 수 있어, 읽는 쪽은 깨진 줄을 건너뛴다
        with (self.run_dir / RUN_LOG_NAME).open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def save_raw_api(self, api: str, record: Mapping[str, Any]) -> str:
        """호출 원문을 gzip JSON 으로 쓰고 `runs_dir` 기준 상대 경로를 돌려준다."""
        self._raw_count += 1
        relative = Path(self.run_key) / RAW_API_DIR / f"{self._raw_count:04d}-{api.lower()}.json.gz"
        text = self._mask(json.dumps(record, ensure_ascii=False, default=str))
        # mtime=0 — 같은 내용이면 같은 바이트 (시각은 기록 안에 있음)
        write_bytes_atomic(self.runs_dir / relative, gzip.compress(text.encode("utf-8"), mtime=0))
        return relative.as_posix()

    def _mask(self, text: str) -> str:
        return mask_secrets(text, self._secrets)
