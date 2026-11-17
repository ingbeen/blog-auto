"""공용 픽스처 — 예시 설정을 tmp_path 에 복사해 고쳐 쓴다."""

from collections.abc import Callable
from pathlib import Path

import pytest

from blog_auto.config import REPO_ROOT

EXAMPLE_CONFIG_FILE = REPO_ROOT / "config" / "config.example.toml"

WriteConfig = Callable[[dict[str, str]], Path]


@pytest.fixture
def write_config(tmp_path: Path) -> WriteConfig:
    """예시 설정의 문자열을 바꿔 tmp_path/config.toml 로 쓴다. 바꿀 문자열은 예시에 정확히 한 번 있어야 한다."""

    def write(replacements: dict[str, str]) -> Path:
        text = EXAMPLE_CONFIG_FILE.read_text(encoding="utf-8")
        for old, new in replacements.items():
            count = text.count(old)
            if count != 1:
                raise ValueError(f"예시 설정에 정확히 한 번 있어야 합니다: {old!r} ({count}회)")
            text = text.replace(old, new)
        path = tmp_path / "config.toml"
        path.write_text(text, encoding="utf-8")
        return path

    return write
