# 사람이 준비할 것

각 항목 옆의 「필요 단계」 전까지만 준비하면 된다. 서비스 화면의 메뉴 위치는 버전에 따라 다를 수 있으니, 아래는 «무엇이 필요한지» 위주로 적었다.

| # | 항목 | 필요 단계 | 값을 두는 곳 |
| --- | --- | --- | --- |
| 1 | uv 설치 | 01 | — |
| 2 | 저장소 밖 폴더 | 01 | `~/.blog-auto/` |
| 3 | Claude 장기 토큰 | 02 | `~/.blog-auto/keys/claude-oauth-token` |
| 4 | 비공개 GitHub 저장소 | 01 | — |
| 5 | 블로그 + 전용 크롬 프로필 로그인 | 03 | 블로그 ID → `config.toml` |
| 6 | (선택) ego lite | 04 | — |
| 7 | 네이버 개발자센터 앱 (검색, 데이터랩) | 06 | `.env` |
| 8 | 네이버 검색광고 API 키 | 06 | `.env` |
| 9 | 한국은행 ECOS 인증키 | 06 | `.env` |
| 10 | 텔레그램 봇 토큰, chat id | 10 | `.env` |

## 1. uv

```bash
brew install uv            # 또는 공식 설치 스크립트
uv --version
uv python install 3.12 --no-bin   # 이 저장소가 쓰는 Python (DECISIONS D18)
```

전역에 남는 것은 uv 실행 파일과 uv 가 내려받은 Python(`uv python dir` 로 위치 확인)이다. `--no-bin` 이라 PATH 에는 `python3.12` 를 더하지 않는다 — 다른 프로젝트가 잡는 python 은 그대로다.

## 2. 저장소 밖 폴더

```bash
mkdir -p ~/.blog-auto/claude-home ~/.blog-auto/chrome-profile ~/.blog-auto/keys ~/Library/Logs/blog-auto
chmod 700 ~/.blog-auto/keys ~/.blog-auto/claude-home ~/.blog-auto/chrome-profile
```

키 파일, 파이프라인용 Claude 홈, 크롬 프로필(네이버 로그인 쿠키)은 본인만 열 수 있게 700 으로 둔다.

## 3. Claude 장기 토큰

파이프라인의 `claude -p` 는 전역 로그인 대신 이 토큰으로 구독 인증을 한다.

```bash
claude setup-token                # 브라우저에서 승인하면 토큰이 화면에 출력된다 (저장되지 않음)
scripts/save-claude-token.sh      # 안내가 뜬 «뒤에» 화면의 토큰(sk-ant-oat01-…)을 복사해 붙여 넣고 Enter → Ctrl-D
```

- 명령을 먼저 실행하고 토큰은 그다음에 복사한다 — 토큰을 먼저 복사하면 명령을 복사할 때 클립보드가 덮인다
- 붙여 넣은 값은 화면에 보이지 않는다. 공백 · 줄바꿈을 떼어(줄바꿈으로 끊긴 복사도 이어 붙임) 토큰 형태일 때만 키 파일을 바꾸고 권한을 600 으로 둔다. 형태가 아니면 기존 파일을 그대로 둔다
- 키 파일 위치는 `config.toml` 의 `[agent] token_file` 이라 설정 파일이 먼저 있어야 한다 (아래 「설정 파일 만들기」)

확인:

```bash
# API 키가 «없어야» 한다 — 있으면 구독 대신 API 로 과금된다
[ -n "${ANTHROPIC_API_KEY+x}" ] && echo "[위험] ANTHROPIC_API_KEY 가 설정돼 있음" || echo "정상"

# 격리된 설정 폴더 + 토큰으로 인증되는지
CLAUDE_CONFIG_DIR="$HOME/.blog-auto/claude-home" \
CLAUDE_CODE_OAUTH_TOKEN="$(cat ~/.blog-auto/keys/claude-oauth-token)" \
claude auth status
# configDirectory 가 ~/.blog-auto/claude-home, authMethod 가 oauth_token 이어야 한다
```

