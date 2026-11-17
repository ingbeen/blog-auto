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

`[실측] 2026-11-17` — `poc/editor_p5_cdp.py`. Google Chrome 157.0.8103.79 · playwright 1.65.2. CDP 는 전용 프로필(로그인됨)로 내 블로그 홈에서, 비교용 `launch(channel="chrome")` 은 Playwright 가 만드는 임시 프로필로 `about:blank` 에서 쟀다 — `navigator.webdriver` 는 페이지와 무관해 자동화 표시가 붙은 브라우저로 네이버에 들어가지 않았다. 표시줄은 페이지 밖의 크롬 화면이라 두 창을 띄운 채 사람이 눈으로 확인했다.

| 방식 | `navigator.webdriver` | 자동화 표시줄 | 메모 |
| --- | --- | --- | --- |
| CDP 연결 | `false` | 없음 | 명령줄(`chrome://version`)은 실행 파일 · `--user-data-dir` · `--no-first-run` · `--remote-debugging-port=9222` 와 크롬이 붙이는 `--flag-switches-begin --flag-switches-end` 뿐. 포트는 `127.0.0.1:9222` 에만 열림(`lsof`) |
| 기본 launch (비교용) | `true` | 없음 | Playwright 1.65.2 는 `--enable-automation` 을 붙이지 않고 `--disable-infobars` 를 붙인다 — 그래서 표시줄로는 두 방식이 갈리지 않는다. 그 밖에 `--no-sandbox` · `--use-mock-keychain` · `--password-store=basic` · `--remote-debugging-pipe` 등 30여 개 |

- 창 바깥 높이 − 안쪽 높이는 둘 다 87 — 표시줄이 없다는 사람 확인과 맞는다
- 첫 실행에서 블로그 홈 이동이 `net::ERR_ABORTED; maybe frame was detached?` 로 1회 실패했고, 같은 조건 재실행 2회는 정상이었다. 원인 미확인. 실패한 실행도 `chrome_session` 이 크롬을 닫았다(포트 닫힘 · 프로필 잠금 없음)

**결과**: 성공 기준 충족 — D60 유지

## P6. 에디터 요소별 입력

글쓰기 화면 진입 방법을 먼저 확인한다 (URL, 이어쓰기 팝업, 도움말 팝업).

후보 방식: **A** HTML 클립보드 붙여넣기 / **B** 툴바 클릭 / **C** 키보드 단축키·마크다운식 입력

`[실측] 2026-11-17` — `poc/editor_p6_try.py <시도>` (세션 크롬 `poc/editor_session.py` 에 붙어 시도 하나씩). 원문은 `poc/out/p6-<시도>-<시각>-*`.

- **진입**: `https://blog.naver.com/{blog_id}/postwrite` (카테고리 없이) 로 바로 들어간다. 첫 진입에만 「도움말」 패널(P8). 이어쓰기 팝업은 저장하지 않은 작성 중 내용이 있을 때 뜬다 — P7 참고
- **입력 구조**: 보이는 글 영역은 그려진 결과이고, 입력은 숨은 iframe(`id` 가 `input_buffer` 로 시작)이 받는다 — 제목 · 본문 자리표시 텍스트를 눌러(`safe_click_text`) 커서를 두면 포커스가 그 iframe 으로 간다
- **A 는 합성 붙여넣기 이벤트**로 했다 — 그 iframe 문서에 `ClipboardEvent('paste')` + `DataTransfer`(`text/html` · `text/plain`). 에디터가 받아 처리했다(`defaultPrevented: true`). 시스템 클립보드는 쓰지 않는다
- 버튼 이름표는 접근성 트리에서 읽는다(`aria_snapshot`): 「저장」(임시저장) · 「임시저장된 글 보기, 0개」 · 「발행」 · 「인용구 추가」 · 「구분선 추가」 · 「표 추가」 · 「스티커 추가」 · 「사진 추가」 · 「문단 서식 변경」 등

