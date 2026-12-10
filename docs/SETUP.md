# 새 PC · 계정 추가 · 키 만료 때 할 것

처음 준비는 끝났다. 아래 표의 «다시 여는 때»가 오거나 오류 문구가 이 문서의 절을 가리킬 때 연다. 서비스 화면의 메뉴 위치는 버전에 따라 다를 수 있으니, 아래는 «무엇이 필요한지» 위주로 적었다.

| # | 항목 | 값을 두는 곳 | 다시 여는 때 |
| --- | --- | --- | --- |
| 1 | uv 설치 | — | 새 PC |
| 2 | 저장소 밖 폴더 | `~/.blog-auto/` | 새 PC |
| 3 | Claude 장기 토큰 | `~/.blog-auto/keys/claude-oauth-token` | 계정 추가 · 토큰 만료(1년) · 「토큰이 거부됐습니다」 오류 |
| 4 | GitHub 저장소 (공개) | — | 새 PC |
| 5 | 블로그 + 전용 크롬 프로필 로그인 | 블로그 ID · 블로그명 · 계정 우선순위 → `config/local.toml` | 새 PC · 블로그를 바꿀 때 — 로그인만 풀렸으면 `docs/COMMANDS.md` 「사람이 하는 것」 |
| 6 | 설정 파일과 .env | `config/config.toml` · `config/local.toml` · `.env` | 새 PC |
| 7 | NAVER API HUB 앱 (검색, 데이터랩) | `.env` | 키 재발급 |
| 8 | 네이버 검색광고 API 키 | `.env` | 키 재발급 |
| 9 | 한국은행 ECOS 인증키 | `.env` | 인증키 만료(발급한 날부터 2년) · 재발급 |
| 10 | 텔레그램 봇 토큰, chat id | `.env` | 봇 교체 |
| 11 | 공공데이터포털 인증키 (특일 정보 · 관광정보 · 정부24 공공서비스) | `.env` | 키 재발급 |
| 12 | Cloudflare Workers AI 계정 ID · 토큰 (생성 사진) | `~/.blog-auto/keys/cloudflare/<가입 이메일>` | 계정 추가 · 토큰을 폐기했을 때 · 「Cloudflare 가 이 키를 받지 않았습니다」 오류 |

## 1. uv

```bash
brew install uv            # 또는 공식 설치 스크립트
uv --version
uv python install 3.12 --no-bin   # 이 저장소가 쓰는 Python
```

전역에 남는 것은 uv 실행 파일과 uv 가 내려받은 Python(`uv python dir` 로 위치 확인)이다. `--no-bin` 이라 PATH 에는 `python3.12` 를 더하지 않는다 — 다른 프로젝트가 잡는 python 은 그대로다.

## 2. 저장소 밖 폴더

```bash
mkdir -p ~/.blog-auto/claude-home ~/.blog-auto/chrome-profile ~/.blog-auto/keys ~/Library/Logs/blog-auto
chmod 700 ~/.blog-auto/keys ~/.blog-auto/claude-home ~/.blog-auto/chrome-profile
```

키 파일, 파이프라인용 Claude 홈, 크롬 프로필(네이버 로그인 쿠키)은 본인만 열 수 있게 700 으로 둔다.

## 3. Claude 장기 토큰 · 계정

파이프라인의 `claude -p` 는 전역 로그인 대신 이 토큰으로 구독 인증을 한다. 계정마다 토큰을 한 번 받아 이름을 붙여 두고, 쓸 계정을 바꿔 쓴다.

**계정 추가 — 계정마다 한 번** (이름은 영문 소문자 · 숫자 · `-`, 예: `sub2`)

1. 브라우저에서 그 계정으로 claude.ai 에 로그인한다 — `claude setup-token` 은 브라우저의 로그인 계정으로 토큰을 만든다
2. 아래 두 줄을 차례로 친다

```bash
claude setup-token                       # 브라우저에서 승인하면 토큰이 화면에 출력된다 (저장되지 않음)
scripts/save-claude-token.sh <계정 이름>  # 안내가 뜬 «뒤에» 화면의 토큰(sk-ant-oat01-…)을 붙여 넣고 Enter 두 번
```

