#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

uv lock --check
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
uv run python -m blog_auto.private_values
