import base64
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from blog_auto.clock import KST
from blog_auto.config import ImagesConfig, load_settings
from blog_auto.db.connection import connect
from blog_auto.db.photos import RESULT_MANUAL, PhotoCallRecord, record_photo_call
from blog_auto.images.photo import CloudflarePhotoMaker, PhotoError, photo_prompt, usage_day

REPO_ROOT = Path(__file__).resolve().parent.parent
IMAGES = load_settings(REPO_ROOT / "tests" / "fixtures" / "config.toml", REPO_ROOT / "config" / "missing.env").images
NOW = datetime(2026, 12, 3, 10, 0, tzinfo=KST)
TODAY = "2026-12-03"
JPEG = b"\xff\xd8\xff fake jpeg"
TOKENS = {"a@example.com": "A" * 40, "b@example.com": "B" * 40}
ACCOUNT_IDS = {"a@example.com": "a" * 32, "b@example.com": "b" * 32}
Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class Events:
    seen: list[tuple[str, str, dict[str, object]]] = field(default_factory=list)

    def event(self, step: str, event: str, **data: object) -> None:
        self.seen.append((step, event, data))


@dataclass
class Bench:
    token_file: Path
    connection: sqlite3.Connection
    events: Events
    requests: list[httpx.Request]
    sleeps: list[float]

    def maker(self, handler: Handler, images: ImagesConfig = IMAGES) -> CloudflarePhotoMaker:
        def record(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        return CloudflarePhotoMaker(
            images=images,
            token_file=self.token_file,
            connection=self.connection,
            run_id=None,
            now=lambda: NOW,
            log=self.events,
            transport=httpx.MockTransport(record),
            sleep=self.sleeps.append,
        )

    def results(self) -> list[tuple[str, str, float | None]]:
        rows = self.connection.execute("SELECT ACCOUNT, RESULT, NEURONS FROM photo_calls ORDER BY ID").fetchall()
        return [(row[0], row[1], row[2]) for row in rows]

    def used(self, account: str, neurons: float) -> None:
        record_photo_call(
            self.connection,
            None,
            PhotoCallRecord(
                post_id=None,
                account=account,
                model="m",
                width=None,
                height=None,
                steps=None,
                seed=None,
                http_status=None,
                error_codes=None,
                neurons=neurons,
                elapsed_seconds=None,
                result=RESULT_MANUAL,
                usage_day=TODAY,
                created_at="t",
            ),
        )


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    keys = tmp_path / "keys"
    folder = keys / "cloudflare"
    folder.mkdir(parents=True)
    for name, token in TOKENS.items():
        path = folder / name
        path.write_text(f"CF_ACCOUNT_ID={ACCOUNT_IDS[name]}\nCF_API_TOKEN={token}\n", encoding="utf-8")
        path.chmod(0o600)
    return Bench(keys / "claude-oauth-token", connect(tmp_path / "blog.db"), Events(), [], [])


def _ok(neurons: str | None = "2250.00") -> httpx.Response:
    headers = {} if neurons is None else {"cf-ai-neurons": neurons}
    body = {"success": True, "errors": [], "result": {"image": base64.b64encode(JPEG).decode()}}
    return httpx.Response(200, json=body, headers=headers)


def _error(status: int, code: int) -> httpx.Response:
    return httpx.Response(status, json={"success": False, "errors": [{"code": code, "message": "x"}], "result": None})


def _by_account(responses: dict[str, list[httpx.Response]]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        account = next(
            name for name, account_id in ACCOUNT_IDS.items() if f"/accounts/{account_id}/" in request.url.path
        )
        return responses[account].pop(0)

    return handler


def _fields(request: httpx.Request) -> dict[str, str]:
    content = request.read().decode("utf-8")
    fields: dict[str, str] = {}
    for part in content.split("--")[1:]:
        if 'name="' not in part:
            continue
        name = part.split('name="', 1)[1].split('"', 1)[0]
        fields[name] = part.split("\r\n\r\n", 1)[1].rsplit("\r\n", 1)[0]
    return fields


def test_photo_is_asked_as_multipart_from_the_first_account_and_recorded_with_the_header_neurons(
    bench: Bench,
) -> None:
    photo = bench.maker(lambda _: _ok()).make("a prompt", seed=42, post_id=None)

    request = bench.requests[0]
    assert (photo.data, photo.suffix, photo.account, photo.neurons, photo.seed) == (
        JPEG,
        ".jpg",
        "a@example.com",
        2250.0,
        42,
    )
    assert request.url.path == f"/client/v4/accounts/{'a' * 32}/ai/run/{IMAGES.photo_model}"
    assert request.headers["Authorization"] == f"Bearer {TOKENS['a@example.com']}"
    assert _fields(request) == {
        "prompt": "a prompt",
        "width": str(IMAGES.photo_width),
        "height": str(IMAGES.photo_height),
        "steps": str(IMAGES.photo_steps),
        "seed": "42",
    }
    assert bench.results() == [("a@example.com", "OK", 2250.0)]


@pytest.mark.parametrize("header", [None, "nan", "-5", "many"], ids=["missing", "nan", "negative", "not_number"])
def test_a_missing_or_unusable_neurons_header_counts_the_configured_value(bench: Bench, header: str | None) -> None:
    bench.maker(lambda _: _ok(header)).make("p", seed=1, post_id=None)

    assert bench.results() == [("a@example.com", "OK", IMAGES.photo_neurons_per_image)]


@pytest.mark.parametrize(
    ("used", "account"),
    [(IMAGES.photo_daily_neurons - IMAGES.photo_neurons_per_image, "a@example.com"), (8000.0, "b@example.com")],
    ids=["exactly_fits", "would_pass_the_limit"],
)
def test_an_account_is_skipped_only_when_one_more_photo_would_pass_its_daily_limit(
    bench: Bench, used: float, account: str
) -> None:
    bench.used("a@example.com", used)

    photo = bench.maker(lambda _: _ok()).make("p", seed=1, post_id=None)

    assert photo.account == account


def test_a_limit_refusal_sets_the_account_aside_for_the_run_and_the_next_account_draws(bench: Bench) -> None:
    maker = bench.maker(_by_account({"a@example.com": [_error(429, 3036)], "b@example.com": [_ok(), _ok()]}))

    first = maker.make("p", seed=1, post_id=None)
    second = maker.make("p", seed=2, post_id=None)

    assert (first.account, second.account) == ("b@example.com", "b@example.com")
    assert len(bench.requests) == 3
    assert bench.results()[0] == ("a@example.com", "LIMIT", None)


def test_busy_is_tried_again_on_the_same_account_after_waiting(bench: Bench) -> None:
    responses = [_error(429, 3040), _ok()]

    photo = bench.maker(lambda _: responses.pop(0)).make("p", seed=1, post_id=None)

    assert photo.account == "a@example.com"
    assert bench.sleeps == [IMAGES.photo_capacity_wait_seconds]
    assert [result for _, result, _ in bench.results()] == ["CAPACITY", "OK"]


def test_busy_until_the_retries_run_out_fails_only_this_photo(bench: Bench) -> None:
    maker = bench.maker(lambda _: _error(429, 3040))

    with pytest.raises(PhotoError, match="3040") as caught:
        maker.make("p", seed=1, post_id=None)

    assert caught.value.stops_run is False
    assert len(bench.requests) == IMAGES.photo_capacity_retries + 1


def test_a_refused_key_sets_that_account_aside_and_the_next_account_draws(bench: Bench) -> None:
    maker = bench.maker(_by_account({"a@example.com": [_error(401, 10000)], "b@example.com": [_ok()]}))

    photo = maker.make("p", seed=1, post_id=None)

    assert photo.account == "b@example.com"
    assert bench.results()[0] == ("a@example.com", "AUTH", None)


def test_a_paid_only_model_stops_the_run(bench: Bench) -> None:
    with pytest.raises(PhotoError, match="Workers Paid") as caught:
        bench.maker(lambda _: _error(403, 5035)).make("p", seed=1, post_id=None)

    assert caught.value.stops_run is True


def test_no_account_left_stops_the_run_and_says_why_for_each(bench: Bench) -> None:
    bench.used("a@example.com", 9000.0)
    maker = bench.maker(_by_account({"a@example.com": [], "b@example.com": [_error(401, 10000)]}))

    with pytest.raises(PhotoError, match="오늘 쓸 수 있는 Cloudflare 계정이 없습니다") as caught:
        maker.make("p", seed=1, post_id=None)

    message = str(caught.value)
    assert caught.value.stops_run is True
    assert "a@example.com 오늘 9,000 뉴런 사용" in message
    assert "b@example.com 키 거부(HTTP 401" in message
    assert "오전 9시" in message
    assert "scripts/save-cloudflare-key.sh" in message


def test_when_every_key_is_refused_the_message_says_to_save_keys_not_to_wait(bench: Bench) -> None:
    maker = bench.maker(_by_account({"a@example.com": [_error(401, 10000)], "b@example.com": [_error(403, 10000)]}))

    with pytest.raises(PhotoError) as caught:
        maker.make("p", seed=1, post_id=None)

    assert "scripts/save-cloudflare-key.sh" in str(caught.value)
    assert "오전 9시" not in str(caught.value)


@pytest.mark.parametrize(
    ("failure", "neurons"),
    [
        ("connection", None),
        ("connect_timeout", None),
        ("read_timeout", IMAGES.photo_neurons_per_image),
        ("no_image", IMAGES.photo_neurons_per_image),
        ("server_error", IMAGES.photo_neurons_per_image),
        ("bad_request", None),
    ],
)
def test_a_failed_exchange_fails_only_this_photo_and_counts_neurons_unless_it_never_left(
    bench: Bench, failure: str, neurons: float | None
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "connection":
            raise httpx.ConnectError("down", request=request)
        if failure == "connect_timeout":
            raise httpx.ConnectTimeout("slow", request=request)
        if failure == "read_timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if failure == "no_image":
            return httpx.Response(200, json={"success": True, "result": {"image": "not base64!"}})
        if failure == "bad_request":
            return _error(400, 5006)
        return _error(500, 1000)

    with pytest.raises(PhotoError) as caught:
        bench.maker(handler).make("p", seed=1, post_id=None)

    assert caught.value.stops_run is False
    assert bench.results() == [("a@example.com", "FAILED", neurons)]


def test_an_error_answer_that_says_its_neurons_is_counted_with_them(bench: Bench) -> None:
    responses = [httpx.Response(500, json={"success": False, "errors": []}, headers={"cf-ai-neurons": "1500"})]

    with pytest.raises(PhotoError):
        bench.maker(lambda _: responses.pop(0)).make("p", seed=1, post_id=None)

    assert bench.results() == [("a@example.com", "FAILED", 1500.0)]


def test_the_api_token_never_appears_in_errors_or_run_events(bench: Bench) -> None:
    maker = bench.maker(_by_account({"a@example.com": [_error(401, 10000)], "b@example.com": [_error(500, 1)]}))

    with pytest.raises(PhotoError) as caught:
        maker.make("p", seed=1, post_id=None)

    texts = [str(caught.value), *(str(data) for _, _, data in bench.events.seen)]
    assert all(token not in text for token in TOKENS.values() for text in texts)


@pytest.mark.parametrize(
    ("setup", "word"),
    [
        ("no_folder", "저장된 Cloudflare 계정이 없습니다"),
        ("unreadable_folder", "키 폴더를 읽지 못했습니다"),
        ("not_email", "이메일이 아닌 이름"),
        ("bad_key", "계정 ID"),
    ],
)
def test_key_folder_problems_stop_the_run_before_any_request(bench: Bench, setup: str, word: str) -> None:
    folder = bench.token_file.parent / "cloudflare"
    if setup == "no_folder":
        for path in folder.iterdir():
            path.unlink()
        folder.rmdir()
    elif setup == "unreadable_folder":
        folder.chmod(0o600)
    elif setup == "not_email":
        (folder / "notes.txt").write_text("x", encoding="utf-8")
    else:
        (folder / "a@example.com").write_text("CF_ACCOUNT_ID=short\nCF_API_TOKEN=" + "t" * 40 + "\n", encoding="utf-8")

    with pytest.raises(PhotoError, match=word) as caught:
        bench.maker(lambda _: _ok()).make("p", seed=1, post_id=None)

    assert caught.value.stops_run is True
    assert bench.requests == []


@pytest.mark.parametrize(
    ("moment", "day"),
    [(datetime(2026, 12, 3, 8, 59, tzinfo=KST), "2026-12-02"), (datetime(2026, 12, 3, 9, 0, tzinfo=KST), "2026-12-03")],
    ids=["before_9am_kst", "from_9am_kst"],
)
def test_the_usage_day_is_the_utc_date(moment: datetime, day: str) -> None:
    assert usage_day(moment) == day


@pytest.mark.parametrize("scene", ["a bowl of rice on a table", "a bowl of rice on a table.  "])
def test_the_photo_prompt_wraps_the_scene_with_the_style_and_ends_it_with_a_period(scene: str) -> None:
    prompt = photo_prompt(scene)

    assert "a bowl of rice on a table. " in prompt
    assert not prompt.startswith("a bowl of rice")
    assert "  " not in prompt
    assert "\n" not in prompt