3. 토큰은 `~/.blog-auto/keys/claude/<계정 이름>`(권한 600)에 저장된다. 그 계정으로 바꾸는 것은 `uv run blog account use <계정 이름>`(`docs/COMMANDS.md`) — 키 파일 `~/.blog-auto/keys/claude-oauth-token` 이 그 토큰을 가리키는 링크로 바뀌고 바로 그 계정의 사용률을 잰다. 설정은 바뀌지 않는다
4. 수집 · 작성이 이 계정을 쓰게 하려면 `config/local.toml`(「블로그 + 전용 크롬 프로필」)의 `[agent] accounts` 에 우선순위 자리를 정해 넣는다 — 실행은 그 순서대로 여유 기준 안의 계정을 고른다. 목록의 토큰이 하나라도 없거나 권한이 600 이 아니면 `blog run` · `post` 가 시작을 거부한다

- 명령을 먼저 실행하고 토큰은 그다음에 복사한다 — 토큰을 먼저 복사하면 명령을 복사할 때 클립보드가 덮인다
- 붙여 넣은 값은 화면에 보이지 않는다. 빈 줄(Enter 두 번째)이나 Ctrl-D 에서 입력이 끝난다 — 한 번의 Enter 로 끝내지 않는 것은 줄바꿈으로 끊긴 복사를 이어 붙이기 위해서다(첫 Enter 에서 끝나면 잘린 토큰이 저장되고 남은 조각이 셸 기록에 남는다). 공백 · 줄바꿈을 떼어 토큰 형태일 때만 저장하고 권한을 600 으로 둔다. 형태가 아니면 기존 파일을 그대로 둔다
- 계정 이름 없이 `scripts/save-claude-token.sh` 만 치면 지금 계정의 토큰을 바꾼다 (만료 뒤 다시 받을 때)
- 키 파일 위치는 `config/config.toml` 의 `[agent] token_file` 이다 (아래 「설정 파일과 .env」)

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

유효기간은 1년이다 (「one-year OAuth token」, code.claude.com/docs/en/authentication). 만료되면 같은 방법으로 다시 발급해 그 계정 이름으로 다시 저장한다. 토큰을 다른 곳(plist, .env, 셸 프로필, 채팅)에 복사하지 않는다.

## 4. GitHub 저장소

공개 저장소다 — 새 PC 에서는 내려받은 뒤 「블로그 + 전용 크롬 프로필」 · 「설정 파일과 .env」의 git 제외 파일(`config/local.toml` · `.env`)을 만든다. 커밋 작성자 메일은 GitHub 의 noreply 주소로 둔다(`git config user.email`). 커밋 전에 `scripts/check.sh` 가 통과하는지 본다 — 마지막 단계가 개인 값이 git 에 올라갈 파일에 없는지 본다(`.claude/rules/private-values.md` 「안전 · 보안」).

## 5. 블로그 + 전용 크롬 프로필

1. `config/local.toml`(git 제외)을 만들어 쓸 블로그의 ID · 블로그명과 계정 우선순위를 적는다 (이미 있는 블로그를 개편해 쓴다). 이 파일에는 아래 키만 둔다 — 다른 키나 `config.toml` 에도 있는 키는 시작을 거부한다

   ```toml
   [blog]
   blog_id = "<블로그 ID>"
   name = "<블로그명>"            # 대표 이미지 아래 띠에 들어간다 — 블로그 정보의 블로그명과 같게

   [agent]
   accounts = []                  # 계정 우선순위 — 「Claude 장기 토큰 · 계정」에서 저장한 계정 이름. 비우면 키 파일 계정 하나
   ```

2. 전용 프로필로 크롬을 연다 — 사람이 로그인하는 창이라 디버깅 포트를 열지 않는다

   ```bash
   uv run blog chrome login
   ```

3. 이 창에서 네이버에 로그인한다 (로그인 상태 유지 선택). 구글 계정 동기화는 하지 않아도 된다
4. **⌘Q 로 크롬을 종료한다** — macOS 는 창을 닫아도 크롬이 남아 프로필을 잡고 있고(`[실측] 2026-11-17` 마지막 탭을 닫은 뒤에도 프로세스 · 프로필 잠금이 남음), 이 프로필의 크롬이 떠 있으면 임시저장이 크롬을 띄우지 않는다
5. 같은 명령으로 다시 열어 로그인이 유지되는지 확인하고 다시 ⌘Q

