from collections.abc import Callable
from pathlib import Path

import pytest

from blog_auto.config import load_settings
from blog_auto.db.connection import connect
from blog_auto.images.cloudflare_keys import CloudflareKeyError
from blog_auto.private_values import (
    ACCOUNT,
    CLOUDFLARE_ACCOUNT_ID,
    CLOUDFLARE_EMAIL,
    ID_MIN_CHARS,
    MY_BLOG,
    MY_BLOG_NAME,
    MY_COMMENT,
    MY_TITLE,
    OTHER_BLOG,
    OTHER_LOG_NO,
    OTHER_TITLE,
    TEXT_MIN_CHARS,
    Hit,
    PrivateValue,
    db_values,
    find_hits,
    sample_values,
    searchable,
    settings_values,
    staged_versions,
)

WriteConfig = Callable[[dict[str, str]], Path]
NBSP = chr(0x00A0)
ZWSP = chr(0x200B)
TEST_TOKEN_LINE = 'token_file = "~/.blog-auto/keys/claude-oauth-token"'


def test_a_hit_names_the_path_and_kind_but_never_the_value() -> None:
    value = PrivateValue(OTHER_BLOG, "someone_blog")

    hits = find_hits([("tests/test_a.py", 'URL = "https://blog.naver.com/someone_blog/1"')], [value])

    assert hits == [Hit(path="tests/test_a.py", kind=OTHER_BLOG.label, count=1)]
    assert "someone_blog" not in hits[0].describe()


def test_a_value_in_the_path_is_found_and_masked_in_the_report() -> None:
    value = PrivateValue(OTHER_BLOG, "someone_blog")

    hits = find_hits([("style_packs/someone_blog/tone.md", "")], [value])

    assert hits == [Hit(path=f"style_packs/<{OTHER_BLOG.label}>/tone.md", kind=OTHER_BLOG.label, count=1)]


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("keys/claude/acct", 1),
        ("acct@example.com", 1),
        ("ACCT 계정", 1),
        ("acct1 · my_acct · acct-2", 0),
    ],
)
def test_ids_match_only_as_whole_words(text: str, count: int) -> None:
    hits = find_hits([("docs/a.md", text)], [PrivateValue(ACCOUNT, "acct")])

    assert sum(hit.count for hit in hits) == count


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ('BOX_ID = "naverComment_201_123456789012"', 1),
        ("https://blog.naver.com/a_blog/123456789012?fromRss=true", 1),
        ("1234567890123", 0),
    ],
)
def test_post_numbers_are_found_inside_element_ids_but_not_inside_longer_numbers(text: str, count: int) -> None:
    hits = find_hits([("tests/test_a.py", text)], [PrivateValue(OTHER_LOG_NO, "123456789012")])

    assert sum(hit.count for hit in hits) == count


def test_values_shorter_than_their_kind_minimum_are_not_searched() -> None:
    values = [
        PrivateValue(ACCOUNT, "a" * ID_MIN_CHARS),
        PrivateValue(ACCOUNT, "b" * (ID_MIN_CHARS - 1)),
        PrivateValue(MY_TITLE, "가" * TEXT_MIN_CHARS),
        PrivateValue(MY_TITLE, "나" * (TEXT_MIN_CHARS - 1)),
        PrivateValue(ACCOUNT, "a" * ID_MIN_CHARS),
    ]

    kept, skipped = searchable(values)

    assert kept == [PrivateValue(ACCOUNT, "a" * ID_MIN_CHARS), PrivateValue(MY_TITLE, "가" * TEXT_MIN_CHARS)]
    assert skipped == 2


def test_short_korean_blog_name_is_still_searched() -> None:
    kept, _ = searchable([PrivateValue(MY_BLOG_NAME, "돈길"), PrivateValue(MY_BLOG_NAME, "돈공부")])

    hits = find_hits([("docs/a.md", "블로그 돈공부 소개")], kept)

    assert [value.value for value in kept] == ["돈길", "돈공부"]
    assert [hit.path for hit in hits] == ["docs/a.md"]


