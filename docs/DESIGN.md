# 설계

> 결정의 이유는 `DECISIONS.md` 에 있다. 이 문서는 «어떻게»만 다룬다.
> `(PoC)` 표시는 PoC 결과로 확정할 자리다. 확정되면 표시를 지우고 내용을 고친다.

## 1. 개요

| 하는 일 | 하지 않는 일 |
| --- | --- |
| 트렌드 수집·점수화·저장 | 발행·공개 |
| 주제 선정, 리서치, 글 작성 (`claude -p`) | 네이버 로그인, 캡차·보안 확인 처리 |
| 검사 게이트, 이미지 생성, 글 조립 | 매매일지·퀀트 글 |
| 전용 크롬으로 **임시저장** | 사진형 이미지 생성 |
| 텔레그램 알림, 노출 모니터링, 편수 자동 감속 | 텔레그램으로 조종 |

## 2. 전체 흐름

```
launchd 00:30 ─┐
blog run ──────┴─▶ [사전 점검] ─▶ [모니터링] ─▶ [트렌드 수집] ─▶ [주제 선정]
                                     │ 편수 감속          │            │ claude -p 1회
                                     ▼                    ▼            ▼
                                  (SQLite) ◀──────────────┘     글마다 반복:
                                                                [리서치] claude -p
                                                                [작성]   claude -p (+일러스트)
                                                                [검사]   → 실패 시 1회 재작성
                                                                [이미지 렌더] [조립]
                                                                [임시저장] 전용 크롬 + CDP
                                                                      │
                                                         [텔레그램 요약 알림] ─▶ 사람: 검토·발행
```

수동 경로: `blog write --keyword ...` 는 수집을 건너뛰고, 선정 단계를 그 키워드 하나로 돌려 형식 · 검색 의도를 정한 뒤(주제 정책도 이때 본다, D99) 리서치부터 한다. `blog write --pick N` 은 수집된 후보에서 선정 단계가 N편을 고른다. `blog rewrite --post-dir` 는 글 폴더에 남은 선정 · 리서치로 작성부터 다시 한다(§7.9).

## 3. 저장소 구조

```
blog-auto/
├── CLAUDE.md                 개발 세션 규칙
├── pyproject.toml / uv.lock / .python-version
├── config/
│   └── config.toml           설정 — git 으로 추적, 비밀값 없음 (테스트는 tests/fixtures/config.toml)
├── src/blog_auto/
│   ├── cli.py                `blog` 명령 (typer)
│   ├── config.py             설정 로딩·검증 (pydantic)
│   ├── doctor.py             `blog doctor` 점검 (결과만 만들고 표는 cli 가 그린다)
│   ├── masking.py            비밀값 마스킹 (§10)
│   ├── models.py             공용 데이터 모델 (글 패키지 등) — JSON 스키마의 원천
│   ├── db/                   SQLite 연결·스키마·백업·내보내기
│   ├── agent/                `claude -p` 호출, 과금 가드, 실패 분류, 사용량 기록, 격리 점검
│   ├── collector/            네이버 검색광고·데이터랩·검색 API, ECOS, 점수화
│   ├── writer/               선정·리서치·작성·일러스트 단계, 조립
│   ├── gates/                검사 (값을 받아 사유를 돌려준다. 파일을 쓰지 않는다)
│   ├── images/               표·차트·제목 카드·SVG → PNG
│   ├── browser/              전용 크롬 실행·CDP 연결 (publisher·style 이 공유)
│   ├── publisher/            에디터 입력·임시저장·클릭 가드
│   ├── style/                스타일 추출·분석
│   ├── notify/               텔레그램(telegram) · 조용한 시간(quiet) · 알림 문구(message)
│   ├── monitor/              노출 확인, 편수 감속 계산
│   ├── lock.py               동시 실행 잠금 (run · collect · write · save 공유)
│   ├── schedule.py           launchd plist 생성 · 등록 · 상태 · 해제
│   └── run.py                전체 실행 오케스트레이션
├── agent/                    ◀ 파이프라인 `claude -p` 의 작업 폴더 (cwd)
│   ├── .claude/              파이프라인용으로 복사한 스킬·설정만 (인벤토리 결과)
│   ├── prompts/              system / select / research / write / factcheck / illustration
│   └── rules/                금지 표현(toml), 주제 정책(md)
├── style_packs/
│   ├── _template/            새 스타일 팩 만드는 법
│   ├── default/              기본 말투 + 글 구조 (smy375 추출 전에도 동작)
│   └── <name>/               추출·다듬은 팩 (samples/ 는 git 제외)
├── templates/                이미지용 HTML 템플릿 (표, 제목 카드)
├── assets/fonts/             번들 폰트 (OFL)
├── scripts/                  보조 스크립트 (`check.sh` — 전체 검사, `save-claude-token.sh` — 계정마다 토큰 저장)
├── poc/out/                  (git 제외) 끝난 PoC 의 측정 원문 — docs/POC.md 가 가리킨다. 스크립트는 지움 (D123)
├── tests/
├── docs/
├── data/                     (git 제외) blog.db, 백업
└── runs/                     (git 제외) 실행 기록
```

저장소 밖:

```
~/.blog-auto/
├── claude-home/              CLAUDE_CONFIG_DIR — 파이프라인 전용 Claude 홈
├── chrome-profile/           블로그 전용 크롬 프로필 (네이버 로그인)
├── keys/claude/<계정 이름>   계정마다 `claude setup-token` 결과, 권한 600 (D130)
├── keys/claude-oauth-token   키 파일 — 지금 계정의 토큰을 가리키는 링크(`blog account use`)
└── run.lock                  동시 실행 방지 (지우지 않는다)
~/Library/Logs/blog-auto/     launchd 표준출력 · 에러 (run.out.log · run.err.log)
~/Library/LaunchAgents/local.blog-auto.run.plist
```

## 4. 에이전트 실행과 격리

### 4.1 호출

모든 단계가 `agent.invoke()` 하나를 쓴다. 단계 이름을 모르는 계층으로 둔다.

```text
claude -p
  --output-format stream-json --verbose  # 한도 사용률이 stream-json 에만 옴 (§4.2). -p 의 stream-json 은 --verbose 필수
  --json-schema '<pydantic 모델에서 생성한 스키마>'
  --model <설정의 전체 모델 ID>
  --effort <설정값>
  --session-id <미리 만든 UUID>
  --tools "WebSearch,WebFetch"          # 리서치 단계만. 나머지 단계는 "" (도구 없음)
  --allowedTools "WebSearch,WebFetch"   # 리서치 단계만
  --strict-mcp-config
  --setting-sources user,project        # local 제외 — 저장소 루트 .claude/settings.local.json 을 읽지 않게
  --permission-prompts none
  --max-budget-usd <폭주 감지 상한>
  --max-turns <상한>
  --append-system-prompt-file prompts/system.md     # 덧붙임 (D27)
프롬프트: 표준 입력
cwd: <repo>/agent
```

환경변수는 **화이트리스트만** 넘긴다:

| 변수 | 값 |
| --- | --- |
| `PATH` | 최소 경로 (claude 실행 파일 위치 포함) |
| `HOME` | 사용자 홈 |
| `CLAUDE_CONFIG_DIR` | `~/.blog-auto/claude-home` |
| `CLAUDE_CODE_OAUTH_TOKEN` | 키 파일에서 실행 시점에 읽은 값 |
| `DISABLE_AUTOUPDATER` | `1` (실행 중 업데이트 방지) |
| `TZ` | `Asia/Seoul` |
| `LANG` | `ko_KR.UTF-8` |
| `CLAUDE_CODE_DISABLE_CLAUDE_MDS` | `1` — 위쪽 폴더의 `CLAUDE.md`(전역 · 저장소)는 `CLAUDE_CONFIG_DIR` 격리와 무관하게 실린다 |
| `CLAUDE_CODE_DISABLE_AUTO_MEMORY` | `1` |
| `CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS` | `1` — 저장소 git 상태 스냅숏이 실리지 않게 |
| `DISABLE_TELEMETRY` | `1` |

끄는 변수 4개와 `--setting-sources` 는 P1 실측(`docs/POC.md` P1)에서 새는 것을 보고 더했다.

시작 전 검사(`agent.billing_guard`): 현재 프로세스 환경에 `ANTHROPIC_API_KEY` 가 **존재하면**(빈 값이어도) 거부.

### 4.2 응답 처리

- `structured_output` 이 있으면 그것을, 없으면 `result` 에서 바깥 `{...}` 를 잘라 파싱한다 (코드펜스·군말 대비)
- `is_error: true` 이면 종료 코드가 0 이어도 실패로 본다
- 비용(`total_cost_usd`)과 `usage` 성분(`input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`)을 **그대로** 기록한다. 합계만 남기지 않는다
- 모델별 사용량 `modelUsage` 도 그대로 기록한다 — **사용량의 기준은 이것이다.** 최상위 `usage` 는 여러 턴의 합계가 아니고 예산 초과 응답에서는 0 이며, WebFetch 가 내부에서 쓰는 다른 모델의 양도 `modelUsage` 에만 있다 (근거 `docs/POC.md` P2 · P3)
- 실패해도 stdout 에 응답이 있으면 쓴 비용을 기록한다
- 원문은 실행 폴더에 항상 저장한다
- **한도 사용률**(5시간 · 7일)은 `--output-format stream-json` 의 `rate_limit_event` 에만 있다(`json` 출력에는 없음) — 그래서 모든 호출을 stream-json 으로 받고, 마지막 이벤트의 `unifiedWindows.five_hour` · `seven_day` 의 `utilization`(0 ~ 1)을 `agent_calls` 에 남긴다. 읽지 못한 값은 NULL. 값은 호출 도중에 와서 그 호출이 쓴 양이 다 들어가지 않는다 — 호출별 사용량은 다음에 읽은 값과의 차이로 본다 (근거 `docs/POC.md` P11)
- 단계 호출 기록(`agent_calls` 한 행 · 원문 · 토큰 합계)은 `agent/calls.py` 의 `AgentCaller` 하나가 맡는다 — 수집(06)과 글 작성(07)이 같은 기록을 쓴다. 원문 폴더는 부르는 쪽이 정하고(수집 `raw/agent/`, 글 `post-NN-k<ID>/raw/`), `runs/` 밖이면 부르기 전에 거부한다

### 4.3 격리 검증 (`blog doctor` 의 「Claude 인증·격리」, `agent.isolation`)

- `claude auth status --json` 의 `configDirectory` 가 설정의 `config_dir` 이고 `authMethod` 가 `oauth_token`. 이 명령은 토큰이 맞는지 검사하지 않는다
- `select` 단계 설정으로 짧은 호출을 `--output-format stream-json --verbose` 로 한 번 해서
  - 첫 `system/init` 의 도구가 `StructuredOutput`(`--json-schema` 가 더함) + 단계 도구뿐이고, MCP · 플러그인 · `memory_paths` 가 없고, `cwd` 가 `agent/` 인지
  - 응답이 정상인지 — 틀린 토큰에도 init 은 나오므로 응답까지 받는다. 401 이면 토큰 거부로 알린다
