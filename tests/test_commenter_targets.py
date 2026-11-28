from pathlib import Path

import pytest

from blog_auto.commenter.targets import Target, drop_blog, drop_line, parse_target, read_targets

HEADER = "# 댓글 대상 목록\n"


@pytest.mark.parametrize(
    ("line", "blog_id", "log_no"),
    [
        ("https://m.blog.naver.com/mobile_blog/100000000009", "mobile_blog", "100000000009"),
        ("https://blog.naver.com/blog1234/100000000006", "blog1234", "100000000006"),
        ("https://m.blog.naver.com/blog5678/100000000005 ", "blog5678", "100000000005"),
        ("https://blog.naver.com/PostView.naver?blogId=dash-&logNo=100000000008", "dash-", "100000000008"),
        ("https://blog.naver.com/rss_blog/100000000010?fromRss=true&trackingCode=rss", "rss_blog", "100000000010"),
        ("https://blog.naver.com/dash-", "dash-", None),
        ("https://blog.naver.com/dash-?Redirect=Log&logNo=100000000008", "dash-", "100000000008"),
        ("https://m.blog.naver.com/1st_blog/", "1st_blog", None),
    ],
)
def test_post_and_blog_addresses_are_read_with_the_line_kept_as_written(
    line: str, blog_id: str, log_no: str | None
) -> None:
    assert parse_target(line) == Target(line=line, blog_id=blog_id, log_no=log_no)


@pytest.mark.parametrize(
    "line",
    [
        "https://www.google.com/search?q=blog",
        "https://blog.naver.com/a/b/c",
        "https://blog.naver.com/",
        "https://blog.naver.com/dash-?logNo=abc",
        "그냥 글자",
    ],
)
def test_lines_that_are_not_a_post_or_blog_address_are_rejected(line: str) -> None:
    with pytest.raises(ValueError, match="댓글 대상"):
        parse_target(line)


def test_reading_skips_comment_and_blank_lines_and_sets_aside_wrong_lines(tmp_path: Path) -> None:
    path = tmp_path / "targets.txt"
    path.write_text(
        HEADER + "https://blog.naver.com/a_blog/1\n\n잘못된 줄\nhttps://m.blog.naver.com/b_blog\n", encoding="utf-8"
    )

    listed = read_targets(path)

    assert [target.blog_id for target in listed.targets] == ["a_blog", "b_blog"]
    assert [line for line, _ in listed.invalid] == ["잘못된 줄"]
    assert listed.exists


def test_missing_list_file_reads_as_empty(tmp_path: Path) -> None:
    listed = read_targets(tmp_path / "none.txt")

    assert (listed.exists, listed.targets, listed.invalid) == (False, [], [])


def test_dropping_a_line_keeps_the_header_other_lines_and_the_final_newline(tmp_path: Path) -> None:
    path = tmp_path / "targets.txt"
    path.write_text(HEADER + "https://blog.naver.com/a_blog/1\nhttps://blog.naver.com/b_blog/2\n", encoding="utf-8")

    dropped = drop_line(path, "https://blog.naver.com/a_blog/1")

    assert dropped == ["https://blog.naver.com/a_blog/1"]
    assert path.read_text(encoding="utf-8") == HEADER + "https://blog.naver.com/b_blog/2\n"


def test_dropping_rereads_the_file_so_a_line_added_meanwhile_survives(tmp_path: Path) -> None:
    path = tmp_path / "targets.txt"
    path.write_text("https://blog.naver.com/a_blog/1\n", encoding="utf-8")
    target = read_targets(path).targets[0]
    with path.open("a", encoding="utf-8") as handle:
        handle.write("https://blog.naver.com/added/9\n")

    drop_line(path, target.line)

    assert path.read_text(encoding="utf-8") == "https://blog.naver.com/added/9\n"


def test_dropping_a_line_no_longer_in_the_file_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "targets.txt"
    original = HEADER + "https://blog.naver.com/b_blog/2"
    path.write_text(original, encoding="utf-8")

    assert drop_line(path, "https://blog.naver.com/a_blog/1") == []
    assert path.read_text(encoding="utf-8") == original


def test_dropping_a_blog_removes_every_line_of_that_blog_only(tmp_path: Path) -> None:
    path = tmp_path / "targets.txt"
    path.write_text(
        HEADER
        + "https://m.blog.naver.com/1st_blog/100000000004\n"
        + "https://blog.naver.com/other/1\n"
        + "잘못된 줄\n"
        + "https://blog.naver.com/1st_blog\n",
        encoding="utf-8",
    )

    dropped = drop_blog(path, "1st_blog")

    assert dropped == ["https://m.blog.naver.com/1st_blog/100000000004", "https://blog.naver.com/1st_blog"]
    assert path.read_text(encoding="utf-8") == HEADER + "https://blog.naver.com/other/1\n잘못된 줄\n"


def test_list_file_that_is_not_utf8_is_reported_as_unreadable(tmp_path: Path) -> None:
    path = tmp_path / "targets.txt"
    path.write_bytes(b"https://blog.naver.com/a_blog/1\n\xff\xfe\n")

    with pytest.raises(ValueError, match="읽지 못했습니다"):
        read_targets(path)


def test_dropping_from_a_list_that_is_not_utf8_is_reported_as_unreadable(tmp_path: Path) -> None:
    path = tmp_path / "targets.txt"
    path.write_bytes(b"https://blog.naver.com/a_blog/1\n\xff\xfe\n")

    with pytest.raises(ValueError, match="읽지 못했습니다"):
        drop_line(path, "https://blog.naver.com/a_blog/1")
