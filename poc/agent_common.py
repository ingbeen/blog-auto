"""PoC 공용 (02 단계 P1 ~ P4) — 설정 · 토큰 · 화이트리스트 환경 · 마스킹 저장. 운영 코드가 아니다."""

import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from blog_auto.agent.billing_guard import ensure_no_api_key
from blog_auto.agent.invoke import build_env
from blog_auto.config import REPO_ROOT, Settings, load_settings
from blog_auto.masking import mask_secrets

OUT_DIR = REPO_ROOT / "poc" / "out"


@dataclass(frozen=True)
class PocContext:
    settings: Settings
    claude_path: Path
    env: dict[str, str]
    secrets: tuple[str, ...]

    def mask(self, text: str) -> str:
        return mask_secrets(text, self.secrets)

    def save_text(self, name: str, text: str) -> Path:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUT_DIR / name
        path.write_text(self.mask(text), encoding="utf-8")
        return path

    def save_json(self, name: str, value: Any) -> Path:
        return self.save_text(name, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def prepare() -> PocContext:
    ensure_no_api_key(os.environ)
    settings = load_settings()
    found = shutil.which(Path(settings.agent.claude_bin).expanduser(), path=os.environ.get("PATH", ""))
    if found is None:
        sys.exit(f"'{settings.agent.claude_bin}' 를 PATH 에서 찾지 못했습니다")
    token = settings.agent.token_file.read_text(encoding="utf-8").strip()
    if not token:
        sys.exit(f"키 파일이 비어 있습니다: {settings.agent.token_file} → docs/SETUP.md §3")
    claude_path = Path(found)
    env = build_env(claude_path=claude_path, home=Path.home(), config_dir=settings.agent.config_dir, token=token)
    return PocContext(settings=settings, claude_path=claude_path, env=env, secrets=(token, *settings.secret_values()))


def parse_json_lines(text: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            messages.append(value)
    return messages
