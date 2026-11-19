"""알림 — 조용한 시간 판정(D81), 상한에 맞춘 나누기, 텔레그램 sendMessage 요청 · 재시도 · 비밀값 가림 (DESIGN §7.8).

상한 · 무음 · 재시도 대기는 Bot API 문서의 sendMessage(「1-4096 characters」) · ResponseParameters(retry_after).
"""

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
    # 예시 설정 그대로 — 평일 00:00 ~ 08:00, 토 · 일 · 공휴일 00:00 ~ 10:00, KR
    return load_settings(write_config({}), tmp_path / ".env").notify


# ---------------------------------------------------------------- 조용한 시간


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
def test_quiet_window_by_day_kind(notify: NotifyConfig, moment: datetime, quiet: bool, day_kind: str) -> None:
    """평일은 00:00 ~ 08:00, 토 · 일 · 공휴일은 00:00 ~ 10:00 이 무음 — 시작은 포함, 끝은 제외.

    Given: 예시 설정의 무음 구간, 경계 시각
    When: 무음인지 판정하면
    Then: 무음 여부와 날의 종류
    """
    window = quiet_window(moment, notify)

    assert (window.quiet, window.day_kind) == (quiet, day_kind)


def test_quiet_window_uses_kst_date_and_time(notify: NotifyConfig) -> None:
    """다른 시간대로 받은 시각도 KST 로 바꿔 판정한다 — UTC 23:30 은 KST 다음 날 08:30.

    Given: 2026-11-19 23:30 UTC (= 2026-11-20 금 08:30 KST)
    When: 판정하면
    Then: 평일 · 무음 아님
    """
    moment = datetime(2026, 11, 19, 23, 30, tzinfo=UTC)

    window = quiet_window(moment, notify)

    assert (window.quiet, window.day_kind) == (False, "평일")


