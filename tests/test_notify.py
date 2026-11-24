import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from blog_auto.clock import KST
from blog_auto.config import NotifyConfig, Settings, load_settings
from blog_auto.notify.quiet import quiet_window
from blog_auto.notify.telegram import (
    TEXT_MAX_UNITS,
    NotifyError,
    TelegramSender,
    split_message,
    telegram_sender,
)

WriteConfig = Callable[[dict[str, str]], Path]
TOKEN = "123456789:AAEexampleexampleexampleexampleexam"
CHAT_ID = "987654321"


@pytest.fixture
def notify(write_config: WriteConfig, tmp_path: Path) -> NotifyConfig:
    return load_settings(write_config({}), tmp_path / ".env").notify


@pytest.mark.parametrize(
    ("moment", "quiet", "day_kind"),
    [
        (datetime(2026, 11, 20, 0, 0, tzinfo=KST), True, "평일"),
        (datetime(2026, 11, 20, 7, 59, tzinfo=KST), True, "평일"),
        (datetime(2026, 11, 20, 8, 0, tzinfo=KST), False, "평일"),
        (datetime(2026, 11, 21, 9, 59, tzinfo=KST), True, "토요일"),
        (datetime(2026, 11, 21, 10, 0, tzinfo=KST), False, "토요일"),
        (datetime(2026, 11, 22, 9, 30, tzinfo=KST), True, "일요일"),
        (datetime(2026, 12, 25, 9, 0, tzinfo=KST), True, "공휴일(기독탄신일)"),
        (datetime(2026, 12, 25, 10, 0, tzinfo=KST), False, "공휴일(기독탄신일)"),
    ],
    ids=[
        "weekday_midnight",
        "weekday_last_quiet_minute",
        "weekday_end_is_open",
        "saturday_last_quiet_minute",
        "saturday_end_is_open",
        "sunday",
        "holiday_on_weekday",
        "holiday_end_is_open",
    ],
)
def test_quiet_window_depends_on_day_kind_and_excludes_its_end(
    notify: NotifyConfig, moment: datetime, quiet: bool, day_kind: str
) -> None:
    window = quiet_window(moment, notify)

    assert (window.quiet, window.day_kind) == (quiet, day_kind)


def test_quiet_window_uses_kst_date_and_time(notify: NotifyConfig) -> None:
    moment = datetime(2026, 11, 19, 23, 30, tzinfo=UTC)

    window = quiet_window(moment, notify)

    assert (window.quiet, window.day_kind) == (False, "평일")


def test_quiet_window_refuses_naive_time(notify: NotifyConfig) -> None:
    with pytest.raises(ValueError, match="시간대"):
        quiet_window(datetime(2026, 11, 20, 7, 0), notify)


def test_short_message_is_sent_as_is() -> None:
    text = "가" * TEXT_MAX_UNITS

    assert split_message(text) == [text]


def test_long_message_is_split_by_lines_with_part_headers() -> None:
    lines = [f"{index}" * 20 for index in range(5)]

    parts = split_message("\n".join(lines), limit=40)

    assert all(len(part) <= 40 for part in parts)
    assert [part.split("\n", 1)[0] for part in parts] == [f"({n}/{len(parts)})" for n in range(1, len(parts) + 1)]
    assert [line for part in parts for line in part.split("\n")[1:]] == lines


def test_line_longer_than_limit_is_cut() -> None:
    line = "나" * 100

    parts = split_message(line, limit=40)

    assert all(len(part) <= 40 for part in parts)
    assert "".join(part.split("\n", 1)[1] for part in parts) == line


def test_character_outside_bmp_counts_as_two() -> None:
    text = "\U00020000" * 30

    assert len(split_message(text, limit=40)) >= 2


def test_empty_message_is_refused() -> None:
    with pytest.raises(ValueError, match="빈 메시지"):
        split_message(" \n ")


class Recorder:
    def __init__(self, responses: list[httpx.Response | Exception]) -> None:
        self.responses = responses
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def payloads(self) -> list[dict[str, object]]:
        return [json.loads(request.content) for request in self.requests]