- 사용량이 조금 든다. 사람이 부를 때만 돌고 `blog run` 사전 점검에는 넣지 않는다
- `CLAUDE.md` · git 상태가 실리지 않는 것은 init 에 드러나지 않으므로 화이트리스트 단위 테스트로 고정한다 (근거 `docs/POC.md` P1)

### 4.4 전역 항목 복사

인벤토리(`docs/GLOBAL_INVENTORY.md`, 00 단계에서 생성) 결정에 따라:
- 개발용 → 저장소 `.claude/` (스킬·훅·설정), 규칙 → `CLAUDE.md` 에 녹인다
- 파이프라인용 → `agent/.claude/`
- 링크하지 않고 복사한다. 개발 세션에서는 전역과 중복 실행되지 않는지 확인한다

### 4.5 AI 를 쓰는 자리 — 기계적 1차 + AI 검토 (D95)

- 순서: 규칙 · 지표로 **기계적 1차** → AI 가 뜻으로 **검토 · 고름** → 스크립트가 AI 응답을 **다시 검사**한다
- AI 응답은 스크립트가 바로 쓰는 모양으로 받는다 — pydantic 모델에서 만든 JSON 스키마, 입력에 붙인 id 로 돌려받기, 사유는 열거형 코드 + 짧은 설명
- 스크립트 검사: id 집합(모르는 id 는 버리고 · 두 곳에 있으면 쓰지 않는 쪽 · 빠진 id 는 판정 없음), 원문 근거(뉴스 키워드는 제목에 있는 글자로만), 개수 상한
- 검토 · 고르기 단계가 실패하면(사용 한도 · 스키마 불일치 등) 기계적 결과로 진행하고 경고를 남긴다 — AI 하나 때문에 수집을 멈추지 않는다. 판단 자체가 AI 인 단계(선정 · 작성)는 그 단계의 실패 처리(§9)를 따른다
- 호출마다 `agent_calls` 한 행과 실행 폴더의 원문(`raw/agent/`)을 남기고, 판정은 이력 테이블에 쌓는다

| 단계 | AI 를 쓰는 곳 | 상태 |
| --- | --- | --- |
| 06 수집 | 뉴스 키워드 고르기, 후보 키워드 검토 (§7.1) | 구현 |
| 07 글 작성 | 선정 · 리서치 · 작성 · 검증 · 일러스트 (§7.2). 기계 검사(§7.3)와 AI 검증(D36)을 함께 돌려 걸린 것을 재작성 단계가 고침. 숫자 대조에 걸린 숫자는 AI 검증이 id 로 판정하고 스크립트는 관용 표현 · 글 구성만 통과로 받음 (D38) | 구현 |
| 09 스타일 | 추출 · 수치 분석은 기계, `tone.md` 작성은 사람 + 개발 세션의 Claude (§7.7) | 구현 |
| 11 노출 모니터링 | 노출 확인은 기계. 누락된 글의 제목 · 키워드 패턴을 AI 가 분석할지는 11 계획에서 정한다 | 후보 |
| 08 임시저장 | 쓰지 않는다 — 누를 요소는 이름표 · 개수로만 찾고 클릭 가드를 거친다 (§7.6) | 쓰지 않음 |

## 5. 설정

- `config/config.toml` (git 으로 추적, D123) — 비밀이 아닌 값. 테스트는 `tests/fixtures/config.toml` 을 고쳐 쓴다 — 크롬 프로필은 늘 임시 폴더 (`tests/conftest.py`)
- `.env` (git 제외) — API 키, 텔레그램 토큰
- Claude 토큰은 `.env` 가 아니라 **키 파일**에서 읽는다 (경로만 설정에)
- `config.py` 가 **pydantic-settings** 로 `config.toml` 과 `.env` 를 한 모델로 읽어 검증한다 (D16). 잘못되면 시작을 거부하고 어디가 왜 틀렸는지(`agent.steps.research.model: 값이 없습니다` 꼴) 출력한다
  - 읽는 출처는 `config.toml`(tomllib 로 읽어 init 인자로 넘김) > `.env` 둘뿐이다. **환경변수는 읽지 않는다** (D17) — `settings_customise_sources` 로 고정. 기본 순서는 환경변수가 파일보다 앞서, 같은 이름의 환경변수가 설정을 조용히 덮어쓴다
  - 설정 칸에는 기본값이 없다 — `config.toml` 의 키는 모두 필수이고 모르는 키는 거부한다. `.env` 의 모르는 키(`ANTHROPIC_API_KEY`, Claude 토큰 등)도 거부한다. 실제 설정과 테스트 설정이 모델을 통과하는지는 테스트가 고정한다
  - 상대 경로는 저장소 루트 기준, `~` 는 홈으로 펼친다
  - 비밀값은 `SecretStr` 로 받는다 (로그·`repr` 에 값이 찍히지 않게). 빈 값은 없음(`None`)으로 보고, 그 값을 쓰는 단계가 있는지 확인한다. 오류 메시지에는 입력값을 싣지 않는다
- `daily_drafts = 0` 이면 자동 실행(`blog run --trigger schedule`)이 시작을 거부한다 (하루 편수는 D84)

## 6. 데이터

### 6.1 SQLite 스키마

위치: `data/blog.db`. WAL 모드. 시각은 KST ISO8601 문자열. 만든 테이블의 정본은 `src/blog_auto/db/schema.py` 다 — 스키마를 바꿀 때는 기존 마이그레이션을 고치지 않고 하나를 덧붙인다(`PRAGMA user_version` = 적용된 마이그레이션 수).

| 테이블 | 담는 것 | 만든 단계 |
| --- | --- | --- |
| `runs` | 실행 한 번 — `COMMAND`(RUN · COLLECT …) · 시작 / 끝 · 종료 코드 · 요약 JSON. 끝 시각이 없으면 중단된 실행. `blog run` 은 수집 · 작성 · 저장을 한 행에 담는다(요약에 수집 · 글 · 백업 · 알림 실패) | 06 · 10 |
| `keywords` | 후보 키워드 — 주제 · 상태(NEW · USED · SKIPPED · EXCLUDED) · 사유. 수집은 USED · SKIPPED 를 바꾸지 않고, 주제는 처음 본 값을 두되 AI 검토가 재분류하면 그 값 | 06 |
| `keyword_snapshots` | 키워드 · 날짜당 한 행의 지표 (아래) | 06 |
| `api_calls` | 외부 API 호출 한 번 — 결과 · 소요 시간 · 원문 경로. 호출 상한을 이 기록으로 센다 (D76) | 06 |
| `indicators` | 차트용 지표 시계열(ECOS) — 시리즈 · 기간 · 값 · 단위. 같은 기간은 덮어쓴다 | 06 |
| `agent_calls` | 에이전트 호출 한 번 — 단계 · 모델 · 비용 · 토큰(`modelUsage` 합, §4.2) · 한도 사용률(`FIVE_HOUR_UTILIZATION` · `SEVEN_DAY_UTILIZATION`, 0 ~ 1, 07 에서 더함) · 실패 갈래 · 원문 경로. `POST_ID` 는 `posts` 보다 먼저 만든 칸이라 외래 키가 없다 | 06 |
| `keyword_reviews` | AI 후보 검토 판정 이력 — 덧붙이기만 하고, 유효 기간 안의 마지막 판정은 다시 묻지 않고 쓴다 (D95) | 06 |
| `posts` | 글 한 편 — 실행 · 키워드(외래 키) · 형식 · 검색 의도 · 제목 · 상태와 사유 · 글 폴더(`runs/` 기준) · 저장 / 발행 시각. 상태는 STARTED → RESEARCHED → DRAFTED(패키지 완성) / GATE_FAILED(검사 실패) / SKIPPED(호출 · 이미지 실패) → SAVED(임시저장, `SAVED_AT`) / SAVE_FAILED(입력을 시작한 뒤 저장 실패). 이미 SAVED 인 글을 다시 저장하다 실패하면 SAVED 그대로. STARTED · RESEARCHED 로 남으면 중단된 글. 11 이 PUBLISHED 를 더한다 | 07 · 08 |
| `saves` | 임시저장 시도 한 번 — 실행 · 글(DB 에 없는 패키지면 NULL) · 패키지 경로(`runs/` 기준, 밖이면 절대 경로) · 제목 · 시작 / 「저장」 누른 / 끝 시각 · 결과(SAVED · FAILED · DECLINED, NULL 이면 끊김) · 실패 갈래 · 사유 · 저장 전후 글 수 · 화면 폴더. 누른 시각은 누르기 «직전»에 커밋하고 하루 상한은 이 칸으로 센다 (D103). 이어쓰기 팝업이 우리 것인지도 이 기록으로 가른다 (D107) | 08 |

`keyword_snapshots` 칸의 뜻:
- `ORIGIN`: SEED(시드 키워드의 연관 키워드) / NEWS(뉴스 키워드)
- `MONTHLY_PC` · `MONTHLY_MOBILE`: 월간 검색수. NULL = 검색광고가 `'< 10'` 으로 줌 — 점수에서만 0 으로 본다 (D77)
- `COMP_IDX`: 경쟁 정도 원문(높음 · 중간 · 낮음)
- `DOC_COUNT`: 블로그 문서 수. NULL = 조회하지 않음(제외 · 호출 상한)
- `TREND_MULTIPLE`: 검색량 증가율의 배수 값. 사람에게는 `+24%` 로 보인다. NULL = 재지 않음
- `RAW_JSON`: 검색광고 행 · 데이터랩 일별 비율 · 블로그 total · AI 판정
- 같은 날 다시 수집하면 **그 날 결과를 통째로 바꾼다** — 이번 실행이 쓰지 않은 그 날 행은 지운다. 한 행도 못 쓴 실행은 지우지 않는다. 지운 행의 원문은 실행 폴더에 있다 (D77)

아직 만들지 않은 테이블 (초안):

```sql
-- 노출 확인 (11)
CREATE TABLE exposure_checks (
    ID INTEGER PRIMARY KEY,
    POST_ID INTEGER NOT NULL REFERENCES posts (ID),
    CHECKED_ON TEXT NOT NULL,
    QUERY TEXT NOT NULL,
    FOUND INTEGER NOT NULL,                    -- 0 / 1
    RANK INTEGER,
    UNIQUE (POST_ID, CHECKED_ON, QUERY)
);
```

- 백업: `VACUUM INTO` (실행 중에도 일관된 복사본, `blog db backup`). 백업 · 내보내기는 **마이그레이션 없이** 연다 — 스키마를 올리기 전의 사본을 뜰 수 있게(`[실측] 2026-11-18` 백업이 먼저 v3 으로 올렸음). 텍스트 덤프: `iterdump()`
- 누적 통계 테이블은 만들지 않는다. 필요하면 조회 시점에 계산한다

### 6.2 실행 폴더

