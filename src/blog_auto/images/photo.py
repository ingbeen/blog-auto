import base64
import math
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx

from blog_auto.agent.prompts import render_prompt
from blog_auto.clock import iso
from blog_auto.config import ImagesConfig, Settings
from blog_auto.db.photos import (
    RESULT_AUTH,
    RESULT_CAPACITY,
    RESULT_FAILED,
    RESULT_LIMIT,
    RESULT_OK,
    PhotoCallRecord,
    neurons_used,
    record_photo_call,
)
from blog_auto.images.cloudflare_keys import (
    ACCOUNT_EMAIL,
    API_BASE,
    SETUP_HINT,
    CloudflareKey,
    CloudflareKeyError,
    key_files,
    read_key,
)
from blog_auto.runlog import EventLog

LIMIT_CODE = 3036
CAPACITY_CODE = 3040
PAID_ONLY_CODE = 5035
NEURONS_HEADER = "cf-ai-neurons"
HTTP_TOO_MANY_REQUESTS = 429
HTTP_AUTH_REFUSED = frozenset({401, 403})
HTTP_SERVER_ERROR = 500
NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class PhotoError(Exception):
    def __init__(self, detail: str, *, stops_run: bool) -> None:
        super().__init__(detail)
        self.stops_run = stops_run


@dataclass(frozen=True)
class Photo:
    data: bytes
    suffix: str
    account: str
    neurons: float
    seed: int


class PhotoMaker(Protocol):
    def make(self, prompt: str, *, seed: int, post_id: int | None) -> Photo: ...


PhotoMakerFactory = Callable[[Settings, sqlite3.Connection, int, EventLog, Callable[[], datetime]], PhotoMaker]


def photo_prompt(scene: str) -> str:
    text = scene.strip()
    if text and text[-1] not in ".!?":
        text += "."
    return render_prompt("photo.md", scene=text).strip()


def usage_day(moment: datetime) -> str:
    return moment.astimezone(UTC).date().isoformat()


def image_suffix(data: bytes) -> str | None:
    if data.startswith(JPEG_MAGIC):
        return ".jpg"
    if data.startswith(PNG_MAGIC):
        return ".png"
    return None


Next = Literal["next"]


