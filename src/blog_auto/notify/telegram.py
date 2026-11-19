"""텔레그램 Bot API `sendMessage` 를 httpx 로 직접 부른다 — 단방향, 조종 기능 없음 (D80, DESIGN §7.8).

글자 수 상한 · 무음 · 재시도 대기는 Bot API 문서(https://core.telegram.org/bots/api)의 sendMessage · ResponseParameters.
"""

import time
from collections.abc import Callable, Sequence
from typing import Any, Protocol

import httpx

from blog_auto.config import Settings
from blog_auto.masking import mask_secrets

API_BASE = "https://api.telegram.org"
# 「Text of the message to be sent, 1-4096 characters after entities parsing」 — parse_mode 없이 보내 글자 그대로.
# 글자를 UTF-16 단위로 센다 — BMP 밖 문자를 2로 세는 쪽으로 잡아도 넘지 않게
TEXT_MAX_UNITS = 4096
PART_HEADER_RESERVE = 16  # 나눠 보낼 때 앞에 붙이는 「(2/3)」 줄 자리
TIMEOUT_SECONDS = 30
RETRY_WAIT_SECONDS = 5
RETRY_AFTER_MAX_SECONDS = 60
HTTP_TOO_MANY_REQUESTS = 429
HTTP_SERVER_ERROR = 500
SETUP_HINT = "→ .env 의 TELEGRAM_BOT_TOKEN · TELEGRAM_CHAT_ID 를 확인하세요 (docs/SETUP.md §10)"


class NotifyError(Exception):
    """알림을 보내지 못함 — 메시지는 비밀값을 가린 것이라 그대로 보여 줘도 된다."""


class Sender(Protocol):
    def send(self, text: str, *, silent: bool) -> None: ...


class TelegramSender:
    def __init__(
        self,
        *,
        token: str,
        chat_id: str,
        known_secrets: Sequence[str],
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._url = f"{API_BASE}/bot{token}/sendMessage"
        self._chat_id = chat_id
        self._secrets = (*known_secrets, token, chat_id)
        self._transport = transport
        self._sleep = sleep

    def send(self, text: str, *, silent: bool) -> None:
        """비밀값을 가린 뒤 상한에 맞춰 나눠 보낸다. 한 통이라도 못 보내면 NotifyError."""
        parts = split_message(mask_secrets(text, self._secrets))
        with httpx.Client(timeout=TIMEOUT_SECONDS, transport=self._transport) as client:
            for part in parts:
                self._post(client, part, silent)

    def _post(self, client: httpx.Client, text: str, silent: bool) -> None:
        payload = {"chat_id": self._chat_id, "text": text, "disable_notification": silent}
        for attempt in (1, 2):
            wait: float | None = None
            try:
                response = client.post(self._url, json=payload)
            except httpx.TransportError as exc:
                # 예외 문구에 주소(토큰 포함)가 들어갈 수 있어 이름만 싣는다
                problem = f"텔레그램에 연결하지 못했습니다 ({type(exc).__name__})"
                wait = RETRY_WAIT_SECONDS
            else:
                body = _json(response)
                if response.status_code == httpx.codes.OK and body.get("ok") is True:
                    return
                problem = f"텔레그램이 거절했습니다 — HTTP {response.status_code} {body.get('description', '')}".strip()
                if response.status_code == HTTP_TOO_MANY_REQUESTS:
                    wait = min(_retry_after(body) or RETRY_WAIT_SECONDS, RETRY_AFTER_MAX_SECONDS)
                elif response.status_code >= HTTP_SERVER_ERROR:
                    wait = RETRY_WAIT_SECONDS
                else:
                    problem = f"{problem} {SETUP_HINT}"
            if wait is None or attempt == 2:
                raise NotifyError(mask_secrets(problem, self._secrets))
            self._sleep(wait)


def telegram_sender(settings: Settings) -> TelegramSender | None:
    """알림을 껐으면 None. 켰는데 토큰 · chat id 가 없으면 NotifyError — 사전 점검이 시작을 거부한다."""
    if not settings.notify.enabled:
        return None
    token, chat_id = settings.telegram_bot_token, settings.telegram_chat_id
    if token is None or chat_id is None:
        raise NotifyError(
            "알림을 켰는데 .env 에 TELEGRAM_BOT_TOKEN · TELEGRAM_CHAT_ID 가 없습니다"
            " → docs/SETUP.md §10 대로 넣거나 config.toml 의 [notify] enabled = false 로 끄세요"
        )
    return TelegramSender(
        token=token.get_secret_value(), chat_id=chat_id.get_secret_value(), known_secrets=settings.secret_values()
    )


def split_message(text: str, limit: int = TEXT_MAX_UNITS) -> list[str]:
    """상한을 넘으면 줄 단위로 나누고 「(n/전체)」 줄을 붙인다. 한 줄이 상한보다 길면 그 줄을 자른다."""
    if not text.strip():
        raise ValueError("빈 메시지는 보낼 수 없습니다")
    if _units(text) <= limit:
        return [text]
    body_limit = limit - PART_HEADER_RESERVE
    parts: list[str] = []
    current = ""
    for line in text.split("\n"):
        for piece in _cut(line, body_limit):
            candidate = f"{current}\n{piece}" if current else piece
            if _units(candidate) <= body_limit:
                current = candidate
            else:
                parts.append(current)
                current = piece
    parts.append(current)
    return [f"({number}/{len(parts)})\n{part}" for number, part in enumerate(parts, start=1)]


def _cut(line: str, limit: int) -> list[str]:
    if _units(line) <= limit:
        return [line]
    pieces: list[str] = []
    current = ""
    for char in line:
        if _units(current + char) > limit:
            pieces.append(current)
            current = ""
        current += char
    pieces.append(current)
    return pieces


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _retry_after(body: dict[str, Any]) -> float | None:
    parameters = body.get("parameters")
    value = parameters.get("retry_after") if isinstance(parameters, dict) else None
    return float(value) if isinstance(value, int | float) else None