```
runs/20261118-0000-a1b2/              RUN_KEY (ASCII) — blog run · collect · write · save · style extract · style stickers
├── run.jsonl                         단계 로그 (한 줄 JSON, 비밀값 가림)
├── raw/api/0001-searchad.json.gz     외부 API 호출 원문 — 요청(키 뺌) · 응답 본문 그대로, 비밀값 가림 (D78)
├── raw/agent/<step>-<session>.json   에이전트 원문 (수집의 AI 단계 · 선정)
├── select.json                       선정 — 후보(id) · 응답 · 받아들인 것 · 응답 문제 (07)
└── post-01-k123/                     post-<순번>-k<KEYWORD_ID>
    ├── research.json                 열리지 않는 출처를 뺀 리서치 (작성 · 검증의 근거)
    ├── draft.json                    작성 단계 응답(파싱 결과)
    ├── draft-rewrite-1.json          재작성 응답 (있으면)
    ├── gate.json                     구성 변주 · 리서치 시도(URL 확인 · 뺀 출처) · 검사 회차(실패 · should_fix · AI 가 넘긴 숫자 · 합친 검증 응답과 각 응답) · 뺀 블록 · 버린 강조 조각 · AI 마무리(넘긴 지적 · 회차마다 판정과 다시 본 자동 검사, `finalize`) · 실패 사유
    ├── post.json                     조립된 글 패키지 (임시저장 입력)
    ├── images/*.png                  제목 카드 · 차트 · 일러스트
    ├── images/block-N-illustration.svg  일러스트 원문 — 검사에 걸린 것도 남김 (D41)
    ├── raw/<step>-<session>.json     에이전트 원문
    └── save/<YYYYMMDD-HHMMSS>/       임시저장 시도 한 번 (08) — stickers.json(무작위로 고른 스티커 블록 → 팩 · 스티커)
                                      · compare.json(대조 · 알림 · 발행 창에서 확인한 카테고리 · 태그) · editor-NN.png(누르기 전 편집 화면)
                                      · after-save.png · list.png · save.json(글 수 전후 · 목록 항목 · 확인창),
                                      실패하면 last-screen.png · last-article.html · last-notes.json
                                      · last-sticker-tabs.html(스티커 패널이 열려 있었으면 팩 탭 줄 원문)
```

- `blog run` 은 실행 폴더 하나에 수집 원문(`raw/api/`)과 선정 · 글 폴더를 함께 남긴다 — 수집 · 작성 명령과 같은 본문(`collect_in_run` · `write_in_run`)을 한 실행 기록 안에서 부른다
- 원문 보관 기간은 정하지 않는다 (D78). `runs/` 는 `blog db backup` 에 들어가지 않는다

## 7. 모듈

### 7.1 collector — 트렌드 수집

`blog collect` 한 번의 흐름(`collector/pipeline.py`). 기계적으로 1차를 하고 AI 가 검토한다 (§4.5).

1. **후보 모으기**
   - 주제별 시드 키워드 → 검색광고 키워드 도구 → 연관 키워드. 힌트는 공백을 빼고 요청당 5개
   - 뉴스 검색(주제별 질의, 최신순 `news_display` 건) → kiwi 로 뉴스 키워드 후보(빈도순 `news_phrase_pool` 개) → **AI 가 주제당 `news_phrase_top_n` 개를 고름** → 제목에 없는 글자로 만든 키워드는 버림 → 검색광고에서 그 키워드 **자신의 행만** 후보로 (연관 키워드까지 넣으면 뉴스 후보가 수천 개로 는다)
2. **제외 키워드 (1차 거름)**: `exclude_terms` 를 양쪽 공백을 빼고 포함 비교
3. **AI 후보 검토**: 주제마다 월간 검색수 상위 `review_top_n` 개의 키워드 글자 · 주제만 넘겨 `keep` / `reject`(사유 코드) / 주제 재분류를 받는다. 판정은 `keyword_reviews` 에 쌓고 `review_valid_days` 동안 다시 묻지 않는다. AI 가 돌았으면 통과한 후보만 아래 호출 자리를 쓴다
4. **검색량 증가율 (데이터랩)**: 통과 후보 중 뉴스 키워드 먼저, 나머지는 월간 검색수 순으로 `datalab_top_n` 개. 월간 검색수가 비슷한 것끼리 5개씩 요청한다 — 한 요청 안에서 가장 큰 값이 100 이라 큰 키워드와 묶인 작은 키워드는 0 근처로 눌린다. 어제까지 `trend_recent_days + trend_base_days` 일을 받고, 창은 응답의 마지막 날짜에 맞춘다(어제 데이터가 아직 없을 때)
5. **블로그 문서 수**: 주제마다 「월간 검색수 × max(증가율 배수, 1)」 순으로 `doc_count_top_n` 개 — 크기가 중간이어도 빠르게 오르는 키워드가 자리를 받는다 (D79). 그 선 위에서 제외된 후보는 사유와 함께 EXCLUDED 로 남긴다
6. **점수 (초기식, 운영하며 조정)**
   - `volume = PC + 모바일 월간 검색수`, `trend = 최근 평균 / 앞 기간 평균` (상한 `trend_multiple_cap`, 앞이 0 이고 최근만 있으면 상한, 둘 다 0 이면 없음)
   - `score = log1p(volume) × min(volume / (doc_count + 1), volume_per_doc_cap) × max(trend, 1)`
7. **ECOS 지표**: `[[collector.ecos_series]]` 마다 `lookback` 개 기간 → `indicators`
8. **실패**: API 인증 실패는 전체 중단. API 하나가 상한(코드 상한 · 429 · ECOS `ERROR-602`)에 닿으면 그 API 만 멈추고 나머지는 계속한다. AI 단계 실패는 기계적 결과로 진행하고 경고

- 호출은 모두 `collector/http.py` 를 거친다 — 호출 전 상한 확인(D76), 시도마다 `api_calls` 한 행과 원문(D78), 정한 갈래만 1번 재시도, 비밀값 가림. API · AI 호출은 트랜잭션 밖에서만 한다(기록이 되돌려지면 상한을 덜 셈)
- 응답 · 요청이 공식 문서와 다른 점 (`[실측] 2026-11-18`, 코드에서 처리)
  - 검색광고: 힌트에 공백이 있으면 HTTP 400(code 11001). 월간 검색수는 대부분 정수이고 10 미만만 `'< 10'`(문서는 모두 문자열 `"<10"`). `compIdx` 는 한글(문서는 low · mid · high). 일부 큰 키워드(「기준금리」 · 「경제성장률」)는 `'< 10'` 한 행만 와 후보가 되지 못한다 — 광고 제한 키워드로 추정
  - ECOS: 오류도 HTTP 200 본문의 `RESULT.CODE`(`INFO-100` · `INFO-200` …)로 온다
  - 데이터랩: 그룹당 키워드 수가 API 문서는 20, 이용 가이드는 5 — 그룹당 1개만 써서 영향이 없다

### 7.2 writer — 선정·리서치·작성

`blog write` 한 번(`writer/command.py`)과 글 한 편(`writer/post.py`)의 흐름. 단계 호출은 모두 `AgentCaller`(§4.2)를 지나고, 테스트는 호출 · 그리는 쪽을 가짜로 바꾼다.

| 단계 | 입력 | 출력 모델 | 도구 |
| --- | --- | --- | --- |
| 선정 (실행당 1회) | 후보(id 붙임) — 주제마다 점수 상위 「편수 × `candidate_multiplier`」개(D97) 또는 `--keyword` 하나(D99), 최근 `select_recent_days` 일 내 글, 편수, 주제 정책 | `SelectResult` (id · 형식 · 검색 의도 / 제외 id · 사유 코드) | 없음 |
| 리서치 (글마다) | 키워드, 검색 의도, 형식, 오늘 날짜, (다시 할 때) 검사에 걸린 사유 | `Research` | WebSearch, WebFetch |
| 작성 (글마다) | Research, 말투(tone), 글 구조(format), 구성 변주(D34), 최근 내 글의 제목 · 소제목 · 첫 문장, 스티커 감정 목록, 차트 데이터 목록(값 없이), 규칙 | `PostDraft` | 없음 |
| 검증 (회차마다 `factcheck_samples` 번, D36 · D135) | Research + PostDraft(블록마다 번호) + 주제 정책 + 숫자 대조에 걸린 숫자(id) | `FactCheck` (`findings` · `number_reviews` · `verdict`) — 여러 번이면 합친다 | 없음 |
| 재작성 (`max_rewrites` 회) | 앞 초안 + 기계 검사 사유 · 검증의 `must_fix` · 근거 없는 숫자 + 검토 항목(`should_fix`) · 가독성 알림 (D120) | `PostDraft` | 없음 |
| AI 마무리 (재작성을 다 쓰고도 지적이 남으면, `finalize_max_rounds` 회까지, D136) | 마지막 원고 + 자동 검사 사유(기계 · 근거 없는 숫자) · 남은 지적(id 붙임 — 반드시 · 검토) · 가독성 알림. 다시 할 때는 자동 검사 사유만 | `FinalDraft` (`PostDraft` + 지적마다 `decisions`) | 없음 |
| 일러스트 (선택, 검사 통과 뒤) | 일러스트 블록의 그릴 내용(`spec`) | `Illustration`(SVG) | 없음 |

