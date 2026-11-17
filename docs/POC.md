# PoC — 항목과 결과

PoC 코드는 `poc/` 폴더에 둔다 (운영 코드와 분리). 쓸 만한 것은 운영 단계에서 `src/` 로 옮겨 다시 쓴다.
결과는 이 문서의 표에 직접 기록하고, 결정이 나면 `DECISIONS.md` 의 해당 줄 상태를 고친다.

| ID | 항목 | 단계 | 관련 결정 |
| --- | --- | --- | --- |
| P1 | 에이전트 격리·인증 | 02 | D21 |
| P2 | 시스템 프롬프트 append vs replace | 02 | D27 |
| P3 | JSON 스키마 응답·사용량 기록 | 02 | D23 |
| P4 | launchd 환경에서 `claude -p` | 02 | D82 |
| P5 | 전용 크롬 + CDP 연결, 자동화 흔적 | 03 | D60 |
| P6 | 에디터 요소별 입력 | 03 | D63, D45 |
| P7 | 임시저장·저장 확인·클릭 가드 | 03 | D64 |
| P8 | 로그인 유지·세션 끊김 감지 | 03 | D64 |
| P9 | ego lite 비교 | 04 | D62 |
| P10 | 이미지 렌더 (표·제목 카드·차트·SVG 일러스트) | 05 | D40, D41 |
| P11 | 1편 E2E 사용량·소요 시간 → 하루 편수 | 05 | D84 |

---

## P1. 에이전트 격리·인증

**방법**
- `CLAUDE_CONFIG_DIR=~/.blog-auto/claude-home`, `CLAUDE_CODE_OAUTH_TOKEN=<키 파일>` 로 `claude auth status` 실행
- `cwd=agent/`, 화이트리스트 환경, `--tools "WebSearch,WebFetch" --strict-mcp-config` 로 `--output-format stream-json --verbose` 한 번 실행 → 첫 `system/init` 이벤트 저장
- 전역 `~/.claude/CLAUDE.md` 에만 있는 지시가 응답에 영향을 주는지 간단히 확인 (예: "받은 지시 중 CLAUDE.md 나 사용자 규칙에서 온 것이 있으면 나열하라")
- **`cwd=agent/` 의 위쪽 폴더에 있는 지시·설정이 실리는지** — `[실측] 2026-11-17` 위쪽에 저장소 `CLAUDE.md`(개발 세션 규칙), 홈 폴더의 `~/.claude/CLAUDE.md` · `~/.claude/settings.json`(훅 등록) 이 있다
  - 저장소 `CLAUDE.md` 는 `CLAUDE_CONFIG_DIR` 격리로 막히지 않는다 (`docs/GLOBAL_INVENTORY.md` 1절 첫 행)
  - 홈의 두 파일은 「위쪽 폴더의 `.claude/`」 꼴이라 격리 폴더와 별개로 실릴 수 있다 (추정). 훅이 실리면 00:00 실행의 `claude -p` 마다 돈다
- claude.ai 계정 쪽에서 들어오는 것(동기화 스킬 · 플러그인 · MCP)도 `system/init` 에서 본다 (`docs/GLOBAL_INVENTORY.md` 3 · 8절)

**성공 기준**: `configDirectory`·`authMethod` 기대값, `system/init` 의 도구가 지정한 것뿐, MCP·플러그인 0, 전역·저장소·홈 폴더의 지시와 훅 흔적 없음 (있으면 막는 방법을 정한다)

`[실측] 2026-11-17` — `poc/agent_p1_isolation.py` · `poc/agent_p1_local_settings.py`. 모델은 `claude-sonnet-5-5` · effort low (격리는 모델과 무관).

