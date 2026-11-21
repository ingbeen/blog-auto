"""공용 픽스처 — 테스트 설정을 tmp_path 에 복사해 고쳐 쓴다."""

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
    """테스트 설정의 문자열을 바꿔 tmp_path/config.toml 로 쓴다. 바꿀 문자열은 테스트 설정에 정확히 한 번 있어야 한다.
    크롬 프로필은 늘 tmp_path/chrome-profile — 실제 전용 프로필의 크롬을 테스트가 끄거나 잠그지 않게."""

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