- 프롬프트 파일은 `agent/prompts/*.md`, 변수는 jinja2 로 채운다. 파일 머리의 변수 목록 · 템플릿이 쓰는 변수 · 코드가 넘기는 변수가 같은지 테스트가 고정한다
- **선정 응답 재검사(D95)**: 모르는 id 는 버리고, 선정 · 제외 둘 다면 쓰지 않는 쪽, 같은 후보 두 번 · 개수 초과는 버리고, 띄어쓰기를 뺀 글자가 서로를 품는 키워드는 하나만(D97). `--format` 을 주면 형식을 고정한다
- **리서치**: 출처 URL 을 확인해(§7.3) 열리지 않는 출처와 그 출처에만 기댄 사실을 뺀 뒤 리서치 검사 — 걸리면 사유를 넣어 `max_research_reruns` 회 다시 한다. 글에서 풀어 설명할 개념 · 계산 방식도 출처와 함께 `facts` 로 모은다 — 검증은 리서치에 없는 설명을 반드시 고칠 것으로 본다(D133)
- 리서치와 작성 · 검증은 **별도 세션**. 작성 · 검증에는 웹 도구를 주지 않는다 — Research 에 없는 사실을 새로 들여오지 못하게. 검증의 근거는 리서치뿐이다. 검증의 엄격도는 「독자가 믿게 될 내용이 리서치에 있는가」로 가른다 — 없거나 다르면 반드시 고칠 것(상식 · 정의 · 추론한 설명도), 내용은 맞고 출처 표시 · 표현 범위만 어긋나면 검토 항목(D133)
- **검사 회차**: 기계 검사(§7.3)와 AI 검증을 돌리고, 걸리거나 검토 항목(`should_fix`)이 있으면 사유를 합쳐 재작성 → 다시 둘 다(D120). AI 검증은 회차마다 `factcheck_samples`(운영 2)번 — 한 번은 여러 번 합친 지적의 절반쯤만 찾는다(P18). 지적은 합집합(같은 블록 · 같은 인용은 하나로, 엄격도가 갈리면 반드시 쪽), 숫자 판정은 모든 응답이 관용 · 구성이라야 넘기고, verdict 는 합친 지적에서 다시 센다(D135). 어느 재작성이든 검토 항목 · 가독성 알림을 함께 넘기고(재작성 AI 에게는 블록 번호 · 영어 종류, `finding_text`), 가독성 알림만 있으면 재작성하지 않는다(D56). 재작성은 `max_rewrites`(운영 3)번까지, 사유가 가리킨 블록 · 제목 · 썸네일 문구만 고친다(다른 블록은 글자 그대로 — 새 검토 항목이 덜 생기게). 검토 재작성의 결과가 검사에 걸리면 통과했던 앞 원고로 돌아가 마무리한다 — 멀쩡한 글을 버리지 않게. AI 검증 호출이 한도 · 인증이 아닌 이유로 실패하면 남은 응답으로 판정하고(`gate.json` 에만), 모두 실패하면 기계 검사만으로 판정하고(걸린 숫자는 모두 실패) 사람에게 경고한다(D95)
- **AI 마무리 (D136)**: 재작성을 다 쓰고도 지적이 남으면 사람에게 넘기지 않고 AI 가 최종본을 쓴다 — 반드시 고칠 것과 자동 검사 사유는 모두 고치고(확인된 범위로 좁히거나 빼서 오해 여지가 없게), 검토 항목은 id(`f1` …)별로 고치거나(`fixed`) 리서치 근거를 들어 그대로 둔다(`kept`). 「끝내라」 지시는 이 단계에만 붙는다(작성 프롬프트의 `finalize`). 마무리 원고는 AI 검증을 다시 하지 않고 자동 검사(기계 검사 · 숫자 대조 — 앞 검증이 관용 · 구성으로 넘긴 숫자는 같은 숫자 · 같은 문맥일 때만 이어받음)만 다시 보고, 걸리면 그 사유만 고치는 마무리를 `finalize_max_rounds`(운영 3)번까지 — 그래도 걸리면 GATE_FAILED(폭주 방지, 정상 흐름에서는 생기지 않는다). 판정과 응답 문제(판정 누락 · 모르는 id · 반드시 고칠 것을 둠)는 `gate.json` 의 `finalize` 에만 남는다. 마무리 호출이 한도 · 인증이 아닌 이유로 실패하면 검사를 통과한 원고는 그대로 저장하고 알리며, 아니면 다른 호출 실패처럼 SKIPPED
- 구성 변주: `style_packs/<format 팩>/formats/variations.toml` 의 축마다 선택지 하나를 무작위로 골라 작성 프롬프트에 넣고 `PostPackage.variation` 에 남긴다 (D34). 재작성은 같은 변주를 쓴다
- 출처 목록 · 링크는 본문 블록에 넣지 않는다. 블록의 `source_ids` 는 리서치 출처 id 를 가리키는 검사용이다 (D35 · D39)
- 검토 항목 · AI 마무리의 판정 · AI 가 넘긴 숫자 · 뺀 블록은 사람에게 알리지 않고 글 폴더의 `gate.json` 에 남는다 — 미리보기는 만들지 않고 사람은 에디터에서 최종본을 본다 (D120 · D131 · D136)
- 실패와 상태: 호출 실패는 §9 대로(`other` 만 `other_max_retries` 회 다시), 한도 · 인증이면 남은 글을 시작하지 않는다. 키워드 상태는 D88
- 가독성(D37 · D56): 블록 안 줄은 한 줄에 한 문장, 문장 중간에서 줄을 바꾸지 않는다 — PC 에서 문장이 잘려 보이지 않게. 줄 · 블록 상한은 설정 `[writer] line_chars_max` · `block_lines_max` 하나를 작성 프롬프트 변수와 가독성 검사(알림)가 같이 읽는다. 말투 팩은 리듬만 정한다. 문단 사이 빈 줄은 모델이 아니라 조립 · 임시저장이 넣는다

### 7.3 gates — 검사

게이트는 값을 받아 사유 문자열 목록을 돌려준다(빈 목록이면 통과). 예외를 올리지 않는다. 사유는 재작성 프롬프트에 그대로 들어가므로 무엇을 어떻게 고칠지까지 적는다.

| 검사 | 대상 | 실패 시 |
| --- | --- | --- |
| 스키마 | 모든 응답 | 재시도(other) |
| 출처 실재 | 리서치 출처 URL: HEAD 가 안 되면(400 이상 · 시간 초과) GET 으로 다시. 404 · 410 · 접속 불가는 뺀다, 401 · 403 · 429 · 5xx 는 있는 것으로 본다. 같은 URL 은 한 실행에 한 번 | 그 출처와 그 출처에만 기댄 사실을 빼고 리서치 검사로 |
| 리서치 | 서로 다른 검색어(공백 · 대소문자 무시) `min_queries` · 출처 `min_sources` · 출처 id 겹침 · 사실의 출처 연결 · policy 는 공식 도메인 출처 `policy_min_official`(도메인 경계로 비교 — `gokorea.kr` 은 `korea.kr` 이 아님, P11. 모델이 적은 `is_official` 은 보지 않음) | 리서치 재실행 |
| 숫자·날짜 대조 (D36 · D38) | 제목 · 썸네일 문구 · 제목 후보 · 요약 · 태그 · 모든 블록의 숫자가 리서치 `facts` · `conflicts` 에 있는지(값만, 「만 · 억」 환산 · 이어 쓴 금액 · 날짜 꼴 처리). 오늘의 연 · 월(일은 아니다 — 기준일은 월까지, D134) · 키워드 · 검색 의도의 숫자, 10 이하의 셈말(「3단계」), 숫자가 든 관용 표현은 뺀다 | AI 검증의 숫자 판정 → 관용 표현 · 글 구성이 아니면 재작성 |
| 숫자 블록 출처 | 근거가 필요한 숫자가 든 문단 · 목록 · 인용 · 표에 `source_ids` 가 있고, 리서치 출처 id 만 가리키는지 | 재작성 |
| 금지 표현 | `agent/rules/banned_phrases.toml`(작성 프롬프트와 같은 파일) — 제목 · 썸네일 문구 · 본문 · 태그. 경험 꾸며내기 · 투자 권유 · 쓴 날에 묶인 인사(D134)는 1건이라도 실패, 상투어는 `max_count` 를 넘으면 | 재작성 |
| 글 모양 | 블록 순서(에디터에서 시험한 모양만 — 첫 블록은 문단, 목록 · 인용 · 표 뒤는 왼쪽 정렬 문단, 구분선 · 이미지 · 스티커 앞은 왼쪽 정렬 문단, 구분선 뒤는 문단 · 소제목), 빈 블록, 표 칸 수, finance 는 마지막이 고지문, 일러스트 `illustration_max`, 차트는 넘겨 준 series_id 만, 스티커는 매핑된 감정만, 썸네일 문구는 정확히 2줄 · 줄마다 `thumbnail_line_chars_max` 자(공백 포함) 이하(D127), 표는 `table_columns_max` 열 이하(D121 — 이것만은 사람이 고친 `post.json` 의 저장 전 검사에 없다), 태그는 공백 · `#` 없이(발행 창 태그 칸에 그대로 친다, D137) | 재작성 |
| 유사도 | 최근 `similarity_recent_days` 일 내 글(DRAFTED 이상, `post.json`)과 본문 문자 5-gram 자카드(공백 무시)가 `similarity_max` 를 넘는지 | 재작성 |
| 참고 샘플 겹침 (D55) | 제목 · 썸네일 문구 · 본문 · 태그가 참고 샘플(`style_packs/*/samples/` 의 모든 글자)과 공백을 빼고 `reference_overlap_min_chars` 자 이상 그대로 겹치는 조각 | 재작성 |
| 길이 | 본문 글자 수(표 · 이미지 제외, 공백 포함) `length_min` ~ `length_max` | 재작성 |
| 가독성 (D56 · D121) | 문단 블록의 한 줄이 `line_chars_max` 자, 블록이 `block_lines_max` 줄을 넘는지. 표 칸(머리행 포함, 칸 안 줄마다)이 그 표의 모바일 한 줄 `table_cell_chars_max` × 3 ÷ 열 수 자를 넘는지 — 표 하나에 알림 하나 | **알림만** — 알림의 「사람이 볼 것」(전문은 `gate.json`) |
| SVG | 파싱 가능, 금지 요소(`script` · `foreignObject` · `image` · 애니메이션 …) · 이벤트 속성 · 외부 참조 · DOCTYPE · ENTITY 없음, 크기 상한 | 그 일러스트 블록만 빼고 조립 |

### 7.4 images — 이미지

| 종류 | 방법 |
| --- | --- |
| 제목 카드(대표 이미지) | `templates/title_card.html` → 같은 방식. 1080×1080, 위에서부터 꼬리표(블로그 카테고리 이름) · 썸네일 문구 두 줄(둘째 줄은 강조색) · 기준 월 (D127). 글자는 가운데 16:9 띠 안(D47) — 템플릿의 `#band` 상자. 문구는 카드 폭의 16% 에서 시작해 글자 요소(`data-fit`)가 띠 밖으로 나가면 0.94배씩 줄여 10번까지 다시 그린다 — 끝내 넘치면 그 글을 멈춘다(잘린 대표 이미지를 남기지 않게). 문구 줄은 줄바꿈하지 않고 너비를 글자 폭(`max-content`)으로 둔다 — 상자 너비로 재면 오른쪽이 잘려도 넘침으로 잡히지 않는다 |
| 차트 | matplotlib + 번들 폰트 → PNG. 데이터는 수집한 ECOS 지표(`indicators`)만, 모양은 지표마다 `chart_style`(D49), 아래에 「출처: 한국은행 경제통계시스템(ECOS)」(약관 제7조②). 작성 단계에는 지표 목록만 넘기고 값은 넘기지 않는다 — 차트 수치를 본문에 옮겨 쓰지 않게. 데이터랩 추이 · 리서치 수치 차트는 쓰지 않는다(데이터랩 약관 미검증, 지어낸 점 방지) |
| 일러스트 | SVG 검사(§7.3) → 통과한 트리를 다시 직렬화 → 같은 크롬에서 렌더 → PNG. 일러스트가 다른 글꼴을 적어도 번들 폰트로 그린다 |

렌더하는 크롬 (D46): 시스템 크롬을 **헤드리스 · 임시 프로필**로 띄운다 — 로그인한 전용 프로필을 쓰지 않는다. 페이지의 네트워크 요청은 모두 막는다. 실행에서 처음 그릴 때만 띄우고 실행이 끝나면 닫는다(`ChromePainter`).

폰트는 `assets/fonts/` 의 번들 폰트를 `@font-face` 의 data URL 로 넣는다 (시스템 폰트에 의존하지 않음. 네트워크를 막은 `set_content` 페이지는 `file://` 글꼴을 읽지 못한다). 렌더 뒤 굵기마다 `FontFace` 가 `loaded` 인지 확인한다 — 못 읽으면 조용히 기본 글꼴로 그려지기 때문.

