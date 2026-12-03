#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

name="${1:-}"
if [[ -z "$name" ]]; then
  echo "계정 이름(그 Cloudflare 계정에 가입한 이메일)을 주세요: scripts/save-cloudflare-key.sh <가입 이메일>" >&2
  exit 1
fi

key="$(BLOG_ACCOUNT="$name" uv run --quiet python - <<'PY'
import os
import sys

from blog_auto.config import ConfigError, load_settings
from blog_auto.images.cloudflare_keys import CloudflareKeyError, key_path

try:
    print(key_path(load_settings().agent.token_file, os.environ["BLOG_ACCOUNT"]))
except (ConfigError, CloudflareKeyError) as exc:
    sys.exit(str(exc))
PY
)"

key_dir="$(dirname "$key")"
if [[ ! -d "$(dirname "$key_dir")" ]]; then
  echo "키 폴더가 없습니다: $(dirname "$key_dir") → docs/SETUP.md §2 대로 만드세요" >&2
  exit 1
fi
if [[ ! -d "$key_dir" ]]; then
  mkdir -m 700 "$key_dir"
fi

read_value() {
  local line=""
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line//[[:space:]]/}"
    if [[ -n "$line" ]]; then
      printf '%s' "$line"
      return 0
    fi
  done
}

tmp="$(mktemp "$key_dir/.$name.XXXXXX")"
trap 'stty echo 2>/dev/null || true; rm -f "$tmp"' EXIT
trap 'exit 130' INT TERM

echo "Cloudflare Workers AI 키를 저장합니다 — 계정: $name"
echo "  대시보드 Workers AI → 「Use REST API」 화면의 Account ID 와, 거기서 만든 API 토큰을 차례로 붙여 넣으세요"
echo "  입력은 화면에 보이지 않습니다. 빈 줄은 건너뜁니다 (docs/SETUP.md §12)"
stty -echo 2>/dev/null || true
printf '계정 ID: '
account_id="$(read_value)"
echo
printf 'API 토큰: '
api_token="$(read_value)"
echo
stty echo 2>/dev/null || true
printf 'CF_ACCOUNT_ID=%s\nCF_API_TOKEN=%s\n' "$account_id" "$api_token" > "$tmp"

if ! KEY_FILE="$tmp" uv run --quiet python - <<'PY'
import os
import sys
from pathlib import Path

from blog_auto.images.cloudflare_keys import CloudflareKeyError, read_key, verify_key

try:
    key = read_key(Path(os.environ["KEY_FILE"]))
except CloudflareKeyError as exc:
    sys.exit(str(exc))
problem = verify_key(key)
if problem is not None:
    sys.exit(problem)
PY
then
  echo "저장하지 않았습니다. 기존 파일은 그대로입니다" >&2
  exit 1
fi
mv "$tmp" "$key"
chmod 600 "$key"
echo "저장했습니다: $key"