| 요소 | A | B | C | 채택 | 메모 (셀렉터·주의점) |
| --- | --- | --- | --- | --- | --- |
| 제목 | 미시도 | 해당 없음 | 됨 | C | 자리표시 「제목」 → `keyboard.type`. 결과는 `.se-documentTitle .se-text-paragraph` |
| 문단·줄바꿈 | 됨 | 해당 없음 | 됨 | A | `<p>` → `p.se-text-paragraph`. C 의 Enter · Shift+Enter 둘 다 새 `p.se-text-paragraph`(같은 텍스트 컴포넌트 안) |
| 굵게·색 | 됨 | 미시도 | 굵게만 됨 | A | `<b>` 유지, `style="color:#ff0000"` → `span style="color: rgb(255, 0, 0)"`. C 는 ⌘B(색은 단축키 없음) |
| 가운데 정렬 | 됨 | 됨 | 됨 | A + 되돌리기 C | `text-align:center` → `se-text-paragraph-align-center`. **다음 문단으로 이어지고, `text-align:left` 붙여넣기로는 안 되돌아간다** — B(「정렬 열기」 → 「왼쪽 정렬」) · C(Ctrl+⌥+L / Ctrl+⌥+C)로는 됨 |
| 소제목 | 부분 | 됨 | 단축키 없음 | B | A: `<h2>` 도, B 가 만든 소제목 마크업도 일반 문단(`se-fs19` + `<b>` / `se-fs15`). B: 글을 친 뒤 「문단 서식 변경」 → 「소제목」 → `se-sectionTitle`(`se-fs30`), 포커스는 에디터로 돌아옴 |
| 인용구 | 됨 | 됨 | 됨 | A | A: `<blockquote>` → `se-quotation`(기본 모양, 명조 기울임 19), 뒤 문단은 새 `se-text`. B: 「인용구 추가」 → 커서가 인용구 안, 「출처 입력」 칸이 생김. C: Ctrl+⌥+Q |
| 구분선 | 됨 | 됨 | 됨 | A | A: `<hr>` → `se-horizontalLine se-l-line1`(긴 선). B: 「구분선 추가」(짧은 선 모양), 커서는 뒤 새 문단. C: Ctrl+⌥+H |
| 목록 | 됨 | 미시도 | 단축키 없음 | A | `<ul>` → `se-text-list-type-bullet-disc`, `<ol>` → `se-text-list-type-decimal`. 목록 안에서 Enter 는 새 항목 — 빈 항목에서 Enter 로 빠져나옴 |
| 표 (에디터 표) | 됨 | 부분 | 단축키 없음 | A | A: `<table>` → `se-table`, 셀 글자는 텍스트로 남음. 테두리는 셀마다 `style="border:1px solid …"` 를 주면 유지(안 주면 안 보임). B: 「표 추가」는 빈 3 × 3, **Tab 으로 셀이 안 넘어가** 친 글이 모두 첫 셀에 |
| 이미지 업로드 | 됨 | 됨 | 미시도 | A | A: `DataTransfer` 에 PNG `File` 을 담은 붙여넣기 → `blogfiles.pstatic.net` 로 올라가 `se-image`(폭 500), 첫 이미지가 「대표」. B: 「사진 추가」를 누를 때 뜨는 파일 선택을 `expect_file_chooser` 로 가로챔 — 가로채기에 실패하면 OS 창이 뜨므로 A 가 안전. 이미지마다 「AI 활용 설정」 버튼 · 「사진 설명을 입력하세요.」 칸이 있다 |
| 스티커 | 해당 없음 | 됨 | 미시도 | B | 「스티커 추가」 → 팩 탭(이름표가 팩 ID: `motion2d_01` · `cafe_001` …) → 스티커(이름표 `<팩>-<순번>`, 예 `cafe_001-1`) → `se-sticker`, `img[alt="cafe_001-1"]`. 패널이 열린 채로도 포커스는 에디터에 남는다. 패널 안 스티커 마켓 링크는 누르지 않는다 |
| 링크 | 됨 | 미시도 | 단축키 없음 | A | `<a href>` → `span.se-link[data-href]` |