`claude auth status` 는 토큰 변수가 있는지만 보고, 토큰이 맞는지는 검사하지 않는다 — `[실측] 2026-11-17` 토큰이 아닌 값으로도 `loggedIn: true` 가 나왔고, 실제 호출은 `401 Invalid bearer token` 으로 거부됐다. 맞는지는 모델을 한 번 호출해 봐야 안다.

유효기간은 1년이다 (「one-year OAuth token」, code.claude.com/docs/en/authentication). 만료되면 같은 방법으로 다시 발급해 파일만 바꾼다. 토큰을 다른 곳(plist, .env, 셸 프로필, 채팅)에 복사하지 않는다.

## 4. 비공개 GitHub 저장소

`~/Workspace/blog-auto` 를 비공개 저장소로 연결한다. `.gitignore` 가 비밀값·DB·실행 기록·추출 샘플을 제외하는지 첫 커밋 전에 확인한다.

## 5. 블로그 + 전용 크롬 프로필

1. 쓸 블로그의 ID 를 `config/config.toml` 의 `[blog] blog_id` 에 적는다 (이미 있는 블로그를 개편해 쓴다 — `docs/DECISIONS.md` D07)
2. 전용 프로필로 크롬을 연다 — 사람이 로그인하는 창이라 디버깅 포트를 열지 않는다

   ```bash
   uv run blog chrome login
   ```

3. 이 창에서 네이버에 로그인한다 (로그인 상태 유지 선택). 구글 계정 동기화는 하지 않아도 된다
4. **⌘Q 로 크롬을 종료한다** — macOS 는 창을 닫아도 크롬이 남아 프로필을 잡고 있고(`[실측] 2026-11-17` 마지막 탭을 닫은 뒤에도 프로세스 · 프로필 잠금이 남음), 이 프로필의 크롬이 떠 있으면 임시저장 · PoC 가 크롬을 띄우지 않는다
5. 같은 명령으로 다시 열어 로그인이 유지되는지 확인하고 다시 ⌘Q

> 이 프로필에는 네이버 로그인 쿠키가 들어 있다. 저장소 안으로 옮기거나 다른 사람과 공유하지 않는다.
> 다른 PC 로 옮길 때는 복사하지 말고 새 PC 에서 다시 로그인한다.

## 6. (선택) ego lite

04 단계(비교 PoC)를 할 때만 필요하다. 공식 배포처에서 설치한다. 첫 실행 때 크롬 데이터 가져오기를 묻는데, 비교를 위해 네이버 로그인만 있으면 된다.

## 7~9. 네이버·ECOS API

| 서비스 | 필요한 값 | `.env` 키 |
| --- | --- | --- |
| 네이버 개발자센터 애플리케이션 (사용 API: 검색, 데이터랩 검색어트렌드) | Client ID, Client Secret | `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` |
| 네이버 검색광고 API | 고객 ID, 액세스 라이선스, 비밀키 | `NAVER_AD_CUSTOMER_ID`, `NAVER_AD_API_KEY`, `NAVER_AD_SECRET_KEY` |
| 한국은행 경제통계(ECOS) Open API | 인증키 | `ECOS_API_KEY` |

각 API 의 일일 호출 한도는 발급 화면이나 공식 문서에서 확인해 `config.toml` 의 `[collector.limits]` 에 적는다.

## 10. 텔레그램

1. BotFather 로 봇을 만들고 토큰을 받는다 → `TELEGRAM_BOT_TOKEN`
2. 그 봇에게 아무 메시지나 보낸 뒤 chat id 를 확인한다 → `TELEGRAM_CHAT_ID`

   ```bash
   curl -s "https://api.telegram.org/bot<토큰>/getUpdates"    # 응답의 message.chat.id
   ```

3. 10 단계 이후 `uv run blog notify test` 로 확인한다

## 설정 파일 만들기

```bash
cp config/config.example.toml config/config.toml
cp .env.example .env
chmod 600 .env
```