### 7.5 조립

검사를 통과한 `PostDraft` + 일러스트 → `PostPackage`(`post.json`) (`writer/assemble.py`). 미리보기는 만들지 않는다 (D120). 모델은 `src/blog_auto/models.py` (§8).

- 강조 (D125): 조립 직전 `writer/emphasis.py` 가 문단의 강조 조각을 고른다 — 그 문단의 한 줄 안에 그대로 있는 조각만, 한 문단에 하나, 글당 굵게 `emphasis_bold_max` · 강조색 `emphasis_accent_max`(조각 `emphasis_accent_chars_max` 자 이내), 넘으면 글 순서대로 앞의 것. 버린 조각은 `gate.json` 의 `emphasis_dropped` 에만 남기고 재작성하지 않는다 — 본문 글자는 바꾸지 않아 검사 · 저장 전 대조와 무관하다
- 그리지 못한 일러스트 블록(검사 실패 · 호출 실패)은 빼고 조립한다 — 이미지 블록은 왼쪽 정렬 문단 바로 뒤에만 와서 빼도 블록 순서 규칙이 깨지지 않는다. 일러스트 블록의 대체 텍스트는 그림 쪽 설명으로 바꾼다
- `images` 는 블록 번호(뺀 뒤의 번호) → PNG 상대 경로, 제목 카드는 `title_card`. 제목 카드는 본문 맨 앞의 첫 이미지라 에디터에서 「대표」가 된다(P11)
- `sources` 는 블록이 가리킨 리서치 출처만(리서치 순서) — 본문에는 보이지 않는다(D35)
- 사람이 보는 검토 항목 · 가독성 알림의 위치는 블록 번호가 아니라 바로 앞 소제목(「소제목 「…」 아래」, 첫 소제목 앞은 「도입부」), 검토 항목의 종류는 우리말(오해 소지 · 과장 · 단정 · 근거 없음 · 자료와 다름 · 출처 틀림 · 주제 정책 위반) — `gates/location.py` · `writer/review.py` (D116). 재작성 AI 에게 넘기는 사유는 블록 번호 · 영어 코드 그대로 — 그 AI 는 번호로 고칠 자리를 찾는다
- 검사에 끝내 걸린 글은 패키지를 만들지 않는다

`PostPackage` 는 임시저장 단계의 **유일한 입력**이다. 사람이 `post.json` 을 고친 뒤 `blog save` 로 다시 저장할 수도 있다.

### 7.6 publisher — 임시저장

**브라우저 (`browser/`)**
- 크롬 실행: `<chrome_path> --user-data-dir=<profile_dir> --no-first-run --remote-debugging-port=<debug_port>` (설정 `[browser]`)
  - 자동화 옵션(`--enable-automation` 등)을 붙이지 않는다. 위장 패치도 하지 않는다 — 이렇게 띄워 CDP 로 붙으면 `navigator.webdriver` 가 `false` 이고 자동화 표시줄이 없다 (`docs/POC.md` P5)
  - 디버깅 포트는 `127.0.0.1` 에만 열리고(P5), **저장하는 동안만** 크롬을 띄웠다가 끝나면 닫는다 (포트가 열린 동안 같은 PC 의 다른 프로세스가 로그인된 브라우저를 조종할 수 있으므로, D102)
  - 띄우기 전에 거부: 전용 프로필의 크롬이 이미 떠 있음(프로필 잠금 `SingletonLock` — 새 실행은 기존 창에 넘기고 끝나 포트가 안 열림), 디버깅 포트를 다른 프로그램이 씀(남의 브라우저에 붙지 않게)
  - **예약 실행만** 사람이 켜 둔 전용 크롬을 끄고 띄운다 (D119, `chrome.quit_running`): 잠금 링크의 대상 「호스트 이름-프로세스 번호」에서 번호를 읽고, 그 프로세스의 실행 줄에 이 프로필의 `--user-data-dir` 가 있을 때만 그 앱에 「종료」 요청(⌘Q 와 같음 — `osascript` 의 `NSRunningApplication.terminate`) → 잠금이 풀릴 때까지 기다림. 안 풀리면(나가기 확인 창 등) 강제로 끄지 않고 「크롬을 띄우지 못함」으로 멈춘다. SIGTERM 은 macOS 크롬이 정상 종료로 받지 않아 잠금 파일이 남는다(P16). 낮의 수동 실행은 사람이 그 창을 쓰는 중일 수 있어 지금처럼 거부
- 연결: `playwright.chromium.connect_over_cdp("http://127.0.0.1:<port>")`. 기본 컨텍스트(`contexts[0]`)가 전용 프로필의 로그인을 가진다
- 닫기: CDP `Browser.close` 를 보내고 포트 · 프로필 잠금이 풀릴 때까지 기다린다 — Playwright 의 `browser.close()` 는 CDP 연결이면 연결만 끊고, macOS 는 창을 닫아도 크롬이 남는다
- 크롬 창을 앞으로 가져오지 않는다 — 사람이 다른 앱에 치던 글자가 에디터로 들어간다 (P6)
- `blog chrome login`: 같은 프로필로 **디버깅 포트 없이** 크롬만 띄워 사람이 로그인하게 한다. 로그인 뒤 ⌘Q 로 종료

**모듈** (`publisher/`)

| 파일 | 맡는 일 |
| --- | --- |
| `plan.py` | 블록 순서 규칙 · 글 패키지 → 에디터 동작 목록 · 저장 전 대조 기준 (순수 함수) |
| `editor.py` | 동작 실행 · 에디터 읽기 · 대조 · 편집 화면 나눠 찍기 |
| `session.py` | 진입 판별(로그인 화면 · 모르는 화면 · 이어쓰기 팝업) · 팝업 시각 읽기 · 로그인 쿠키 |
| `guard.py` | 클릭 가드 (아래) |
| `save.py` | 저장 흐름 · 시도 기록 · 하루 상한 · 실패 뒤 멈춤. 브라우저 쪽은 주입 가능한 드라이버(테스트는 가짜) |
| `command.py` | `blog save` 한 번 — 실행 기록 · 실행 폴더 |

**동작 계획** (`plan_editor`, 근거 `docs/EDITOR_NOTES.md` · `docs/POC.md` P6 · P7 · P11 · P12)
- 블록 순서 규칙(`order_problems`)과 동작 계획이 한 모듈에 있다 — 07 검사의 `check_block_order` 가 이 규칙을 그대로 쓴다. 계획은 규칙이 받은 모양에서만 동작을 만들고, 규칙이 받는 짧은 배열(블록 10종 · 길이 4까지)은 모두 계획이 만들어진다는 것을 테스트가 고정한다 — 규칙만 넓히면 테스트가 「내부 불변조건 위반」으로 걸린다
- 순서: 제목 → 본문 자리표시 → 제목 카드(첫 이미지 = 「대표」) → 블록마다 → 「AI 활용 설정」 모두 → 사진 설명들 → 이미지 · 스티커 가운데 정렬(D57). 임시저장은 동작 목록이 아니라 실행기의 따로 된 단계다 — 대조 · 세션 검사 · 사람 확인이 그 앞에 끼어야 해서
- 입력 방식 (D63): HTML 붙여넣기(에디터의 숨은 입력 iframe 에 합성 `paste` 이벤트 — 시스템 클립보드는 쓰지 않음) · 소제목은 「문단 서식 변경」 → 「소제목」 · 가운데 정렬 뒤 새 문단은 Ctrl+⌥+L · 목록 · 인용구 · 에디터 표는 뒤 문단과, 구분선은 앞뒤 문단(또는 소제목)과 한 번에 붙여넣는다. 이미지 · 스티커는 앞 문단 뒤에 Enter 없이 들어가고 커서는 그 아래 빈 문단에 있다. 목록 항목 · 칸 · 인용구 안 줄바꿈은 `<br>`, 소제목은 키 입력이라 한 줄로
- 문단 강조 (D125): 그 줄에서 조각이 처음 나오는 곳을 굵게 `<b>` · 강조색 `<b><span style="color:#D9381E">` 로 감싼다(한 블록에 조각마다 한 곳). `<b>` · 글자색이 붙여넣기에서 남는 것은 P6 에서 확인했고, 둘을 겹친 모양은 10b 수동 실행의 저장 화면으로 본다. 대조는 글자만 보므로 바뀌지 않는다. 사람이 고친 `post.json` 에서 조각이 본문에 없으면 감싸지 않는다
- 빈 줄 (D100): 블록 사이에 빈 문단 하나(붙여넣기 안 `<p><br></p>`, 소제목 앞은 Enter). 블록 안 줄은 붙인다. 이미지 · 스티커 앞뒤와 「구분선 → 소제목」 사이에는 넣지 않는다(에디터가 지움). 「소제목 → 에디터 표」 사이에도 넣지 않는다(D117 — 소제목과 표가 떨어져 보임). 그림으로 끝나면 커서가 있던 빈 문단 하나가 남는다
- 캡션 (D101): 에디터 표는 표 바로 아래 회색 문단, 차트 · 일러스트는 사진 설명 칸
- 「AI 활용 설정」 (D41): 일러스트만 켠다. 화면 밖 이미지의 토글은 `visibility:hidden` 이고 본문에 커서가 있는 동안에도 숨어 있어 — 그 이미지를 화면 가운데로 스크롤하고 마우스를 올린 뒤 좁은 가드로 누른다. 켜짐 표시는 토글 버튼의 `se-is-selected`(묶음 div 의 것은 선택된 컴포넌트에도 붙음)
- 사진 설명: 빈 칸은 숨어 있어 그 이미지의 그림을 눌러 선택한 뒤 자리표시를 눌러 입력한다. 칸에 커서가 있으면 그 이미지의 토글이 숨어서 「AI 활용 설정」을 먼저 켠다
- 스티커 (D63): 매핑은 `sticker_map.json` 의 `{"pack", "item"}`(팩 탭 이름표 · 스티커 이름표 `<팩>-<순번>`, `style_packs/_template/README.md`). 감정에 여럿이면 무작위로 하나. 글을 쓰기 전에 패널을 열어 팩 탭이 그려질 때까지 기다린 뒤 이름표가 정확히 하나인지 세고 닫는다 — 매핑 없는 감정 · 패널에 없는 스티커는 그 스티커만 뺀다(`skip`, 다른 블록 번호는 그대로)
- 팩 탭 줄은 「이전」 · 「다음」으로 넘기는 줄이다 — 패널 폭보다 탭이 많고, 오른쪽 탭을 누르면 줄이 넘어가 왼쪽 탭이 줄 밖(제목 칸 위)으로 밀려 눌리지 않는다(P13). 미리 확인 · 넣기 모두 `Editor.click_pack` 을 지난다: 탭 · 「이전」 · 「다음」의 위치를 한 번에, 두 번 연달아 같을 때(패널이 밀려 들어오거나 줄이 넘어가는 중이 아닐 때) 읽어 탭 가운데가 두 화살표 사이가 될 때까지 넘긴 뒤 누른다. 눌러야 할 화살표가 꺼져 있으면 멈춘다(P14)
- 줄은 스스로도 넘어간다 — 패널을 다시 연 직후 「다음」으로 판정했는데 누를 때 꺼져 있었다(P15). 그래서 판정 → 쉼 → 다시 판정해 같을 때만 누르고, 화살표 · 탭 클릭은 2초(`PACK_TAB_CLICK_TIMEOUT_MS`)만 기다려 눌리지 않으면 다시 판정한다(기본 30초를 기다리지 않음). 넘김 · 다시 판정은 합쳐 `PACK_TAB_MAX_MOVES` 번
- 이미지 · 스티커 가운데 정렬 (D57): 넣으면 앞 문단의 왼쪽 정렬을 따라 들어가 — 글을 다 쓴 뒤 그림마다 골라(`safe_select_image` · `safe_select_sticker`) 도구 막대의 「가운데 정렬」(고른 동안 정확히 1개)을 누르고 `se-section-align-center` 를 기다린다. 본문 문단은 왼쪽 그대로
- 말풍선 인용구 (D137): `style: bubble` 인 인용구도 따옴표로 붙여넣고, 가운데 정렬까지 끝낸 뒤 그 인용구 글자를 눌러(`safe_select_quote`) 모양 도구막대의 「인용구 3」(`safe_set_quote_bubble` — `data-group=propertyToolbar` · `data-value=quotation_bubble` 일 때만)으로 바꾼다. 문서 도구막대의 「인용구 선택」 목록은 열지 않는다(같은 이름표가 하나 더 생김). 대조는 인용구마다 모양 `se-l-default` · `se-l-quotation_bubble`. 빈 「출처 입력」 칸(`se-cite se-is-empty`)은 읽지 않는다 — 말풍선이면 칸이 켜져 자리표시 글자가 보인다(P20)