| 확인 | 결과 | 메모 |
| --- | --- | --- |
| `configDirectory` | `~/.blog-auto/claude-home` — 기대값과 같음 | `claude auth status --json`. 이 명령은 토큰이 맞는지 검사하지 않는다 — 토큰이 아닌 값에도 `loggedIn: true`, 실제 호출은 `401 Invalid bearer token` |
| `authMethod` | `oauth_token` — 기대값과 같음 | |
| `system/init` 도구 목록 | `StructuredOutput`, `WebFetch`, `WebSearch` | `StructuredOutput` 은 `--json-schema` 가 더하는 도구 |
| MCP 서버 / 플러그인 / 스킬 | MCP 0 · 플러그인 0 · 스킬은 CLI 내장 18개만 | 플러그인은 처음에 `telemetry@builtin` 1개 → `DISABLE_TELEMETRY=1` 뒤 0. 내장 스킬은 Skill 도구가 없어 쓸 수 없고 모델도 0개로 답함 → 그대로 둠. 사용자 스킬은 `claude-home/skills` 만 읽음 — `~/.claude/skills` · claude.ai 동기화 스킬은 안 들어옴 |
| 전역 CLAUDE.md 영향 | **실렸음 → 막음** | 끄기 전 모델이 「# 전역 작업 규칙 (모든 프로젝트 공통)」을 인용. `CLAUDE_CONFIG_DIR` 격리로 막히지 않음. 들어온 길(위쪽 폴더 탐색 / 사용자 메모리 경로 고정)은 가리지 못했으나 `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` 이 둘 다 막음 |
| 저장소 CLAUDE.md 영향 | **실렸음 → 막음** | 끄기 전 「# blog-auto — 프로젝트 규칙」 인용. 같은 변수로 막음 |
| git 상태 · 자동 메모리 | **실렸음 → 막음** | 끄기 전 「# gitStatus」(저장소 git 상태) · 「# auto memory」 인용. `CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS=1` · `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` |
| 홈 `~/.claude/settings.json` 의 훅 실행 여부 | 안 실림 | 읽는 설정 목록에 없음, 「Found 0 total hooks in registry」, 훅 이벤트 0건 |
| 저장소 루트 `.claude/settings.local.json` | 읽힘 → `--setting-sources user,project` 로 막음 | 읽는 목록에 git 루트의 `settings.local.json` 이 있음. 대조 실험(임시 git 저장소, 루트 파일에 `outputStyle` 표식): 플래그 없으면 `Explanatory` 적용, 있으면 `default`. 저장소 루트의 `.claude/settings.json` 은 목록에 없음 |
| 끄기 전후 사용량 | `cache_creation_input_tokens` 36052 → 7653, `total_cost_usd` 0.148272 → 0.032296 | 같은 요청. 끄기 전 원문 파일은 끈 뒤 실행이 덮어써서 남지 않음 — 수치는 실행 출력에서 옮김 |
| Claude Code 버전 | 2.1.280 | `claude-sonnet-5-5` 에 「isn't described by this version's model catalog」 경고, 호출은 정상 |

막는 수단은 공식 문서(code.claude.com env-vars · memory · cli-reference)에서 골랐다. 버린 것: `claudeMdExcludes`(경로 패턴을 적어야 하고 `--settings` 로 되는지 문서에 없음), `--safe-mode`(문제 진단용으로만 소개), `instructionFiles: managed-only`(플러그인 ID 가 CLI 버전마다 바뀜). 결정은 D21 · D28.

## P2. 시스템 프롬프트 append vs replace

**방법**: 같은 리서치 요청을 `--append-system-prompt-file` 과 `--system-prompt-file` 로 각각 2회씩
**성공 기준**: replace 가 구독 인증에서 오류 없이 동작하는지, 출력 품질·토큰 차이

`[실측] 2026-11-17` — `poc/agent_p2_system_prompt.py`. research 단계 설정 그대로(`claude-opus-5-5` · high · WebSearch/WebFetch), 기준금리 현재 수준 · 최근 결정을 묻는 짧은 요청, 방식을 번갈아 2회씩. 사용량은 `modelUsage` 기준(P3 참고).

| 방식 | 동작 | 입력 토큰 (opus) | 출력 품질 메모 |
| --- | --- | --- | --- |
| append #1 | 정상 · 72.0초 · 11턴 · 0.869 USD | 입력 81771 · 캐시 생성 16706 · 캐시 읽기 40801 · 출력 11478 | 검색어 5 · 출처 4(공식 4) · 사실 4 · 미확인 5 |
| replace #1 | 정상 · 64.7초 · 9턴 · 0.896 USD | 108522 · 14417 · 39356 · 9489 | 검색어 4 · 출처 3(공식 3) · 사실 4 · 미확인 6 |
| append #2 | 정상 · 75.3초 · 12턴 · 0.971 USD | 106324 · 13923 · 62243 · 11460 | 검색어 5 · 출처 4(공식 4) · 사실 5 · 미확인 5 |
| replace #2 | 정상 · 70.4초 · 10턴 · 0.791 USD | 83870 · 10701 · 37363 · 9626 | 검색어 4 · 출처 4(공식 4) · 사실 5 · 미확인 4. 출처 URL 1개에 `&amp=` 가 섞임(HTML 이스케이프 잔재) |

- replace 는 구독 인증에서 오류 없이 동작한다. 평균 비용 append 0.920 · replace 0.843 USD — 같은 방식 안의 편차(약 0.1)와 비슷한 크기
- 네 번 모두 같은 사실(연 3.00% · 10월 22일 동결 · 8월 27일 인상 · 다음 회의 11월 26일)을 냈고, 검색 요약에서만 본 것은 `unverified` 로 뺐다
- WebFetch 가 내부에서 `claude-haiku-4-5-20251001` 을 쓴다 — 리서치 1회에 입력 86424 ~ 127659 토큰. `modelUsage` 에만 보인다
- P2 뒤 같은 날 15시대 `blog doctor` 호출이 「You've hit your session limit · resets 4pm (Asia/Seoul)」로 막혔다 (개발 세션 사용과의 몫은 가르지 못함). 리서치 1회가 0.8 ~ 1.0 USD 상당이라는 점은 P11 · D84 의 근거

