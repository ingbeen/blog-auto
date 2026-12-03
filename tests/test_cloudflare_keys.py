from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from blog_auto.images.cloudflare_keys import (
    CloudflareKey,
    CloudflareKeyError,
    key_files,
    key_path,
    read_key,
    verify_key,
)

ACCOUNT_ID = "0123456789abcdef0123456789abcdef"
API_TOKEN = "A" * 30 + "b_c-" + "9" * 19
TOKEN_FILE_NAME = "claude-oauth-token"


def _token_file(tmp_path: Path) -> Path:
    keys = tmp_path / "keys"
    keys.mkdir()
    return keys / TOKEN_FILE_NAME


def _key_file(tmp_path: Path, text: str, mode: int = 0o600) -> Path:
    path = tmp_path / "key"
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


def test_key_files_are_every_saved_file_in_name_order_skipping_dot_temp_files_and_folders(tmp_path: Path) -> None:
    token_file = _token_file(tmp_path)
    folder = token_file.parent / "cloudflare"
    folder.mkdir()
    for name in ["b@example.com", "Kim@Example.com", ".b@example.com.abcdef", "notes.txt"]:
        (folder / name).write_text("x", encoding="utf-8")
    (folder / "c@example.com").mkdir()

    names = [path.name for path in key_files(token_file)]

    assert names == ["Kim@Example.com", "b@example.com", "notes.txt"]


def test_no_key_folder_means_no_key_files(tmp_path: Path) -> None:
    assert key_files(_token_file(tmp_path)) == []


@pytest.mark.parametrize(
    "name",
    ["Main@example.com", "a@example", "../a@example.com", "a@example.com/../b", ".a@example.com", "sub1", ""],
    ids=["uppercase", "no_tld", "parent_dir", "slash", "leading_dot", "plain_name", "empty"],
)
def test_a_name_that_is_not_a_lowercase_email_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(CloudflareKeyError, match="이메일"):
        key_path(_token_file(tmp_path), name)


def test_an_email_name_points_inside_the_cloudflare_key_folder(tmp_path: Path) -> None:
    token_file = _token_file(tmp_path)

    path = key_path(token_file, "a.b+cf@mail.example.co.kr")

    assert path == token_file.parent / "cloudflare" / "a.b+cf@mail.example.co.kr"


def test_a_key_file_gives_its_account_id_and_token_ignoring_spaces_around_values(tmp_path: Path) -> None:
    path = _key_file(tmp_path, f"CF_ACCOUNT_ID = {ACCOUNT_ID} \r\nCF_API_TOKEN={API_TOKEN}\n")

    key = read_key(path)

    assert (key.account_id, key.api_token.get_secret_value()) == (ACCOUNT_ID, API_TOKEN)


def test_a_key_file_others_can_read_is_refused(tmp_path: Path) -> None:
    path = _key_file(tmp_path, f"CF_ACCOUNT_ID={ACCOUNT_ID}\nCF_API_TOKEN={API_TOKEN}\n", mode=0o644)

    with pytest.raises(CloudflareKeyError, match="chmod 600"):
        read_key(path)


@pytest.mark.parametrize(
    ("account_id", "api_token", "word"),
    [
        (ACCOUNT_ID[:-1], API_TOKEN, "계정 ID"),
        (ACCOUNT_ID.upper(), API_TOKEN, "계정 ID"),
        (ACCOUNT_ID, API_TOKEN[:39], "API 토큰"),
        (ACCOUNT_ID, API_TOKEN[:20] + "=" + API_TOKEN[21:], "API 토큰"),
        (None, API_TOKEN, "계정 ID"),
        (ACCOUNT_ID, None, "API 토큰"),
    ],
    ids=["id_31_chars", "id_uppercase", "token_39_chars", "token_with_equals", "no_id_line", "no_token_line"],
)
def test_a_value_out_of_format_is_refused_naming_which_value(
    tmp_path: Path, account_id: str | None, api_token: str | None, word: str
) -> None:
    lines = [
        *([] if account_id is None else [f"CF_ACCOUNT_ID={account_id}"]),
        *([] if api_token is None else [f"CF_API_TOKEN={api_token}"]),
    ]
    path = _key_file(tmp_path, "\n".join(lines) + "\n")

    with pytest.raises(CloudflareKeyError, match=word):
        read_key(path)


def test_a_token_of_exactly_40_characters_is_accepted(tmp_path: Path) -> None:
    path = _key_file(tmp_path, f"CF_ACCOUNT_ID={ACCOUNT_ID}\nCF_API_TOKEN={API_TOKEN[:40]}\n")

    assert read_key(path).api_token.get_secret_value() == API_TOKEN[:40]


def _key() -> CloudflareKey:
    return CloudflareKey(account_id=ACCOUNT_ID, api_token=SecretStr(API_TOKEN))


def test_verify_asks_workers_ai_of_that_account_with_the_token_and_accepts_success() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "errors": [], "result": []})

    problem = verify_key(_key(), transport=httpx.MockTransport(handler))

    assert problem is None
    assert seen[0].url.path == f"/client/v4/accounts/{ACCOUNT_ID}/ai/models/search"
    assert seen[0].headers["Authorization"] == f"Bearer {API_TOKEN}"


@pytest.mark.parametrize(
    ("status", "body", "words"),
    [
        (401, {"success": False, "errors": [{"code": 10000, "message": "Authentication"}]}, ["HTTP 401", "10000"]),
        (200, {"success": False, "errors": []}, ["HTTP 200"]),
        (502, None, ["HTTP 502"]),
    ],
    ids=["refused", "success_false", "not_json"],
)
def test_verify_reports_a_refusal_with_status_and_codes_but_never_the_token(
    status: int, body: dict[str, object] | None, words: list[str]
) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body) if body is not None else httpx.Response(status, text="<html>")

    problem = verify_key(_key(), transport=httpx.MockTransport(handler))

    assert problem is not None
    assert all(word in problem for word in words)
    assert API_TOKEN not in problem


def test_an_error_without_a_code_is_reported_without_a_code_line() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"success": False, "errors": [{"message": "x"}, {"code": None}]})

    problem = verify_key(_key(), transport=httpx.MockTransport(handler))

    assert problem is not None
    assert "HTTP 401" in problem
    assert "오류 코드" not in problem


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError, httpx.DecodingError],
    ids=["connection", "broken_body"],
)
def test_verify_reports_a_failed_exchange_as_a_problem_instead_of_raising(error: type[httpx.RequestError]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("down", request=request)

    problem = verify_key(_key(), transport=httpx.MockTransport(handler))

    assert problem is not None
    assert "답을 받지 못했습니다" in problem