def test_quiet_window_refuses_naive_time(notify: NotifyConfig) -> None:
    """시간대 없는 시각은 어느 날인지 몰라 거부한다.

    Given: 시간대 없는 시각
    When: 판정하면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="시간대"):
        quiet_window(datetime(2026, 11, 20, 7, 0), notify)


# ---------------------------------------------------------------- 나누기


def test_short_message_is_sent_as_is() -> None:
    """상한 안이면 그대로 한 통.

    Given: 상한과 같은 길이의 글
    When: 나누면
    Then: 그대로 한 통
    """
    text = "가" * TEXT_MAX_UNITS

    assert split_message(text) == [text]


def test_long_message_is_split_by_lines_with_part_headers() -> None:
    """상한을 넘으면 줄 단위로 나누고 「(n/전체)」 줄을 붙인다 — 머리말을 빼고 이으면 원래 줄 그대로.

    Given: 상한 40 에 20자 줄 다섯
    When: 나누면
    Then: 모든 통이 40 이하, 머리말은 (1/n) ~ (n/n), 머리말을 뺀 줄이 원래 줄과 같다
    """
    lines = [f"{index}" * 20 for index in range(5)]

    parts = split_message("\n".join(lines), limit=40)

    assert all(len(part) <= 40 for part in parts)
    assert [part.split("\n", 1)[0] for part in parts] == [f"({n}/{len(parts)})" for n in range(1, len(parts) + 1)]
    assert [line for part in parts for line in part.split("\n")[1:]] == lines


def test_line_longer_than_limit_is_cut() -> None:
    """한 줄이 상한보다 길면 그 줄을 자른다.

    Given: 상한 40, 100자 한 줄
    When: 나누면
    Then: 모든 통이 40 이하, 머리말을 뺀 조각을 이으면 원래 줄
    """
    line = "나" * 100

    parts = split_message(line, limit=40)

    assert all(len(part) <= 40 for part in parts)
    assert "".join(part.split("\n", 1)[1] for part in parts) == line


def test_character_outside_bmp_counts_as_two() -> None:
    """BMP 밖 문자는 UTF-16 으로 2 — 상한을 보수적으로 센다.

    Given: 상한 40, BMP 밖 문자 30개(60 단위)
    When: 나누면
    Then: 두 통 이상으로 나뉜다
    """
    text = "\U00020000" * 30

    assert len(split_message(text, limit=40)) >= 2


def test_empty_message_is_refused() -> None:
    """텔레그램은 1자 이상만 받는다.

    Given: 공백뿐인 글
    When: 나누면
    Then: ValueError
    """
    with pytest.raises(ValueError, match="빈 메시지"):
        split_message(" \n ")


# ---------------------------------------------------------------- 텔레그램


class Recorder:
    """정해 둔 응답을 차례로 돌려주고 받은 요청을 기록하는 가짜 텔레그램."""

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
    """sendMessage 에 chat_id · text · disable_notification 을 JSON 으로 보낸다.

    Given: 성공하는 텔레그램
    When: 무음으로 한 통 보내면
    Then: 요청 주소 /bot<토큰>/sendMessage, 본문 세 칸, 기다림 없음
    """
    recorder, sleeps = Recorder([OK]), []

    _sender(recorder, sleeps).send("요약", silent=True)

    assert recorder.requests[0].url.path == f"/bot{TOKEN}/sendMessage"
    assert recorder.payloads() == [{"chat_id": CHAT_ID, "text": "요약", "disable_notification": True}]
    assert sleeps == []


def test_secrets_are_masked_before_sending() -> None:
    """알림 글에 섞인 비밀값(설정의 값 · 봇 토큰 꼴)을 가린 뒤 보낸다 (DESIGN §10).

    Given: 사유에 API 키와 봇 토큰이 섞인 글
    When: 보내면
    Then: 보낸 글에 둘 다 없음
    """
    recorder = Recorder([OK])

    _sender(recorder, [], secrets=("naver-secret-0001",)).send(f"실패 naver-secret-0001 · {TOKEN}", silent=False)

    sent = str(recorder.payloads()[0]["text"])
    assert "naver-secret-0001" not in sent
    assert TOKEN not in sent


def test_long_text_goes_in_several_messages() -> None:
    """상한을 넘는 글은 나눠 여러 통으로 보낸다.

    Given: 상한의 두 배가 넘는 글
    When: 보내면
    Then: 요청이 두 번 이상, 모두 상한 이하
    """
    recorder = Recorder([OK, OK, OK])

    _sender(recorder, []).send("\n".join(["다" * 1000] * 9), silent=False)

    texts = [str(payload["text"]) for payload in recorder.payloads()]
    assert len(texts) >= 2
    assert all(len(text) <= TEXT_MAX_UNITS for text in texts)


def test_flood_control_waits_retry_after_then_retries() -> None:
    """429 면 retry_after 만큼 기다렸다 한 번 더 보낸다.

    Given: 429(retry_after 3) 뒤 성공
    When: 보내면
    Then: 3초 기다리고 두 번 요청
    """
    limited = httpx.Response(
        429, json={"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 3}}
    )
    recorder, sleeps = Recorder([limited, OK]), []

    _sender(recorder, sleeps).send("요약", silent=False)

    assert sleeps == [3.0]
    assert len(recorder.requests) == 2


def test_connection_error_is_retried_once() -> None:
    """연결 오류는 한 번 다시 보낸다.

    Given: 연결 오류 뒤 성공
    When: 보내면
    Then: 두 번 요청, 성공
    """
    recorder, sleeps = Recorder([httpx.ConnectError("down"), OK]), []

    _sender(recorder, sleeps).send("요약", silent=False)

    assert len(recorder.requests) == 2
    assert len(sleeps) == 1


def test_server_error_twice_fails_without_leaking_token() -> None:
    """두 번 다 5xx 면 NotifyError — 메시지에 토큰이 없다.

    Given: 502 두 번
    When: 보내면
    Then: NotifyError, 메시지에 HTTP 502 · 토큰 없음, 요청 두 번
    """
    recorder = Recorder([httpx.Response(502), httpx.Response(502)])

    with pytest.raises(NotifyError) as excinfo:
        _sender(recorder, []).send("요약", silent=False)

    assert "HTTP 502" in str(excinfo.value)
    assert TOKEN not in str(excinfo.value)
    assert len(recorder.requests) == 2


def test_rejected_token_is_not_retried_and_tells_what_to_check() -> None:
    """401 같은 거절은 다시 보내지 않고 .env 를 확인하라고 알린다.

    Given: 401
    When: 보내면
    Then: NotifyError(SETUP 안내), 요청 한 번
    """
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
    """알림을 끄면 보내는 쪽이 없다.

    Given: [notify] enabled = false
    When: 보내는 쪽을 만들면
    Then: None
    """
    settings = _settings(write_config, tmp_path, enabled=False, env="")

    assert telegram_sender(settings) is None


def test_enabled_notify_without_token_is_refused(write_config: WriteConfig, tmp_path: Path) -> None:
    """알림을 켰는데 토큰 · chat id 가 없으면 NotifyError — 사전 점검이 시작을 거부한다 (P7).

    Given: 켠 알림, chat id 만 있는 .env
    When: 보내는 쪽을 만들면
    Then: NotifyError(무엇을 넣을지)
    """
    settings = _settings(write_config, tmp_path, enabled=True, env=f"TELEGRAM_CHAT_ID={CHAT_ID}\n")

    with pytest.raises(NotifyError, match="TELEGRAM_BOT_TOKEN"):
        telegram_sender(settings)


def test_sender_from_settings_uses_env_values(write_config: WriteConfig, tmp_path: Path) -> None:
    """켠 알림과 두 값이 있으면 보내는 쪽을 만든다.

    Given: 켠 알림, 토큰 · chat id 가 있는 .env
    When: 보내는 쪽을 만들면
    Then: TelegramSender
    """
    settings = _settings(
        write_config, tmp_path, enabled=True, env=f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_ID={CHAT_ID}\n"
    )

    assert isinstance(telegram_sender(settings), TelegramSender)