**결정**: append 유지 (D27)

## P3. JSON 스키마 응답·사용량

**방법**: pydantic 모델 → JSON 스키마 → `--json-schema` 로 1회. `structured_output`·`total_cost_usd`·`usage` 필드 확인. 일부러 `--max-budget-usd` 를 아주 작게 줘서 예산 초과 응답 모양을 저장
**성공 기준**: 모델 검증 통과, 사용량 성분 기록, 예산 초과 응답 원문 확보(실패 분류 패턴용)

`[실측] 2026-11-17` — `poc/agent_p3_schema.py`, 운영 경로 `invoke()`. select 단계 설정(`claude-sonnet-5-5` · 도구 `""`) + 중첩 모델. 응답 원문 2개는 `tests/fixtures/agent/` 에 녹화본으로 둔다.

| 확인 | 결과 |
| --- | --- |
| `structured_output` 존재 | 있음 — 도구 없는 단계에서도, 중첩 모델(`$defs` · `$ref`)도 검증 통과. `result` 에도 같은 JSON 이 글로 온다 |
| `usage` 필드 이름 | `usage`: `input_tokens` · `output_tokens` · `cache_creation_input_tokens` · `cache_read_input_tokens` (+ `output_tokens_details` · `server_tool_use` · `cache_creation` · `service_tier` · `inference_geo` · `iterations` · `speed`). `modelUsage`: 모델별 `inputTokens` · `outputTokens` · `cacheReadInputTokens` · `cacheCreationInputTokens` · `webSearchRequests` · `costUSD` · `contextWindow` · `maxOutputTokens` · `thinkingTokens` · `canonicalModel` · `provider` · `costBasis` |
| 예산 초과 응답의 판별 문자열 | `subtype` `error_max_budget_usd` · `is_error` true · 종료 코드 1 · `errors` 「Reached maximum budget ($0.0001)」 · `terminal_reason` `budget_exhausted` · `structured_output` 없음 |

- **사용량의 기준은 `modelUsage` 다.** 예산 초과 응답은 최상위 `usage` 가 전부 0 이고 실제 양(출력 435 · 비용 0.0062556 USD)은 `modelUsage` · `total_cost_usd` 에만 있다. 최상위 `usage` 는 여러 턴의 합계도 아니다 (P2: opus 출력 11478 인데 `usage.output_tokens` 3498). `invoke()` 는 둘 다 돌려준다
- `claude-sonnet-5-5` 는 `modelUsage.costBasis` 가 `unknown` — CLI 2.1.280 의 모델 목록에 없어 비용이 추정값일 수 있다

## P4. launchd 환경에서 `claude -p`

**방법**: 1회성 테스트 plist(`StartCalendarInterval` 대신 `RunAtLoad`)로 짧은 `claude -p` 를 실행. 토큰은 실행 시 키 파일에서 읽기. 끝나면 테스트 plist 를 `bootout` + 삭제
**성공 기준**: 로그인 셸 환경 없이 성공, 표준출력·에러 로그 확인

`[실측] 2026-11-17` — `poc/agent_p4_launchd.py`(plist 생성 · 등록 · 정리) + `poc/agent_p4_job.py`(launchd 가 부르는 작업, 운영 경로 `invoke()`). plist 는 `poc/out/` 에 두고 `launchctl bootstrap gui/<uid>` → 결과 대기 → `bootout` → plist 삭제.

| 확인 | 결과 |
| --- | --- |
| 실행 성공 | 성공 — 출력 `{"ok": true, "today": "2026-11-17"}`, 0.023768 USD, 에러 로그 비어 있음. 작업 폴더 `/`, launchd 가 준 환경변수 13개(`HOME` `LANG` `LOGNAME` `OSLogRateLimit` `PATH` `SHELL` `SSH_AUTH_SOCK` `TMPDIR` `TZ` `USER` `XPC_FLAGS` `XPC_SERVICE_NAME` `__CF_USER_TEXT_ENCODING`), `ANTHROPIC_API_KEY` 없음 |
| PATH 에 필요한 경로 | claude 설치 폴더 `~/.local/bin` (`claude` 는 버전 폴더를 가리키는 링크). `/usr/bin:/bin` 만이면 `other` 실패 「'claude' 를 PATH 에서 찾지 못했습니다」 — 모델 호출 없음 |

정리 확인: 두 번 모두 `bootout` 뒤 `launchctl print` 종료 코드 113(서비스 없음), plist 삭제됨.