**저장 순서** (`save.py`)
1. 브라우저 전: `post.json` · 그림 파일 · 모양 검사(블록 순서 + 빈 블록 · 표 칸 수 — 사람이 고친 `post.json` 도 걸러짐) · 하루 상한. 걸리면 크롬을 띄우지 않는다
2. 크롬을 띄운다 — 여러 편이면 한 번. `blog write` 는 글을 다 쓴 뒤 저장할 때만 띄운다 (D102)
3. 글마다 새 탭으로 글쓰기 주소(`https://blog.naver.com/{blog_id}/postwrite?categoryNo=<그 형식의 번호>` — 카테고리가 임시저장에 남는다(P19 · D137), 첫 이동이 `net::ERR_ABORTED` 면 한 번 더)에 들어가 판별한다
   - 로그인 화면(최종 호스트 `nid.naver.com`) · 글쓰기 화면이 아닌 모르는 화면 → `auth`, **아무 입력 없이 전체 중단**. 캡차 · 보안 확인은 재현하지 못해 모르는 화면도 멈추는 쪽으로 둔다
   - 이어쓰기 팝업 → 누구의 보관이든 「취소」 → 팝업이 사라진 뒤 2초 → 새 탭으로 다시 (D118). 보관은 계정에 남아 사람이 어느 브라우저에서 글을 열었다 닫아도 뜬다(P16). 팝업 시각이 이 프로그램의 앞선 저장 시도 동안(`saves` 의 시작 분 ~ 끝 + 2분, 끝을 못 적었으면 시작 + 30분, 지금 시도는 뺌)이면 「앞선 저장 시도」로, 아니면 「사람이 남긴 보관 — 저장하지 않은 수정이 있었다면 사라졌습니다」로 알린다
4. 스티커 미리 확인 → 동작 계획 → 쓰기. 동작 사이는 설정 범위의 무작위 대기, 그 밖은 화면 신호(컴포넌트 수 · 그림 업로드 주소 · 토글 표시)를 기다린다. 스티커를 넣은 뒤 2초는 P12 에서 시험한 간격
5. 대조 — 마지막 붙여넣기가 늦게 그려져 맞을 때까지 최대 10초 다시 읽는다. 편집 화면을 나눠 찍는다. 대조가 맞으면 **발행 창**(D137): 좁은 가드 `safe_open_publish_layer` 로 열고 → 카테고리 이름이 설정 `[blog.categories]` 와 같은지 → 태그 칸 `focus()` 뒤 태그마다 글자 + Enter → 붙은 태그가 패키지 태그와 정확히 같은지 → Escape → 닫혔는지(태그 칸이 안 보이고 「발행」 1개). 다르거나 안 닫히면 저장하지 않는다. 카테고리 · 태그는 `compare.json` 에. `--confirm` 이면 사람 확인(D105). 누르기 직전 발행 창이 닫혔는지 · 로그인 쿠키 이름(`NID_AUT` · `NID_SES`, 값은 읽지 않음) · 주소 · 대조를 다시 본다
6. 누른 시각을 커밋하고(D103) 「저장」 → 주소가 글쓰기 화면이 아니면 [경고] 「발행됐을 수 있음」으로 전체 멈춤(auth, D137 — 되돌리기는 사람) → 확인: 「임시저장된 글 보기, N개」의 N 이 1 늘고, 목록에 누른 그 분이나 다음 분의 `<제목> <날짜 시각>` 항목 → 스크린샷 → 목록 닫기(「팝업닫기」) → 탭 닫기. 저장한 글을 불러와 다시 대조하지 않는다 — 불러온 탭을 닫으면 다음 진입에 이어쓰기 팝업이 뜬다 (D104)
- 브라우저에서 무엇이든 실패하면 남은 글을 멈춘다 (D109) — 실패한 탭을 두고 다음 글로 넘어가는 흐름은 시험하지 않았고, 실패 뒤 이어쓰기 팝업이 뜨는지도 경우마다 달랐다(P12). 남은 글은 알림의 `blog save --post-dir` 로 저장한다
- 「취소」 뒤에도 이어쓰기 팝업이 남아 멈추면 결과에 `blocks_next_run` 을 단다 — 사람이 정리하기 전에는 다음 실행도 같은 자리에서 멈춰, 알림이 「조치 필요」로 띄운다
- 확인창(dialog)은 문구만 남기고 닫는다(수락하지 않음)
- 결과는 `<글 폴더>/save/<시각>/` (§6.2), 시도 기록은 `saves` (§6.1)

**클릭 가드**
- 모든 클릭은 `safe_click()`(이름표로 찾는 버튼 · 링크) · `safe_click_text()`(제목 · 본문 같은 글 영역에 커서를 둘 때)를 지난다. `safe_click_text` 는 찾은 글자가 버튼 · 링크 안이면 막는다 — 버튼은 이름표 검사를 거쳐야 하므로
- 클릭 대상의 텍스트·`aria-label`·`title` 을 읽어 설정의 금지 패턴(기본: `발행|공개|게시|등록|삭제`)에 걸리면 `PublishGuardError` — 단, 허용 목록(기본: `임시저장`)에 정확히 맞으면 통과
  - `삭제` 는 기존 글이 있는 블로그(D07)의 글 · 임시저장 글을 지우는 되돌릴 수 없는 동작이라 막는다 (2026-11-17 확정). 에디터 블록 삭제가 필요해지면 허용 목록으로 연다
- 읽지 못하면 **막는다**
- 대상은 이름표(보이는 텍스트 · `aria-label`)로 찾고, 걸린 요소가 **정확히 1개**일 때만 누른다. 0개 · 2개 이상이면 누르지 않고 멈춘다
- 이름표가 없는 두 가지는 좁은 가드로만 누른다 — `safe_toggle_ai_mark`: 이미지 컴포넌트 정확히 1개 안에서 묶음 글자가 정확히 「AI 활용 설정」(화면에 숨어 있어 DOM 글자로 읽음)이고 묶음 안 버튼이 그 토글 하나일 때. `safe_select_image` · `safe_select_sticker`: 그 컴포넌트의 그림 하나가 버튼 · 링크 밖일 때. 같은 컴포넌트의 「사진 삭제」 · 「대표」는 이 가드들로 눌리지 않는다
- **발행 창 열기는 금지 패턴 「발행」의 유일한 예외** (D137) — `safe_open_publish_layer`: 창이 닫혀 있고(태그 칸 `#tag-input` 이 안 보임) · 보이는 「발행」 버튼이 정확히 1개이고 · 그 버튼이 창 본체(태그 칸에서 위로 올라가며 처음 「발행」까지 품는 묶음) 밖일 때만 누르고, 누른 뒤 태그 칸과 「발행」 2개(머리줄 · 창 안 최종)가 0.5초 쉼을 두고 두 번 맞지 않으면 멈춘다. 여는 버튼과 최종 버튼은 둘 다 글자 「발행」이라 이름표만으로 가를 수 없다(P19). `safe_click(「발행」)` 은 언제나 막힌다. 창 안에서는 누르지 않고 키보드(태그 글자 + Enter · Escape)만 쓴다
- 임시저장은 누르기 «전»에 에디터의 제목 · 본문 줄 · 컴포넌트 수 · 빈 문단 수 · 이미지마다 사진 설명 · AI 표시 · 대표 · 이미지와 스티커의 가운데 정렬을 동작 계획의 대조 기준과 맞추고, 다르면 누르지 않는다 — 누른 뒤의 확인은 이미 저장된 뒤라 방어가 아니다
- 테스트(`tests/test_guard.py`): 헤드리스 시스템 크롬(임시 프로필)에 띄운 가짜 HTML 에서 실제 가드를 돌린다 — 막히는 것이 Playwright 가 실제 DOM 에서 이름을 계산하는 방식에 달려 있어서

**속도와 상한**: 동작 사이 무작위 대기(설정 `[browser]`), 하루 임시저장 상한(설정 `[publisher] daily_save_limit`, `saves` 의 누른 시각으로 KST 날짜마다 셈).

### 7.7 style — 스타일 추출·분석

- `blog style extract --name <팩> (--blog-id <ID> --count <N> | --urls <파일>) [--screenshot]` (`style/extract.py`, D52 · D54)
  - **빈 임시 프로필(로그인 없음)의 일반 크롬**, 화면 390 × 844. 아무것도 누르지 않는다 — 블로그가 아닌 호스트(로그인 · 보안 확인 등)로 넘어가면 남은 글을 읽지 않고 멈추고 마지막 화면을 실행 폴더에 남긴다
  - 글 목록은 RSS `https://rss.blog.naver.com/<ID>.xml`(최근 50편까지, P13)의 최근 N편, 글은 모바일 주소 `https://m.blog.naver.com/<ID>/<글번호>`
  - 본문은 `.se-main-container` 가 정확히 1개일 때만 읽고(아니면 사유를 남기고 건너뜀) 직속 `.se-component` 를 순서대로. 종류는 클래스(`COMPONENT_TYPES`), 모르는 것은 `other` 와 원래 클래스. 줄은 `p.se-text-paragraph`, 빈 줄은 `\u200b` 뿐인 줄, 줄마다 390px 에서 접힌 줄 수. 스티커는 `a.__se_sticker_link` 의 `data-linkdata` → `<packCode>-<seq>`(에디터 이름표 꼴, P13)
  - 결과: `style_packs/<팩>/samples/<글번호>.json` + 본문 원문 `<글번호>.html`(+ `--screenshot` 이면 `.png`). **git 제외**. 이미 있는 글은 다시 방문하지 않는다. 글 사이 대기는 설정 `[style] extract_wait_seconds_min ~ max`. 실행 기록은 `runs`(STYLE_EXTRACT) · `run.jsonl`