def test_values_are_searched_without_their_surrounding_spaces() -> None:
    kept, _ = searchable([PrivateValue(OTHER_TITLE, "  남의 글 제목 예시입니다 \n")])

    hits = find_hits([("docs/a.md", "「남의 글 제목 예시입니다」를 옮겨 적음")], kept)

    assert kept == [PrivateValue(OTHER_TITLE, "남의 글 제목 예시입니다")]
    assert sum(hit.count for hit in hits) == 1


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (f"남의 글{NBSP}제목  예시입니다", "「남의 글 제목 예시입니다」"),
        (f"{ZWSP}남의 글 제목 예시입니다", "남의 글 제목\n예시입니다"),
        ("남의 글 제목 예시입니다", f"남의 글{ZWSP} 제목 예시입니다"),
    ],
    ids=["value-nbsp-and-double-space", "value-zwsp-text-newline", "text-zwsp"],
)
def test_titles_match_regardless_of_invisible_characters_and_spacing(value: str, text: str) -> None:
    kept, _ = searchable([PrivateValue(OTHER_TITLE, value)])

    hits = find_hits([("docs/a.md", text)], kept)

    assert sum(hit.count for hit in hits) == 1


def test_db_values_take_accounts_my_titles_and_the_posts_i_commented_on(tmp_path: Path) -> None:
    db_file = tmp_path / "blog.db"
    connection = connect(db_file)
    connection.executescript(
        "INSERT INTO runs (ID, RUN_KEY, COMMAND, TRIGGER_TYPE, STARTED_AT) VALUES (1, 'k', 'post', 'MANUAL', 't');"
        "INSERT INTO keywords (ID, KEYWORD, TOPIC, FIRST_SEEN_AT, UPDATED_AT) VALUES (1, '키워드', 'policy', 't', 't');"
        "INSERT INTO posts (RUN_ID, KEYWORD_ID, FORMAT, SEARCH_INTENT, STATUS, POST_DIR, CREATED_AT, TITLE)"
        " VALUES (1, 1, 'policy', 'i', 'SAVED', 'd', 't', '내 글 제목 하나입니다');"
        "INSERT INTO saves (RUN_ID, POST_DIR, TITLE, STARTED_AT) VALUES (1, 'd', '임시저장만 한 제목입니다', 't');"
        "INSERT INTO comments (RUN_ID, TARGET_LINE, BLOG_ID, STARTED_AT, LOG_NO, TITLE, COMMENT)"
        " VALUES (1, 'l', 'someone_blog', 't', '100000000001', '남의 글 제목입니다', '내가 단 댓글입니다');"
        "INSERT INTO buddy_requests (RUN_ID, COMMENT_ID, BLOG_ID, MESSAGE, STARTED_AT)"
        " VALUES (1, 1, 'someone_blog', '내가 보낸 서로이웃 메시지', 't');"
        "INSERT INTO agent_calls (RUN_ID, STEP, SESSION_ID, CREATED_AT, ACCOUNT)"
        " VALUES (1, 'WRITE', 's', 't', 'acct-a');"
    )
    connection.close()

    values = {(value.kind, value.value) for value in db_values(db_file)}

    assert values == {
        (ACCOUNT, "acct-a"),
        (MY_TITLE, "내 글 제목 하나입니다"),
        (MY_TITLE, "임시저장만 한 제목입니다"),
        (OTHER_BLOG, "someone_blog"),
        (OTHER_LOG_NO, "100000000001"),
        (OTHER_TITLE, "남의 글 제목입니다"),
        (MY_COMMENT, "내가 단 댓글입니다"),
        (MY_COMMENT, "내가 보낸 서로이웃 메시지"),
    }


def test_db_values_take_the_cloudflare_accounts_that_made_photos(tmp_path: Path) -> None:
    db_file = tmp_path / "blog.db"
    connection = connect(db_file)
    connection.execute(
        "INSERT INTO photo_calls (ACCOUNT, MODEL, RESULT, USAGE_DAY, CREATED_AT)"
        " VALUES ('cf-user@example.com', 'm', 'OK', '2026-12-03', 't')"
    )
    connection.commit()
    connection.close()

    values = {(value.kind, value.value) for value in db_values(db_file)}

    assert values == {(CLOUDFLARE_EMAIL, "cf-user@example.com")}


def test_db_values_of_a_db_from_before_the_request_table_are_still_read(tmp_path: Path) -> None:
    db_file = tmp_path / "blog.db"
    connection = connect(db_file)
    connection.executescript(
        "INSERT INTO runs (ID, RUN_KEY, COMMAND, TRIGGER_TYPE, STARTED_AT) VALUES (1, 'k', 'post', 'MANUAL', 't');"
        "INSERT INTO comments (RUN_ID, TARGET_LINE, BLOG_ID, STARTED_AT) VALUES (1, 'l', 'someone_blog', 't');"
        "DROP TABLE buddy_requests;"
    )
    connection.close()

    values = {(value.kind, value.value) for value in db_values(db_file)}

    assert values == {(OTHER_BLOG, "someone_blog")}


