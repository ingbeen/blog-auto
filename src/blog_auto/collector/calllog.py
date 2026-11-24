import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from blog_auto.clock import iso
from blog_auto.collector.http import Api
from blog_auto.db.runs import ApiCallRecord, count_api_calls, record_api_call
from blog_auto.runlog import RunLog


class DbCallLog:
    def __init__(self, connection: sqlite3.Connection, run_id: int | None, run_log: RunLog) -> None:
        self._connection = connection
        self._run_id = run_id
        self._run_log = run_log

    def count(self, api: Api, since: datetime) -> int:
        return count_api_calls(self._connection, api.value, iso(since))

    def record(
        self,
        api: Api,
        *,
        endpoint: str,
        called_at: datetime,
        elapsed_ms: int,
        http_status: int | None,
        result: str,
        raw: Mapping[str, Any],
    ) -> None:
        if self._connection.in_transaction:
            raise RuntimeError(
                f"내부 불변조건 위반: 트랜잭션 안에서 API 호출을 기록함 (api={api}, endpoint={endpoint})"
            )
        raw_path = self._run_log.save_raw_api(api.value, raw)
        record_api_call(
            self._connection,
            self._run_id,
            ApiCallRecord(
                api=api.value,
                endpoint=endpoint,
                called_at=iso(called_at),
                elapsed_ms=elapsed_ms,
                http_status=http_status,
                result=result,
                raw_path=raw_path,
            ),
        )
