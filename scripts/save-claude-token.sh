#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

name="${1:-}"
if [[ -n "$name" && ! "$name" =~ ^[a-z0-9][a-z0-9-]{0,31}$ ]]; then
  echo "계정 이름은 영문 소문자 · 숫자 · - 로 32자까지입니다 (받은 값: $name)" >&2
  exit 1
fi

key="$(BLOG_ACCOUNT="$name" uv run --quiet python - <<'PY'
import os
import sys

from blog_auto.agent.accounts import accounts_dir
from blog_auto.config import ConfigError, load_settings

try:
    token_file = load_settings().agent.token_file
except ConfigError as exc:
    sys.exit(str(exc))
name = os.environ["BLOG_ACCOUNT"]
print(accounts_dir(token_file) / name if name else token_file.resolve())
PY
)"

key_dir="$(dirname "$key")"
if [[ -n "$name" && ! -d "$key_dir" ]]; then
  mkdir -m 700 "$key_dir"
fi
if [[ ! -d "$key_dir" ]]; then
  echo "키 폴더가 없습니다: $key_dir → docs/SETUP.md §2 대로 만드세요" >&2
  exit 1
fi

tmp="$(mktemp "$key.XXXXXX")"
trap 'stty echo 2>/dev/null || true; rm -f "$tmp"' EXIT
trap 'exit 130' INT TERM

echo "Claude 장기 토큰을 저장합니다 — 대상: ${name:-지금 계정(키 파일)}"
echo "  1. claude setup-token 이 화면에 낸 토큰(sk-ant-oat01-…)을 복사해 여기에 붙여 넣으세요"
echo "  2. Enter 를 두 번 치면 끝납니다 (빈 줄에서 입력이 끝남 · Ctrl-D 로 끝내도 됨)"
echo "  입력은 화면에 보이지 않습니다. 줄이 끊겨 붙여져도 이어 붙입니다"
stty -echo 2>/dev/null || true
token=""
while IFS= read -r line || [[ -n "$line" ]]; do
  line="${line//[[:space:]]/}"
  if [[ -n "$line" ]]; then
    token+="$line"
  elif [[ -n "$token" ]]; then
    break
  fi
done
stty echo 2>/dev/null || true
echo
printf '%s' "$token" > "$tmp"

if ! grep -q '^sk-ant-oat01-[A-Za-z0-9_-]*$' "$tmp"; then
  echo "토큰 형태가 아니라 저장하지 않았습니다 (sk-ant-oat01- 로 시작해야 합니다). 기존 파일은 그대로입니다" >&2
  exit 1
fi
mv "$tmp" "$key"
chmod 600 "$key"
echo "저장했습니다: $key"
if [[ -n "$name" ]]; then
  echo "실행에 쓰려면 config/config.toml 의 [agent] accounts 에 넣으세요 — 목록 순서가 우선순위입니다"
  echo "doctor · usage 의 지금 계정으로 바꾸려면: uv run blog account use $name"
fi