class CloudflarePhotoMaker:
    def __init__(
        self,
        *,
        images: ImagesConfig,
        token_file: Path,
        connection: sqlite3.Connection,
        run_id: int | None,
        now: Callable[[], datetime],
        log: EventLog,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._images = images
        self._token_file = token_file
        self._connection = connection
        self._run_id = run_id
        self._now = now
        self._log = log
        self._transport = transport
        self._sleep = sleep
        self._accounts: list[tuple[str, CloudflareKey]] | None = None
        self._set_aside: dict[str, str] = {}
        self._key_refused: set[str] = set()

    def make(self, prompt: str, *, seed: int, post_id: int | None) -> Photo:
        accounts = self._load_accounts()
        day = usage_day(self._now())
        skipped: list[str] = []
        for name, key in accounts:
            if name in self._set_aside:
                skipped.append(f"{name} {self._set_aside[name]}")
                continue
            used = neurons_used(self._connection, name, day)
            if used + self._images.photo_neurons_per_image > self._images.photo_daily_neurons:
                skipped.append(f"{name} 오늘 {used:,.0f} 뉴런 사용")
                continue
            made = self._request(name, key, prompt, seed=seed, post_id=post_id, day=day)
            if made != "next":
                return made
            skipped.append(f"{name} {self._set_aside[name]}")
        self._log.event("photo", "no_account", post_id=post_id, skipped=skipped)
        hints: list[str] = []
        if len(self._key_refused) < len(accounts):
            hints.append("한국 시각 오전 9시(00:00 UTC)에 한도가 다시 찹니다")
        if self._key_refused:
            hints.append(f"키가 거부된 계정은 scripts/save-cloudflare-key.sh 로 다시 저장하세요 ({SETUP_HINT})")
        raise PhotoError(
            f"오늘 쓸 수 있는 Cloudflare 계정이 없습니다(계정 {len(accounts)}개 — {' · '.join(skipped)})"
            f" → {' · '.join(hints)}",
            stops_run=True,
        )

    def _load_accounts(self) -> list[tuple[str, CloudflareKey]]:
        if self._accounts is not None:
            return self._accounts
        accounts: list[tuple[str, CloudflareKey]] = []
        try:
            paths = key_files(self._token_file)
        except OSError as exc:
            raise PhotoError(
                f"Cloudflare 키 폴더를 읽지 못했습니다 ({type(exc).__name__}: {exc.filename})"
                f" → 폴더 권한을 chmod 700 으로 맞추세요 ({SETUP_HINT})",
                stops_run=True,
            ) from exc
        for path in paths:
            if not ACCOUNT_EMAIL.fullmatch(path.name):
                raise PhotoError(
                    f"Cloudflare 키 폴더에 이메일이 아닌 이름의 파일이 있습니다: {path} → 지우거나"
                    f" scripts/save-cloudflare-key.sh 로 다시 저장하세요 ({SETUP_HINT})",
                    stops_run=True,
                )
            try:
                accounts.append((path.name, read_key(path)))
            except CloudflareKeyError as exc:
                raise PhotoError(f"Cloudflare 키 파일 {path.name} — {exc}", stops_run=True) from exc
        if not accounts:
            raise PhotoError(
                f"저장된 Cloudflare 계정이 없습니다 → scripts/save-cloudflare-key.sh <가입 이메일> ({SETUP_HINT})",
                stops_run=True,
            )
        self._accounts = accounts
        return accounts

    def _request(
        self, name: str, key: CloudflareKey, prompt: str, *, seed: int, post_id: int | None, day: str
    ) -> Photo | Next:
        images = self._images
        url = f"{API_BASE}/accounts/{key.account_id}/ai/run/{images.photo_model}"
        headers = {"Authorization": f"Bearer {key.api_token.get_secret_value()}"}
        fields = {
            "prompt": prompt,
            "width": str(images.photo_width),
            "height": str(images.photo_height),
            "steps": str(images.photo_steps),
            "seed": str(seed),
        }
        files = {field: (None, value) for field, value in fields.items()}
        for attempt in range(images.photo_capacity_retries + 1):
            started = time.monotonic()
            try:
                with httpx.Client(timeout=images.photo_timeout_seconds, transport=self._transport) as client:
                    response = client.post(url, headers=headers, files=files)
            except httpx.RequestError as exc:
                spent = None if isinstance(exc, NOT_SENT_ERRORS) else images.photo_neurons_per_image
                self._record(name, seed, post_id, day, started, None, (), spent, RESULT_FAILED)
                raise PhotoError(
                    f"Cloudflare 의 답을 받지 못했습니다({type(exc).__name__}) — 계정 {name}", stops_run=False
                ) from exc
            codes = _error_codes(response)
            status = response.status_code
            spent = _header_neurons(response)
            if status == httpx.codes.OK:
                return self._accept(name, response, seed=seed, post_id=post_id, day=day, started=started)
            if status == HTTP_TOO_MANY_REQUESTS and LIMIT_CODE in codes:
                self._record(name, seed, post_id, day, started, status, codes, spent, RESULT_LIMIT)
                self._set_aside[name] = f"한도 소진(HTTP {status}, 코드 {LIMIT_CODE})"
                return "next"
            if status == HTTP_TOO_MANY_REQUESTS and CAPACITY_CODE in codes:
                self._record(name, seed, post_id, day, started, status, codes, spent, RESULT_CAPACITY)
                if attempt < images.photo_capacity_retries:
                    self._sleep(images.photo_capacity_wait_seconds)
                    continue
                raise PhotoError(
                    f"Cloudflare 가 바쁘다고 알렸습니다(코드 {CAPACITY_CODE}, {attempt + 1}번)",
                    stops_run=False,
                )
            if status in HTTP_AUTH_REFUSED and PAID_ONLY_CODE in codes:
                self._record(name, seed, post_id, day, started, status, codes, spent, RESULT_FAILED)
                raise PhotoError(
                    f"모델 {images.photo_model} 은 Workers Paid 전용입니다(코드 {PAID_ONLY_CODE})"
                    " → config.toml 의 [images] photo_model 을 무료 모델로 바꾸세요",
                    stops_run=True,
                )
            if status in HTTP_AUTH_REFUSED:
                self._record(name, seed, post_id, day, started, status, codes, spent, RESULT_AUTH)
                self._set_aside[name] = f"키 거부(HTTP {status}{_codes_text(codes)})"
                self._key_refused.add(name)
                return "next"
            if spent is None and status >= HTTP_SERVER_ERROR:
                spent = images.photo_neurons_per_image
            self._record(name, seed, post_id, day, started, status, codes, spent, RESULT_FAILED)
            raise PhotoError(
                f"Cloudflare 가 실패를 알렸습니다(HTTP {status}{_codes_text(codes)}) — 계정 {name}", stops_run=False
            )
        raise RuntimeError(f"내부 불변조건 위반: 바쁨 재시도 {images.photo_capacity_retries}번 뒤에도 끝나지 않음")

    def _accept(
        self, name: str, response: httpx.Response, *, seed: int, post_id: int | None, day: str, started: float
    ) -> Photo:
        neurons = _neurons(response, self._images.photo_neurons_per_image)
        data = _image_data(response)
        suffix = None if data is None else image_suffix(data)
        if data is None or suffix is None:
            self._record(name, seed, post_id, day, started, response.status_code, (), neurons, RESULT_FAILED)
            raise PhotoError(f"Cloudflare 응답에 그림(JPEG · PNG)이 없습니다 — 계정 {name}", stops_run=False)
        self._record(name, seed, post_id, day, started, response.status_code, (), neurons, RESULT_OK)
        return Photo(data=data, suffix=suffix, account=name, neurons=neurons, seed=seed)

    def _record(
        self,
        name: str,
        seed: int,
        post_id: int | None,
        day: str,
        started: float,
        status: int | None,
        codes: tuple[int, ...],
        neurons: float | None,
        result: str,
    ) -> None:
        images = self._images
        elapsed = round(time.monotonic() - started, 2)
        record_photo_call(
            self._connection,
            self._run_id,
            PhotoCallRecord(
                post_id=post_id,
                account=name,
                model=images.photo_model,
                width=images.photo_width,
                height=images.photo_height,
                steps=images.photo_steps,
                seed=seed,
                http_status=status,
                error_codes=",".join(str(code) for code in codes) or None,
                neurons=neurons,
                elapsed_seconds=elapsed,
                result=result,
                usage_day=day,
                created_at=iso(self._now()),
            ),
        )
        self._log.event(
            "photo",
            "call",
            post_id=post_id,
            account=name,
            seed=seed,
            http_status=status,
            codes=list(codes),
            neurons=neurons,
            seconds=elapsed,
            result=result,
        )


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _error_codes(response: httpx.Response) -> tuple[int, ...]:
    errors = _json(response).get("errors")
    if not isinstance(errors, list):
        return ()
    return tuple(
        code
        for error in errors
        if isinstance(error, dict) and isinstance(code := error.get("code"), int) and not isinstance(code, bool)
    )


def _codes_text(codes: tuple[int, ...]) -> str:
    return f", 코드 {' · '.join(str(code) for code in codes)}" if codes else ""


def _header_neurons(response: httpx.Response) -> float | None:
    try:
        value = float(response.headers[NEURONS_HEADER])
    except (KeyError, ValueError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _neurons(response: httpx.Response, fallback: float) -> float:
    value = _header_neurons(response)
    return fallback if value is None else value


def _image_data(response: httpx.Response) -> bytes | None:
    result = _json(response).get("result")
    encoded = result.get("image") if isinstance(result, dict) else None
    if not isinstance(encoded, str):
        return None
    try:
        return base64.b64decode(encoded, validate=True)
    except ValueError:
        return None


def cloudflare_photo_maker(
    settings: Settings, connection: sqlite3.Connection, run_id: int, log: EventLog, now: Callable[[], datetime]
) -> PhotoMaker:
    return CloudflarePhotoMaker(
        images=settings.images,
        token_file=settings.agent.token_file,
        connection=connection,
        run_id=run_id,
        now=now,
        log=log,
    )