- `blog style analyze --name <팩>` → `profile.json`(커밋 — 숫자 · 어미 형태 · 스티커 식별자만) · `samples/sticker_contexts.json`(스티커 앞뒤 줄 원문, git 제외) (`style/analyze.py`)
  - 본문은 글 블록(`se-text`)의 글자 줄, 블록은 빈 줄 사이의 줄 묶음(우리 `paragraph` 블록에 해당). 끝말(kiwi 의 문장 끝 종결어미), 문장 · 줄 · 블록 길이, 390px 화면 줄 수, ㅋㅋ · ㅎㅎ · ㅠㅠ · 이모지 · `~` · `!`(1,000자당), 줄바꿈 밀도, 스티커 수 · 위치(컴포넌트 순서 앞 20% 도입 · 뒤 20% 마무리) · 팩 · 많이 쓴 스티커. 정의는 `profile.json` 의 `definitions`
- `blog style stickers --name <팩>` — 전용 프로필로 글쓰기 화면에 들어가 매핑한 스티커가 내 패널에 정확히 하나씩 있는지(`Editor.check_stickers`, 임시저장과 같은 길)와 내 팩 목록 · 팩마다 패널 화면. 글은 쓰지 않는다 (`style/stickers.py`)
- 사람 + Claude Code 가 `profile.json` 과 샘플을 보고 `tone.md`, `sticker_map.json` 을 작성 (`style_packs/_template/README.md`). 내 패널에 없는 팩(OGQ 마켓 스티커 등)은 매핑하지 않는다 — 원본에서는 스티커의 위치 · 빈도 · 감정만 가져온다
- 참고 샘플은 작성 검사의 「참고 샘플 겹침」이 대조한다 (§7.3, D55)
- 파이프라인이 읽는 것: `style_packs/<tone 팩>/tone.md`, `sticker_map.json`, `style_packs/<format 팩>/formats/<형식>.md`, `style_packs/<format 팩>/formats/variations.toml`

### 7.8 notify — 텔레그램

| 파일 | 맡는 일 |
| --- | --- |
| `telegram.py` | Bot API `sendMessage` 를 httpx 로 직접 — 보내기 전에 비밀값을 가리고(§10), 상한에 맞춰 나눈다 |
| `quiet.py` | 그 시각이 무음인지 · 날의 종류(평일 · 토 · 일 · 공휴일 이름) |
| `message.py` | 실행 요약 · 시작 거부 · 예외 종료 문구 (값을 받아 글자만 만든다) |

- 조용한 시간이면 `disable_notification: true` (D81, 대기열 없음)
  - 평일은 `weekday_quiet`, 토 · 일 · 공휴일(`holidays` 패키지, `holidays_country`)은 `weekend_quiet`. 구간은 시작 포함 · 끝 제외, 날짜 · 시각은 KST. 자정을 넘는 구간은 설정이 거부한다
- 보내는 쪽: `[notify] enabled = false` 면 없음. 켰는데 `.env` 에 토큰 · chat id 가 없으면 `blog run` 사전 점검이 시작을 거부한다
- 상한: 「Text of the message to be sent, 1-4096 characters after entities parsing」(Bot API sendMessage) — `parse_mode` 없이 보내고, 글자는 UTF-16 단위로 센다. 넘으면 줄 단위로 나누고 「(n/전체)」 줄을 붙인다(한 줄이 넘으면 그 줄을 자름)
- 재시도: 연결 오류 · 5xx 는 5초 뒤, 429 는 `parameters.retry_after`(최대 60초) 뒤 한 번 더. 그 밖의 거절(401 등)은 다시 보내지 않고 `.env` 를 확인하라고 알린다. 예외 문구에 주소(토큰)가 들어가지 않게 이름만 싣는다
- 메시지 종류
  - **실행 요약** — 폰에서 읽게 묶음마다 이름 줄을 두고 값은 한 줄에 하나, 묶음 사이는 빈 줄 (D116)
    - 머리 두 줄: 날짜 · 수동/예약 / 임시저장 수 / 목표 편수. 바로 아래 [긴급](수집 키 · API 인증 실패, Claude 인증, 저장의 auth — 로그인 화면 · 모르는 화면 · 가드) · [조치 필요](「취소」 뒤에도 남아 다음 실행을 막는 이어쓰기 팝업) · [한도] · [수집 실패] · [저장 안 됨](브라우저 문제) · [경고](켜져 있던 전용 크롬을 닫고 저장함, D119)
    - 글 묶음: 제목 줄, 「카테고리: <`[blog.categories]` 의 이름> · 키워드: …」, 재작성 횟수(있을 때), 「상태: …」와 저장 못 한 글의 `blog save --post-dir` 줄, 「재작성에 넘긴 검토 M건」(개수만, 회차를 합친 수, 있을 때 — D120 · D131), 사람이 볼 것
    - 쓰지 못한 키워드 · [선정] 응답 문제(있을 때), 「수집」 묶음, 「사용량」 묶음(비용 합계 — API 가격 환산 · 구독 청구액 아님, 호출 수), 「한도 사용률」 묶음(계정 전체 · 이 실행 처음 → 끝 — 5시간, 7일), 실패 갈래 · 백업 · 경고(있을 때), 「실행 폴더」
  - 사람이 볼 것 (D110 · D131): 검토 항목은 사람에게 가지 않는다. `[가독성]` 은 개수만, 그 밖 알림(AI 검증 실패 경고 · 응답 문제)과 저장 알림(스티커 뺌 · 이어쓰기 보관 「취소」 — 사람의 보관이면 수정이 사라졌을 수 있다는 말까지, D118)은 전문. 가독성 · 검토 항목의 전문은 글 폴더의 `gate.json`
  - 임시저장 사유 · 브라우저 오류는 첫 줄만(여러 줄이면 「… (전문은 run.jsonl)」) — Playwright 오류는 호출 로그가 붙어 여러 줄이다 (D115)
  - **시작 거부** — 예약 실행만(수동은 화면에 나옴)
  - **예외 종료** — [긴급] · 오류 · `run.jsonl` 위치
  - 모니터링 경고 — 11
- `blog notify test`: 시험 한 통을 지금 시각의 무음 판정대로 보내고, 무음인지와 그 까닭을 출력한다

### 7.9 run · CLI · 스케줄

**`blog run`** (`run.py`)
1. 사전 점검 — 하나라도 걸리면 실행 기록 없이 거부(예약 실행이면 거부를 알림): 알림을 켰는데 텔레그램 값 없음, 과금 가드, Claude 키 파일(존재 · 비어 있지 않음 · 권한 600 — `doctor` 와 같은 검사), 예약 실행인데 `daily_drafts = 0`(`--count` 가 있어도), 쓸 편수 0
2. 동시 실행 잠금 `~/.blog-auto/run.lock` (`fcntl.flock`, `lock.py`) — `run` · `collect` · `write` · `save` 가 같은 파일을 잡고, 잡혀 있으면 기다리지 않고 거부한다(D114). 잠금 파일은 지우지 않는다(지우면 다른 프로세스가 새 파일을 잠가 둘이 같이 돈다)
3. `runs` 에 시작 기록(`COMMAND=RUN`) — 끝 기록이 없으면 중단된 실행
4. 주 1회 백업 — 오늘이 `backup_weekday` 이고 그날 백업 파일(`data/backups/blog-<YYYYMMDD>-*.db`, 수동 `blog db backup` 포함)이 없으면. 실패하면 경고하고 계속
5. 모니터링 → 실효 편수는 11 — 지금은 편수 그대로(`--count` 또는 `daily_drafts`)
6. 수집 — 키가 없거나 API 인증이 실패하거나 모르는 예외로 멈춰도 최근 `select_candidate_days` 일의 이전 후보로 이어서 쓴다(D112). 키 · 인증은 [긴급]
7. 선정 → 글마다 리서치 · 작성 · 검사 · 이미지 · 조립 → 다 쓴 뒤 한 번에 임시저장 (D102)
8. 요약 알림 → 끝 기록. 알림을 못 보내도 종료 코드는 그대로 두고 까닭을 요약(`notify_error`) · 화면에 남긴다
- 모르는 예외로 죽으면 [긴급] 알림 → 끝 기록(종료 코드 1 · 오류) → 예외를 다시 던진다. 알림 문구를 만들다 죽어도 끝 기록은 남는다
- 종료 코드 0 은 수집이 오류 없이 끝나고 모든 글이 SAVED(`--no-save` 면 DRAFTED)일 때만

**CLI**

| 명령 | 내용 |
| --- | --- |
| `blog run [--count N] [--no-save] [--trigger manual\|schedule]` | 전체 실행 — 편수는 `--count`, 없으면 `daily_drafts`. launchd 는 `--trigger schedule` 로 부른다 |
| `blog collect` | 수집만 |
| `blog trends [--topic T] [--days D] [--status S] [--limit N]` | 쌓인 트렌드 조회 |
| `blog write --keyword K [--format F] [--tone T] [--no-save]` | 지정 키워드로 글 생성 — 선정 단계가 그 키워드 하나로 형식 · 검색 의도를 정함(D99). 다 쓴 뒤 DRAFTED 글을 한 번에 임시저장(D102, `--no-save` 면 안 함). 결과 · 검토 항목 · 단계별 사용량(비용 · 시간 · 사용률) · 저장 결과를 보여 줌. 종료 코드 0 은 모든 글이 SAVED(또는 `--no-save` 로 DRAFTED)일 때만 |
| `blog write --pick N [--tone T] [--no-save]` | 수집된 후보(주제마다 상위)에서 선정 단계가 N편을 골라 생성 |
| `blog rewrite --post-dir PATH [--tone T] [--no-save] [--keep-draft]` | 글 폴더에 남은 선정 · 리서치로 작성부터 다시 하고 임시저장(`writer/rewrite.py`). `--keep-draft` 면 작성도 저장된 원고로 두고 검증 · 검토 재작성만(D131) — 선정 · 리서치는 호출하지 않아 사용량을 아낀다(D108). 원래 글은 최근 글 대조(유사도 · 피할 제목)에서 뺀다. `research.json` 이 없는 글 폴더는 거부. 결과는 새 실행 폴더 |
| `blog save --post-dir PATH [--confirm]` | 글 패키지 하나를 임시저장 — `runs/` 밖의 패키지도 되고(posts 는 건드리지 않음), 이미 SAVED 면 목록에 하나 더 생긴다고 알림. `--confirm` 이면 누르기 직전 대조 요약 · 화면 폴더를 보이고 터미널에서 `y` 를 받아야 누름(D105) |
| `blog chrome login` | 전용 프로필로 크롬 열기 (사람이 로그인) |
| `blog style extract / analyze / stickers` | 7.7 — 남의 글 추출(임시 프로필) · 수치 분석 · 내 스티커 패널 확인 |
| `blog monitor` | 노출 확인만 |
| `blog notify test` | 알림 시험 한 통 — 지금 무음인지와 그 까닭(날의 종류 · 구간)을 출력 |
| `blog schedule install / status / remove` | launchd 등록 · 확인 · 해제 (아래). 상태에 문제가 있으면 종료 코드 1 |
| `blog db backup [--out PATH]` / `blog db export --table T --format csv\|json` | 백업·내보내기 — 마이그레이션 없이 연다, 없는 DB 는 만들지 않는다 |
| `blog usage [--all]` | 지금 계정(`--all` 이면 저장된 계정마다)의 5시간 · 7일 사용률 · 다시 차는 시각 · 상태 — 격리 점검과 같은 짧은 실제 호출 1번(`probe_isolation`). 호출이 거부돼도 사용률은 온다. 사용률을 못 받으면 종료 코드 1 (D129) |
| `blog account list` / `blog account use NAME` | 저장된 계정 · 지금 계정 / 키 파일을 그 계정 토큰의 링크로 바꾸고(임시 링크 → 한 번에 바꿈, 실행 잠금을 잡는다) 바로 사용률을 잰다 — `agent/accounts.py` (D130) |
| `blog doctor` | 환경 점검 — API 키 부재, 설정, `.env` 권한 600, 저장소 밖 폴더 권한 700, 키 파일(존재·비어 있지 않음·권한 600. 내용은 읽지 않는다), 크롬 경로, `claude` 실행 파일·버전. Claude 인증·격리 (§4.3 — 짧은 실제 호출 1번). 하나라도 정상이 아니면 종료 코드 1 |