- **단축키(C)의 출처**는 에디터 「도움말」 → 「스마트에디터 단축키」(macOS) 화면이다(`poc/out/p6-help-shortcuts-*-body.txt`). 임시저장 ⌘⇧S 가 있고 **발행 단축키는 목록에 없다**. 소제목 · 목록 · 표 · 링크는 단축키가 없다
- **포커스**: 스티커 패널을 「팝업 닫기」로 닫으면 포커스가 `BODY` 로 빠진다. 다시 커서를 두려면 글자를 눌러야 하는데 **누른 자리(요소 가운데)에 커서가 가고 ⌘↓ 로는 문서 끝으로 안 간다** — 그 상태의 표 붙여넣기가 문단 「B 구분선 뒤 문단」을 둘로 갈랐다. 위에서 아래로 한 번에 쓰고 패널은 닫지 않는다
- 드롭다운(정렬)은 스크립트가 끊긴 뒤 닫혀 있었다 — 여는 것과 고르는 것을 한 번에 한다. 「문단 서식 변경」은 열린 채 남아 있었다
- **바깥 키 입력이 에디터로 들어갔다** — 「ㅜ」 · 「ㅏㄴ」(한글 자판의 n · k s). 시도마다 `page.bring_to_front()` 가 크롬 창을 앞으로 가져와, 사람이 다른 앱에 치던 글자가 들어간 것으로 본다(추정). 그 호출을 뺐다. 운영에서도 앞으로 가져오지 않고, 임시저장 전 대조가 이런 섞임을 잡는다
- 도움말 패널의 「닫기」는 같은 이름표가 2개라 가드가 막았다
- 약 10분 동안 「임시저장된 글 보기, 0개」 그대로 — 그 사이 자동 임시저장은 없었다

**표 결정 (D45)**: 에디터 표 / 이미지 → **에디터 표**(A 붙여넣기, 셀마다 테두리 inline style). 셀 글자가 텍스트로 남는다. 블록마다 이미지 표도 가능 (2026-11-17 확정)
**스티커 (D63)**: 고르는 방법(팩·순번), 실패 시 대체(생략/텍스트 이모티콘) → 팩 탭 이름표(팩 ID) → 스티커 이름표 `<팩>-<순번>` 으로 고른다. 이름표가 0개 · 2개 이상이면 가드가 멈추므로, 운영에서는 그 스티커만 건너뛰는 갈래를 둔다(설정 `sticker_missing = "skip"`) (2026-11-17 확정)

## P7. 임시저장·확인·클릭 가드

**방법**: P6 결과로 테스트 글 1편 작성 → 임시저장 → 저장 확인 방법 확정 → 스크린샷. 클릭 가드 단위 테스트 (가짜 HTML)
**성공 기준**: 저장 확인 가능, 발행 계열 버튼 클릭이 가드에 막힘

| 확인 | 결과 |
| --- | --- |
| 임시저장 확인 방법 | 셋 다 확인했다. ① 「임시저장된 글 보기, N개」 버튼(`aria-label`)의 N 이 1 늘어난다 ② 그 버튼으로 연 「임시저장 글 보기」 목록에 `<제목> <YYYY.MM.DD HH:MM>` 이름표의 항목이 생긴다 ③ **가장 강한 확인** — 탭을 닫고 새 에디터에서 목록의 그 항목을 불러와 제목 · 본문 줄 · 컴포넌트 수를 다시 대조한다. 저장 직후 알림(토스트)은 접근성 트리에 보이지 않았다 |
| 발행 버튼 텍스트·속성 (가드 패턴 근거) | 「발행」: 텍스트 `발행`, `aria-label` · `title` 없음, class `publish_btn__v_kS9` → 가드 판정 「금지 패턴에 걸립니다: ['발행']」(읽기만 했고 누르지 않음). 「저장」: 텍스트 `저장`, class `save_btn__FuUyN` → 통과. class 끝부분은 빌드마다 바뀌는 해시로 보여(추정) 이름표로 찾는다 |
| 가드 테스트 통과 | `tests/test_guard.py` 17개 — 가짜 HTML 을 헤드리스 시스템 크롬(임시 프로필)에서. 「발행」「예약 발행」「공개 설정」「삭제」 막힘, 「임시저장」 통과, 이름표 2개 · 0개 막힘, 읽지 못하면 막힘, `title` 이 금지어면 막힘, 허용 목록은 정확히 같을 때만, `safe_click_text` 는 버튼 · 링크 안 텍스트를 막음. 가드를 일부러 깬 변형 6가지가 각자의 테스트에 걸렸다 |

`[실측] 2026-11-17` — `poc/editor_p7_save.py` (`build-cancel-resume` → `shots` → `save` → `verify`). 같은 흐름을 2번 돌려 2번 다 일치했다.