OK = httpx.Response(200, json={"ok": True, "result": {}})


def _sender(recorder: Recorder, sleeps: list[float], secrets: tuple[str, ...] = ()) -> TelegramSender:
    return TelegramSender(
        token=TOKEN,
        chat_id=CHAT_ID,
        known_secrets=secrets,
        transport=httpx.MockTransport(recorder),
        sleep=sleeps.append,
    )


def test_send_posts_chat_text_and_silent_flag() -> None:
    recorder, sleeps = Recorder([OK]), []

    _sender(recorder, sleeps).send("요약", silent=True)

    assert recorder.requests[0].url.path == f"/bot{TOKEN}/sendMessage"
    assert recorder.payloads() == [{"chat_id": CHAT_ID, "text": "요약", "disable_notification": True}]
    assert sleeps == []


def test_secrets_are_masked_before_sending() -> None:
    recorder = Recorder([OK])

    _sender(recorder, [], secrets=("naver-secret-0001",)).send(f"실패 naver-secret-0001 · {TOKEN}", silent=False)

    sent = str(recorder.payloads()[0]["text"])
    assert "naver-secret-0001" not in sent
    assert TOKEN not in sent


def test_long_text_goes_in_several_messages() -> None:
    recorder = Recorder([OK, OK, OK])

    _sender(recorder, []).send("\n".join(["다" * 1000] * 9), silent=False)

    texts = [str(payload["text"]) for payload in recorder.payloads()]
    assert len(texts) >= 2
    assert all(len(text) <= TEXT_MAX_UNITS for text in texts)


def test_flood_control_waits_retry_after_then_retries() -> None:
    limited = httpx.Response(
        429, json={"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 3}}
    )
    recorder, sleeps = Recorder([limited, OK]), []

    _sender(recorder, sleeps).send("요약", silent=False)

    assert sleeps == [3.0]
    assert len(recorder.requests) == 2


def test_connection_error_is_retried_once() -> None:
    recorder, sleeps = Recorder([httpx.ConnectError("down"), OK]), []

    _sender(recorder, sleeps).send("요약", silent=False)

    assert len(recorder.requests) == 2
    assert len(sleeps) == 1


def test_server_error_twice_fails_without_leaking_token() -> None:
    recorder = Recorder([httpx.Response(502), httpx.Response(502)])

    with pytest.raises(NotifyError) as excinfo:
        _sender(recorder, []).send("요약", silent=False)

    assert "HTTP 502" in str(excinfo.value)
    assert TOKEN not in str(excinfo.value)
    assert len(recorder.requests) == 2


def test_rejected_token_is_not_retried_and_tells_what_to_check() -> None:
    recorder = Recorder([httpx.Response(401, json={"ok": False, "description": "Unauthorized"})])

    with pytest.raises(NotifyError, match="TELEGRAM_BOT_TOKEN"):
        _sender(recorder, []).send("요약", silent=False)

    assert len(recorder.requests) == 1


def _settings(write_config: WriteConfig, tmp_path: Path, *, enabled: bool, env: str) -> Settings:
    config_file = write_config({"enabled = true": f"enabled = {'true' if enabled else 'false'}"})
    env_file = tmp_path / ".env"
    env_file.write_text(env, encoding="utf-8")
    return load_settings(config_file, env_file)


def test_disabled_notify_has_no_sender(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, enabled=False, env="")

    assert telegram_sender(settings) is None


def test_enabled_notify_without_token_is_refused(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(write_config, tmp_path, enabled=True, env=f"TELEGRAM_CHAT_ID={CHAT_ID}\n")

    with pytest.raises(NotifyError, match="TELEGRAM_BOT_TOKEN"):
        telegram_sender(settings)


def test_sender_from_settings_uses_env_values(write_config: WriteConfig, tmp_path: Path) -> None:
    settings = _settings(
        write_config, tmp_path, enabled=True, env=f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_ID={CHAT_ID}\n"
    )

    assert isinstance(telegram_sender(settings), TelegramSender)