**스케줄 (launchd, `schedule.py`)**
- `blog schedule install` 이 설정의 시각(`schedule_time`, 00:30 — D113)으로 plist 를 만들어 **내용을 보이고 터미널에서 `y` 를 받아야** 쓰고 등록한다(입력 없음 · 그 밖은 하지 않음)
  - 실행: `/usr/bin/caffeinate -i <repo>/.venv/bin/blog run --trigger schedule`, `StartCalendarInterval` 의 시 · 분, `WorkingDirectory` 는 저장소. `RunAtLoad` 를 두지 않아 등록만으로는 돌지 않는다
  - `EnvironmentVariables` 는 `PATH` · `LANG` · `TZ` 만. **토큰은 plist 에 넣지 않는다** (실행 시 키 파일에서 읽음)
  - `PATH` 맨 앞은 등록할 때 셸의 PATH 에서 찾은 claude 설치 폴더(링크를 따라가지 않음 — 버전 폴더를 가리키는 링크라 업데이트 뒤에도 같은 자리), 그 뒤 `/usr/bin:/bin`. 시스템 경로만이면 claude 를 찾지 못한다 (`docs/POC.md` P4)
  - 표준출력 · 에러: `~/Library/Logs/blog-auto/run.out.log` · `run.err.log` — launchd 는 폴더를 만들지 않아 install 이 만든다
  - 순서: plist 쓰기 → `plutil -lint` → (로드돼 있으면 bootout 하고 사라질 때까지 기다림 — 내리는 중에 다시 등록하면 「Bootstrap failed: 5」) → `enable` → `bootstrap`
- 해제(`remove`)는 `launchctl bootout` **과** `launchctl disable` 둘 다 (하나만 하면 재부팅 후 되살아나거나 반쯤 꺼진 상태가 됨) + plist 삭제. 다시 설치하면 install 이 `enable` 부터 한다
- 상태는 `launchctl print`(지금 로드됨 — 바깥 칸의 state · runs · last exit code)와 `print-disabled`(재부팅 후)로 따로 보고, plist 의 시각이 설정과 다르면 다시 install 하라고 알린다
- 잠든 사이 놓친 실행은 launchd 가 깨어날 때 돌린다(`man launchd.plist` — 여러 번 놓쳐도 한 번). 늦은 시작을 막지 않는다 — 알림 머리줄의 시각으로 보인다(D83 · 이 맥은 `pmset` 의 `sleep 0`)

### 7.10 monitor — 노출 모니터링

- 발행된 글 찾기: 블로그 RSS(`https://rss.blog.naver.com/<블로그 ID>.xml`, 최근 50편 — P13)를 읽어 `posts` 와 제목으로 맞춰 `PUBLISHED_URL/AT` 기록
- 발행 후 `min_age_days`(기본 2)일 ~ `max_age_days`(기본 14)일인 글: 검색 API(블로그)로 제목·키워드 검색 → 내 글 링크가 상위 N 안에 있는지 → `exposure_checks`
- **실효 편수 = 설정 편수 − 감속**: 최근 `window_days` 동안 확인 글이 `min_samples` 이상이고 누락 비율이 `missing_ratio` 이상이면 1편씩 감속 (최소 1). 저장하지 않고 매 실행 계산
- 감속이 걸리거나 풀리면 알림

## 8. 글 패키지 모델

모델의 정본은 `src/blog_auto/models.py` 다 — `--json-schema` 에 넘기는 스키마도 거기서 만든다. 손으로 따로 쓰지 않는다. 여기에는 코드만 봐서는 알 수 없는 계약만 둔다.

| 모델 | 쓰는 곳 | 계약 |
| --- | --- | --- |
| `SelectResult` | 선정 응답 | 후보 id 로 돌려받는다(D95). 제외 사유는 코드(`policy` · `recent_duplicate` · `similar_to_selected` · `hard_to_verify`) + 짧은 메모 |
| `Research` (`Source` · `Fact`) | 리서치 응답 | `Fact.as_of` 는 그 정보의 기준일 — 바뀌는 정보는 필수(프롬프트). `conflicts` 의 숫자는 바로잡는 문장에 쓸 수 있고 `unverified` 는 본문에 넣지 않는 것이 기본(D38) |
| `Block` 9종 · `PostDraft` | 작성 · 재작성 응답 | 블록은 **판별 유니온이 아니라 일반 유니온(anyOf)** — `Field(discriminator=)` 는 스키마에 discriminator 키워드를 넣어 CLI 가 「strict mode: unknown keyword」로 거부한다(`[실측] 2026-11-18` P11). `PostDraft` 에는 출처 목록이 없다 — 블록의 `source_ids` 가 리서치 출처 id 를 가리킨다(D39). 블록마다 `text_lines()` 가 독자가 읽는 글자(표 칸 · 캡션 포함)를 주고 검사들이 이것을 본다. 문단의 `emphasis`(강조 조각, D125)는 응답 스키마에서 필수이고, 칸이 없는 옛 문단은 빈 강조로 읽는다 |
| `FactCheck` (`Finding` · `NumberReview`) | 검증 응답 | `block_index` 는 넘겨 준 번호, 제목 · 요약 · 태그면 -1. `number_reviews` 는 넘겨 준 숫자 id 마다 `unsupported` · `idiom` · `structure` — 스크립트는 뒤 둘만 통과로 받는다(D38). 판정은 `verdict` 가 아니라 `must_fix` 개수로 한다 |
| `Illustration` | 일러스트 응답 | `alt` 가 일러스트 블록의 대체 텍스트를 대신한다 |
| `PostPackage` | 조립 결과 · 임시저장 입력 | `PostDraft` + 블록이 가리킨 출처 · 키워드 · 형식 · 검색 의도 · 말투 · 구성 변주 · `images`(블록 번호 → PNG, 제목 카드는 `title_card`) · 만든 시각. 썸네일 문구(`thumbnail_lines`)가 생기기 전의 패키지는 빈 목록으로 읽는다 — 대표 이미지는 이미 그려져 있다 |

## 9. 실패 처리

| 갈래 | 판별 (초기 패턴, 실측하며 추가) | 대응 |
| --- | --- | --- |
| `limit` | `hit your session limit`, `usage limit`, `weekly limit` | 남은 글 중단, 요약 알림. 재시도 안 함 |
| `auth` | `invalid auth token`, `oauth token has expired`, 네이버 로그인 화면·캡차·보안 확인 감지 | **전체 중단** + 긴급 알림 |
| `budget` | `error_max_budget_usd` | 그 글 실패. 재시도 안 함 (같은 결과) |
| `quality` | 게이트 실패 | 재작성(`max_rewrites`) → AI 마무리(`finalize_max_rounds`, §7.2) → 그래도 자동 검사에 걸리면 그 글 건너뜀. 리서치 검사 실패는 리서치 재실행(`max_research_reruns`) 뒤 |
| `other` | 그 외 전부 (네트워크, 파싱, 타임아웃, 모르는 실패) | 설정 횟수까지 재시도 → 그 글 건너뜀 |

- 모르는 실패는 `other` 로 떨어뜨리고 원문을 남긴다. 새 패턴은 실측 원문을 보고 추가한다
- `PublishGuardError` 는 `auth` 와 같이 취급한다 (전체 중단 + 긴급 알림)
- `blog run` 의 수집 실패는 위 갈래와 따로 — 키 없음 · API 인증 실패([긴급]) · 모르는 예외([수집 실패]) 모두 이전 후보로 이어서 쓴다 (D112, §7.9). `auth` 의 전체 중단은 Claude 토큰 · 네이버 로그인(브라우저) 기준이다

임시저장의 실패 (`publisher/save.py`) — 브라우저에서 실패하면 남은 글은 시작하지 않는다(NOT_STARTED, D109):

| 상황 | 갈래 | 글 상태 |
| --- | --- | --- |
| 모양 검사 · 그림 파일 (브라우저 전) | quality / other | 그대로 — 그 글만 빼고 나머지는 저장 |
| 로그인 화면 · 모르는 화면 · 누르기 직전 로그인 쿠키 없음 · 가드 발동 | auth | 입력 전이면 그대로, 입력 뒤면 SAVE_FAILED |
| 「취소」 뒤에도 남는 이어쓰기 팝업 — 다음 실행도 막아 알림의 「조치 필요」 (누구의 보관이든 「취소」는 한다, D118) | other | 그대로 |
| 하루 상한 | limit | 그대로 |
| 대조 불일치 · 입력 중 오류 · 누른 뒤 확인 실패 · 모르는 예외 | other | SAVE_FAILED (이미 SAVED 면 그대로) |
| `--confirm` 에서 거절 | — | 그대로 |
| 크롬을 띄우거나 닫지 못함 — 사람이 켜 둔 전용 크롬을 끄지 못한 예약 실행 포함(D119) | other | 그대로 |

## 10. 안전·보안

- `CLAUDE.md` 의 절대 규칙 표가 기준이다
- 로그·알림·실행 폴더에 토큰·API 키가 들어가지 않게 마스킹 함수 하나(`masking.py`)를 공용으로 쓴다. 테스트로 고정한다
- `.gitignore`: `.env`, `data/`, `runs/`, `style_packs/*/samples/`, `.venv/`

## 11. PoC 로 정할 것

| 항목 | 문서 위치 |
| --- | --- |
| ego lite 채택 여부 | D62 |