> 이 프로필에는 네이버 로그인 쿠키가 들어 있다. 저장소 안으로 옮기거나 다른 사람과 공유하지 않는다.
> 다른 PC 로 옮길 때는 복사하지 말고 새 PC 에서 다시 로그인한다.

## 6. 설정 파일과 .env

설정 `config/config.toml` 은 저장소에 들어 있다 — 비밀값과 블로그 · 계정의 값이 아닌 값만 둔다. 블로그 ID · 계정 우선순위는 `config/local.toml`(「블로그 + 전용 크롬 프로필」), 바꾼 곳은 `git diff config/config.toml` 로 본다.

비밀값은 `.env`(git 제외, 권한 600)에 둔다:

```bash
touch .env && chmod 600 .env
```

넣을 키 — 값은 「네이버·ECOS API」 · 「텔레그램」 · 「공공데이터포털 — 특일 정보 · 관광정보」에서 받는다:

```text
NAVER_CLIENT_ID=
NAVER_CLIENT_SECRET=
NAVER_AD_CUSTOMER_ID=
NAVER_AD_API_KEY=
NAVER_AD_SECRET_KEY=
ECOS_API_KEY=
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
DATA_GO_KR_SERVICE_KEY=
```

- Claude 토큰은 `.env` 가 아니라 키 파일(「Claude 장기 토큰 · 계정」)에 둔다
- `ANTHROPIC_API_KEY` 는 넣지 않는다 — 설정이 모르는 키로 거부하고(`.claude/rules/config.md` 「설정 파일과 읽는 법」), 환경에 있으면 시작을 거부한다

## 7~9. 네이버·ECOS API

| 서비스 | 받는 곳 | 필요한 값 | `.env` 키 |
| --- | --- | --- | --- |
| 네이버 검색(블로그 · 뉴스), 데이터랩 검색어트렌드 | NAVER API HUB (네이버 클라우드 플랫폼) | Client ID, Client Secret | `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` |
| 네이버 검색광고 API | 네이버 광고 (searchad.naver.com) | 광고주 ID(CUSTOMER_ID), 액세스라이선스, 비밀키 | `NAVER_AD_CUSTOMER_ID`, `NAVER_AD_API_KEY`, `NAVER_AD_SECRET_KEY` |
| 한국은행 경제통계(ECOS) Open API | ecos.bok.or.kr/api | 인증키 | `ECOS_API_KEY` |

- 값은 사람이 `.env` 에 넣는다. 채워졌는지는 값을 보지 않고 개수로 본다 — `grep -c '^NAVER_CLIENT_ID=.\+' .env`
- 코드가 세는 호출 상한은 `config.toml` 의 `[collector.limits]` 에 있다. 콘솔에 건 한도는 콘솔에서 본다
- 화면 메뉴 이름은 바뀐다. 아래는 `2026-11-18` 에 실제로 발급하며 본 화면 기준이다

### 7. 네이버 검색 · 데이터랩 — NAVER API HUB

개발자센터(developers.naver.com)에서는 2026-07-31 부터 검색 · 검색어 트렌드 API 를 새로 신청할 수 없고, 개발자센터 키는 API HUB 에서 쓰지 못한다 (개발자센터 공지 `https://developers.naver.com/notice/article/32530`).

1. 네이버 클라우드 플랫폼에 가입하고 결제수단을 등록한다 (개인 고객은 신용카드 자동납부만 된다)
2. 알림 받을 사람을 등록한다: Menu → All Services → Management & Governance → Notification Recipient → 「대상자 추가」
3. 이용 신청: Menu → All Services → Application Services → NAVER API HUB → Subscription → 「서비스 이용 신청」 → 약관을 읽고 체크 → 「확인」
4. Application 등록: Application → 「Application 등록」 → API 선택(NAVER 검색의 **블로그 · 뉴스**, Data Lab 의 **검색어트렌드**만) → 이름(영문 · 숫자 · `-`, 20자 이내. 예: `blog-auto`) → 「완료」
5. **키를 쓰기 전에 한도를 건다** — Application 목록의 「한도 및 알림」
   - 단위는 호출 건수다. NAVER 검색은 블로그 · 뉴스 합산으로 월별 · 일별, Data Lab 은 월별만 있다
   - 알림 비율을 체크하고, 「통보대상 설정」 탭에 2번의 대상자를 넣는다
   - 값은 `[collector.limits]` 보다 크게 둔다. 코드가 먼저 멈추고 콘솔 한도는 그 뒤를 막는다 — 콘솔 한도는 「설정이 적용되는 동안 수초 내에 한도를 초과하여 호출할 수 있습니다」라 정확한 상한이 아니다
   - 창을 다시 열어 값이 남았는지, 「한도 변경 이력」에 기록이 생겼는지 본다
