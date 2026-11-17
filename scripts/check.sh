#!/usr/bin/env bash
# 전체 검사 — 단계를 마치기 전에 통과해야 한다 (CLAUDE.md 「명령어」)
set -euo pipefail
cd "$(dirname "$0")/.."

uv lock --check
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