## P5. 전용 크롬 + CDP

**방법**: 4.1 처럼 자동화 옵션 없이 크롬 실행 → `connect_over_cdp` → 네이버 블로그 페이지에서 `navigator.webdriver`, 자동화 표시줄 여부 확인. 비교를 위해 Playwright 기본 `launch()` 결과도 기록
**성공 기준**: CDP 연결 방식에서 `navigator.webdriver === false`, 표시줄 없음

| 방식 | `navigator.webdriver` | 자동화 표시줄 | 메모 |
| --- | --- | --- | --- |
| CDP 연결 | | | |
| 기본 launch (비교용) | | | |

## P6. 에디터 요소별 입력

글쓰기 화면 진입 방법을 먼저 확인한다 (URL, 이어쓰기 팝업, 도움말 팝업).

후보 방식: **A** HTML 클립보드 붙여넣기 / **B** 툴바 클릭 / **C** 키보드 단축키·마크다운식 입력

| 요소 | A | B | C | 채택 | 메모 (셀렉터·주의점) |
| --- | --- | --- | --- | --- | --- |
| 제목 | | | | | |
| 문단·줄바꿈 | | | | | |
| 굵게·색 | | | | | |
| 가운데 정렬 | | | | | |
| 소제목 | | | | | |
| 인용구 | | | | | |
| 구분선 | | | | | |
| 목록 | | | | | |
| 표 (에디터 표) | | | | | |
| 이미지 업로드 | | | | | |
| 스티커 | | | | | |
| 링크 | | | | | |

**표 결정 (D45)**: 에디터 표 / 이미지 →
**스티커 (D63)**: 고르는 방법(팩·순번), 실패 시 대체(생략/텍스트 이모티콘) →

## P7. 임시저장·확인·클릭 가드

**방법**: P6 결과로 테스트 글 1편 작성 → 임시저장 → 저장 확인 방법 확정 → 스크린샷. 클릭 가드 단위 테스트 (가짜 HTML)
**성공 기준**: 저장 확인 가능, 발행 계열 버튼 클릭이 가드에 막힘

| 확인 | 결과 |
| --- | --- |
| 임시저장 확인 방법 | |
| 발행 버튼 텍스트·속성 (가드 패턴 근거) | |
| 가드 테스트 통과 | |

## P8. 로그인 유지·세션 끊김 감지

**방법**: 크롬 재시작 후 로그인 유지 확인. 로그아웃 상태에서 실행했을 때 로그인 화면을 감지해 `auth` 로 멈추는지
**성공 기준**: 끊김을 감지해 아무 입력 없이 중단

| 확인 | 결과 |
| --- | --- |
| 재시작 후 로그인 유지 | |
| 로그인 화면 판별 기준 | |

## P9. ego lite 비교 (선택)

**방법**: P7 과 같은 테스트 글을 ego lite + Claude Code 로 임시저장. 3회 반복
**성공 기준**: 아래 표로 비교해 D62 결정

| 기준 | Playwright(CDP) | ego lite |
| --- | --- | --- |
| 성공 횟수 / 3 | | |
| 서식 유지 | | |
| 1회 소요 시간 | | |
| 1회 Claude 사용량 | | |
| 결과 편차 | | |
| 무인 실행 가능 여부 | | |

## P10. 이미지 렌더

**방법**: 표 HTML·제목 카드 HTML → 전용 크롬 스크린샷 PNG / matplotlib 차트(번들 폰트) / `claude -p` 로 SVG 일러스트 3개 → PNG
**성공 기준**: 한글 폰트 정상, 크기 적정, SVG 품질이 정보성 글에 쓸 만한지 (사람 판단)

| 종류 | 결과 | 메모 |
| --- | --- | --- |
| 표 이미지 | | |
| 제목 카드 | | |
| 차트 | | |
| SVG 일러스트 (3개) | | |

## P11. 1편 E2E 사용량 → 하루 편수

**방법**: 키워드 1개로 리서치 → 작성 → (필요 시 재작성) → 일러스트 1개 → 조립 → 임시저장을 수동 실행. 단계별 토큰·비용·시간 기록. 사람이 실행 전후 Claude 사용량 화면의 수치를 기록 (프로그램으로는 남은 한도를 읽을 수 없다)
**결정 근거**: 1편당 사용량 × 편수 가 평소 개인 사용과 겹치지 않는 범위

| 단계 | 모델·effort | 입력/출력 토큰 | 비용(추정) | 시간 |
| --- | --- | --- | --- | --- |
| 리서치 | | | | |
| 작성 | | | | |
| 재작성 | | | | |
| 일러스트 | | | | |
| 합계 | | | | |

| 확인 | 값 |
| --- | --- |
| 실행 전 사용량 표시 | |
| 실행 후 사용량 표시 | |
| **하루 편수 결정** | |