6. 「인증 정보」 → Client ID · Client Secret 을 `.env` 에 넣는다

- 요금: 「한시적으로 무료로 제공되며, 유료 전환 시 사전에 별도 공지로 안내될 예정」(NAVER API HUB 개요). 월 한도에 닿으면 호출이 차단된다
- 계정 인증키(Access Key)는 만들지 않는다 — API HUB 는 Application 의 Client ID · Secret 만 쓴다
- 검색 API 약관은 2026-09-07 개정으로 결과 저장 · AI 입력을 금지한다. 이 저장소가 그래도 쓰는 이유는 `.claude/rules/collector.md` 「소스 · 원칙」

### 8. 네이버 검색광고 API

1. searchad.naver.com 에 로그인하고 광고 계정을 만든다 — 사업자 등록이 없으면 「개인 광고주」. 광고 계정 이름은 상호 · 브랜드로 쓰고 개인정보(본명 · 아이디)는 넣지 않는다
2. 광고 시스템 → 「SA API 사용 관리」(공식 가이드의 「도구 > API 사용 관리」) → 「네이버 검색광고 API 서비스 신청」
3. 광고주 ID · 액세스라이선스 · 비밀키를 `.env` 에 넣는다

- 비즈머니를 충전하거나 캠페인을 만들지 않는다. 키워드 도구는 조회만 하고 비즈머니 없이 응답한다 `[실측] 2026-11-18`. 새 계정의 「비즈머니 잔액이 부족하여 광고가 일시 중지되었습니다」 배너는 돌고 있는 광고가 없어 상관없다
- 공개된 일 한도는 없고 속도 제한(429)만 있다 — 키워드 도구는 「다른 오퍼레이션 대비 호출 속도는 1/5~1/6 수준으로 제한」 (검색광고 API 공지 2020-12-18)

### 9. 한국은행 ECOS

1. `https://ecos.bok.or.kr/api/` → 「인증키 신청」 → 이용자 구분 「일반 이용자(만 14세 이상)」 → 본인인증 → 신청
2. 발급된 인증키를 `.env` 에 넣는다

- 가입 때 고르는 계정 유형(영리 · 비영리)은 바꿀 수 없다 (ECOS Q&A 답변 2026-11-09). 약관은 어느 쪽이든 「이용자는 통계정보를 상업적으로 이용할 수 있습니다」(제5조)이고, 쓸 때 ECOS 출처를 밝혀야 한다(제7조②)
- 인증키 이용기간은 「인증키를 발급한 날부터 2년」이고 만료 전에 연장 신청한다
- 공개된 일 한도는 찾지 못했다. 「3분 내 300회 이상 호출 시 호출건수 초과로 사용이 30분간 제한」 (ECOS Q&A 답변 2026-11-16)
- 통계 코드는 ECOS 의 「개발가이드 → 통계코드검색」이나 `StatisticItemList` API 로 찾는다. 쓰는 코드는 `config.toml` 의 `[[collector.ecos_series]]`

## 10. 텔레그램

1. BotFather 로 봇을 만들고 토큰을 받는다 → `TELEGRAM_BOT_TOKEN`
2. 그 봇에게 아무 메시지나 보낸 뒤 chat id 를 확인한다 → `TELEGRAM_CHAT_ID`

   ```bash
   curl -s "https://api.telegram.org/bot<토큰>/getUpdates"    # 응답의 message.chat.id
   ```

3. `uv run blog notify test` 로 확인한다

## 11. 공공데이터포털 — 특일 정보 · 관광정보

시즌 달력이 공휴일 · 기념일 · 절기와 축제 · 행사 일정을 받고, 수집이 정부24 공공서비스 목록을 받는 곳이다.