- 첫 임시저장은 대조 결과(제목 · 본문 18줄 · 컴포넌트 수 일치)와 스크린샷을 사용자에게 보이고 승인받은 뒤 눌렀다. `save` 는 누르기 직전에 같은 대조를 다시 하고 다르면 누르지 않는다
- **이어쓰기 팝업** 「작성 중인 글이 있습니다. <날짜 시각>에 작성중이던 내용이 있습니다. 이어서 작성하시겠습니까?」(「취소」 · 「확인」)
  - 뜨는 때: 저장하지 않은 P6 실험 글을 닫은 뒤, 저장한 글을 불러와 저장 없이 탭을 닫은 뒤. 임시저장한 직후 닫으면 안 뜸. 임시저장 글 수와는 별개다(P6 동안 수는 0 그대로)
  - 「취소」(사용자 승인, PoC 한정): 새 탭으로 다시 들어가면 팝업이 안 뜬다 — 작성 중 보관 내용을 버린다. **임시저장 글은 지우지 않는다** — 「취소」 뒤에도 수 1 그대로, 목록에서 불러와 대조 일치
  - 운영에서 이 팝업을 어떻게 다룰지는 08 단계에서 정한다 — 전용 프로필에서 사람이 쓰던 글이 걸려 있을 수 있다
- 목록 항목 이름표에 글 제목이 들어간다 → **제목에 금지어(발행 · 공개 · 게시 · 등록 · 삭제)가 있으면 가드가 그 항목을 막는다**. 08 에서 목록 항목을 누를 일이 있으면 고려한다
- 목록 창의 닫기 이름표는 「팝업닫기」(스티커 패널은 「팝업 닫기」)
- 첫 이미지가 자동으로 「대표」가 된다
- 브라우저 확인창(`dialog`)은 저장 · 불러오기 동안 한 번도 뜨지 않았다
- 이 PoC 로 만든 임시저장 글 2개: 「[테스트] PoC 03 임시저장 20261117-170914」 · 「[테스트] PoC 03 임시저장 20261117-171656」 — 지우는 것은 사용자가 한다

## P8. 로그인 유지·세션 끊김 감지

**방법**: 크롬 재시작 후 로그인 유지 확인. 로그아웃 상태에서 실행했을 때 로그인 화면을 감지해 `auth` 로 멈추는지
**성공 기준**: 끊김을 감지해 아무 입력 없이 중단

`[실측] 2026-11-17` — `poc/editor_p8_login.py`. 아무것도 누르지 않았다. 전용 프로필로 두 번(사이에 `Browser.close` 로 크롬 종료) 블로그 홈 → 「글쓰기」 링크 주소로 이동했고, 로그아웃 상태는 **새 임시 프로필**로 만들어 같은 주소로 갔다 — 전용 프로필의 로그인은 건드리지 않았다. 쿠키는 이름 · 도메인 · 만료만 남겼다.

| 확인 | 결과 |
| --- | --- |
| 재시작 후 로그인 유지 | 유지 — 두 번 모두 글쓰기 주소 `https://blog.naver.com/{blog_id}/postwrite?categoryNo=6` 에 머묾(200). 로그인 쿠키 `NID_AUT` · `NID_SES`(`.naver.com`)가 만료 있는 쿠키라 재시작에도 남는다 — 「로그인 상태 유지」를 고른 효과로 봄(추정) |
| 로그인 화면 판별 기준 | 글쓰기 주소로 이동한 뒤 **최종 URL 의 호스트가 `nid.naver.com`** 이면 로그인 필요. 로그인 안 된 프로필은 `https://nid.naver.com/nidlogin.login?mode=form&url=…` 로 넘어감(200, 제목 「NAVER 로그인」), `NID_AUT` · `NID_SES` 없음. 캡차 · 보안 확인 화면은 재현하지 못함 — 같은 호스트로 넘어갈 것으로 추정(미검증) |

- 블로그 홈의 「글쓰기」 링크는 iframe(`PostList.naver?…`) 안에 있고 `target="mainFrame"`. `categoryNo` 는 홈에 보이던 카테고리다 — 진입 주소는 P6 에서 정한다
- 첫 에디터 진입에서 오른쪽에 「도움말」 패널이 열렸고, 닫지 않았는데도 두 번째 진입에서는 열리지 않았다
- 실험 전 「저장」 옆 숫자 0 — 임시저장 글 0개 (테스트 글 목록의 기준선)
- 감지 후 아무 입력 없이 중단하는 코드는 08 단계에서 이 기준으로 만든다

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
