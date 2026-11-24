from collections.abc import Callable
from pathlib import Path

import pytest

from blog_auto.config import REPO_ROOT

TEST_CONFIG_FILE = REPO_ROOT / "tests" / "fixtures" / "config.toml"
TEST_PROFILE_LINE = 'profile_dir = "/nonexistent/blog-auto-test/chrome-profile"'

WriteConfig = Callable[[dict[str, str]], Path]


def _replace_once(text: str, old: str, new: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"테스트 설정에 정확히 한 번 있어야 합니다: {old!r} ({count}회)")
    return text.replace(old, new)


@pytest.fixture
def write_config(tmp_path: Path) -> WriteConfig:
    def write(replacements: dict[str, str]) -> Path:
        text = _replace_once(
            TEST_CONFIG_FILE.read_text(encoding="utf-8"),
            TEST_PROFILE_LINE,
            f'profile_dir = "{tmp_path / "chrome-profile"}"',
        )
        for old, new in replacements.items():
            text = _replace_once(text, old, new)
        path = tmp_path / "config.toml"
        path.write_text(text, encoding="utf-8")
        return path

    return write