1. `https://www.data.go.kr` 에 가입하고 로그인한다
2. 검색창에 아래 이름을 그대로 치고, 「오픈 API」 결과를 열어 「활용신청」 → 활용목적(「웹 사이트 개발」 등)과 짧은 설명 → 동의 → 신청. 둘 다 자동승인이다 `[실측] 2026-11-30`
   - 「한국천문연구원_특일 정보」 — 국경일 · 공휴일 · 기념일 · 24절기 · 잡절. 기능마다 하루 10,000회
   - 「한국관광공사_국문 관광정보 서비스_GW」 — 영문 · 다른 언어판이 아니라 「국문」, 이름 끝이 「_GW」인 것. 행사정보조회(`searchFestival2`) 등, 기능마다 하루 1,000회
   - 「행정안전부_대한민국 공공서비스(혜택) 정보」 — 정부24 공공서비스 목록(`serviceList`). 신청 당일 승인됐다(개발계정) `[실측] 2026-12-06`. 수집이 쓰는 것은 설정 `[collector] gov24` 를 켰을 때뿐이다
3. 마이페이지의 일반 인증키를 `.env` 의 `DATA_GO_KR_SERVICE_KEY` 에 넣는다 — Encoding · Decoding 두 꼴이 보이면 Decoding(요청할 때 코드가 인코딩한다). 세 API 가 같은 키를 쓴다 `[실측] 2026-11-30 · 12-10`

- 특일 정보 · 관광정보의 동작 사실(대체공휴일이 나오는 때 · 사진의 공공누리 유형 · 키를 가리는 것)은 `.claude/rules/season.md` 「출처 사실과 다시 검사」, 정부24 는 `.claude/rules/gov24.md` 「응답 사실」

## 12. Cloudflare Workers AI — 생성 사진

생성 사진(`.claude/rules/photo.md` 「생성 사진」)을 만드는 곳이다. 무료 계정마다 키를 한 번 저장한다 — 계정 이름은 그 계정에 가입한 이메일(영문 소문자). 실행은 저장된 계정을 이름순으로, 계정마다 하루 무료 한도 안에서만 쓴다.

1. Cloudflare 에 가입한다. Workers 플랜은 Free 로 둔다 — Workers Paid 로 올리면 하루 무료 한도(10,000 뉴런)를 넘은 만큼 과금된다. Free 는 넘어도 요청을 거부하지 않아(`.claude/rules/photo.md` 「Cloudflare 계정 고르기」) 프로그램이 계정마다 쓴 양을 세어 한도 안에서만 쓴다 (Workers AI 가격 문서 `https://developers.cloudflare.com/workers-ai/platform/pricing/`)
2. 대시보드의 Workers AI 화면 → 「Use REST API」 → 「Create a Workers AI API Token」 → 채워진 내용을 보고 「Create API Token」 → 「Copy API Token」. 권한은 Workers AI Read · Edit 뿐이다
3. 아래를 친다 — 안내가 뜬 «뒤에» 같은 화면의 Account ID, 복사한 토큰을 차례로 붙여 넣는다

   ```bash
   scripts/save-cloudflare-key.sh <가입 이메일>
   ```

4. 형식(`src/blog_auto/images/cloudflare_keys.py`)을 보고, Cloudflare 에 한 번 물어(그 계정의 Workers AI 모델 목록 조회 — 그림은 만들지 않고, 읽기 권한까지만 본다) 받아들일 때만 `~/.blog-auto/keys/cloudflare/<가입 이메일>`(권한 600)에 저장한다. 아니면 기존 파일을 그대로 둔다

- 입력은 화면에 보이지 않고, 빈 줄은 건너뛴다. 토큰을 다른 곳(.env, 셸 프로필, 채팅)에 복사하지 않는다
- 같은 이메일로 다시 저장하면 그 계정의 키를 바꾼다
- 이메일과 계정 ID 는 개인 값이다 — 저장소에 적지 않는다. 전체 검사가 키 폴더의 파일마다 이름(이메일)과 계정 ID 를 git 에 올라갈 파일에서 찾고, 읽지 못하는 키 파일이 있으면 검사를 멈춘다(`.claude/rules/private-values.md` 「안전 · 보안」)
- 계정을 그만 쓰면 그 키 파일을 지우고(`docs/COMMANDS.md` 「계정 지우기」), Cloudflare 대시보드에서 그 토큰을 폐기한다