def test_settings_values_include_accounts_saved_only_in_the_key_folder(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    accounts = tmp_path / "keys" / "claude"
    accounts.mkdir(parents=True)
    (accounts / "resting-acct").write_text("token", encoding="utf-8")
    config_file = write_config(
        {
            TEST_TOKEN_LINE: f'token_file = "{accounts.parent}/claude-oauth-token"',
            'blog_id = ""': 'blog_id = "my_blog"',
            'name = "시험 블로그"': 'name = "내 블로그명"',
            "accounts = []": 'accounts = ["main"]',
        }
    )

    values = {(value.kind, value.value) for value in settings_values(load_settings(config_file, tmp_path / ".env"))}

    assert values == {
        (MY_BLOG, "my_blog"),
        (MY_BLOG_NAME, "내 블로그명"),
        (ACCOUNT, "main"),
        (ACCOUNT, "resting-acct"),
    }


def _cloudflare_key(keys: Path, name: str, account_id: str, mode: int = 0o600) -> None:
    path = keys / "cloudflare" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"CF_ACCOUNT_ID={account_id}\nCF_API_TOKEN={'t' * 40}\n", encoding="utf-8")
    path.chmod(mode)


def test_settings_values_include_the_email_and_account_id_of_every_saved_cloudflare_key(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    keys = tmp_path / "keys"
    _cloudflare_key(keys, "cf-user@example.com", "a" * 32)
    _cloudflare_key(keys, "Saved-By-Hand@Example.com", "b" * 32)
    config_file = write_config({TEST_TOKEN_LINE: f'token_file = "{keys}/claude-oauth-token"'})

    values = settings_values(load_settings(config_file, tmp_path / ".env"))

    assert {
        PrivateValue(CLOUDFLARE_EMAIL, "cf-user@example.com"),
        PrivateValue(CLOUDFLARE_ACCOUNT_ID, "a" * 32),
        PrivateValue(CLOUDFLARE_EMAIL, "Saved-By-Hand@Example.com"),
        PrivateValue(CLOUDFLARE_ACCOUNT_ID, "b" * 32),
    } <= set(values)


def test_an_unreadable_cloudflare_key_stops_the_check_instead_of_being_skipped(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    keys = tmp_path / "keys"
    _cloudflare_key(keys, "cf-user@example.com", "a" * 32, mode=0o644)
    config_file = write_config({TEST_TOKEN_LINE: f'token_file = "{keys}/claude-oauth-token"'})
    settings = load_settings(config_file, tmp_path / ".env")

    with pytest.raises(CloudflareKeyError, match="cf-user@example.com"):
        settings_values(settings)


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("키 파일 keys/cloudflare/a.b+cf@example.com.", 1),
        ("A.B+CF@EXAMPLE.COM", 1),
        ("xa.b+cf@example.com · a.b+cf@example.com-old", 0),
        ("aXb+cf@example.com", 0),
    ],
)
def test_an_email_matches_ignoring_case_with_its_dots_taken_literally(text: str, count: int) -> None:
    hits = find_hits([("docs/a.md", text)], [PrivateValue(CLOUDFLARE_EMAIL, "a.b+cf@example.com")])

    assert sum(hit.count for hit in hits) == count


def test_a_staged_version_that_differs_from_the_worktree_is_searched_under_a_marked_path() -> None:
    worktree = {"docs/a.md": b"fixed", "docs/same.md": b"same"}
    staged = [("docs/a.md", b"someone_blog"), ("docs/same.md", b"same"), ("docs/removed.md", b"someone_blog")]

    versions = staged_versions(worktree, staged)

    assert versions == [
        ("docs/a.md (스테이징된 버전)", "someone_blog"),
        ("docs/removed.md (스테이징된 버전)", "someone_blog"),
    ]
    assert sum(hit.count for hit in find_hits(versions, [PrivateValue(OTHER_BLOG, "someone_blog")])) == 2


def test_sources_that_do_not_exist_give_no_values(tmp_path: Path) -> None:
    values = [
        *db_values(tmp_path / "none.db"),
        *sample_values(tmp_path / "style_packs"),
    ]

    assert values == []
