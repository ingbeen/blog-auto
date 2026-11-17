#!/usr/bin/env bash
# Claude 장기 토큰을 키 파일에 저장 — 붙여 넣은 값이 토큰 형태일 때만 바꾼다 (docs/SETUP.md §3)
# 사용: scripts/save-claude-token.sh [키 파일]   키 파일을 빼면 config.toml 의 [agent] token_file
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ $# -ge 1 ]]; then
  key="$1"
else
  key="$(uv run --quiet python - <<'PY'
import sys

from blog_auto.config import ConfigError, load_settings

try:
    print(load_settings().agent.token_file)
except ConfigError as exc:
    sys.exit(str(exc))
PY
)"
fi

key_dir="$(dirname "$key")"
if [[ ! -d "$key_dir" ]]; then
  echo "키 폴더가 없습니다: $key_dir → docs/SETUP.md §2 대로 만드세요" >&2
  exit 1
fi

tmp="$(mktemp "$key.XXXXXX")"
# 끊기거나 실패해도 입력 표시를 되살리고 임시 파일을 지움
trap 'stty echo 2>/dev/null || true; rm -f "$tmp"' EXIT
trap 'exit 130' INT TERM

echo "토큰을 붙여 넣고 Enter 를 친 뒤 Ctrl-D 를 누르세요 (입력은 화면에 보이지 않습니다)"
stty -echo 2>/dev/null || true
# 공백 · 줄바꿈을 모두 뗌 — 터미널 줄바꿈으로 끊긴 복사도 이어 붙임
tr -d '[:space:]' > "$tmp"
stty echo 2>/dev/null || true
echo

if ! grep -q '^sk-ant-oat01-[A-Za-z0-9_-]*$' "$tmp"; then
  echo "토큰 형태가 아니라 저장하지 않았습니다 (sk-ant-oat01- 로 시작해야 합니다). 기존 파일은 그대로입니다" >&2
  exit 1
fi
mv "$tmp" "$key"
chmod 600 "$key"
echo "저장했습니다: $key"
