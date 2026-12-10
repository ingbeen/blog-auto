---
paths:
  - "src/blog_auto/agent/invoke.py"
  - "src/blog_auto/agent/billing_guard.py"
  - "src/blog_auto/agent/calls.py"
  - "src/blog_auto/agent/failures.py"
  - "src/blog_auto/agent/isolation.py"
  - "src/blog_auto/agent/prompts.py"
  - "agent/prompts/system.md"
  - "tests/test_invoke.py"
  - "tests/test_billing_guard.py"
  - "tests/test_agent_calls.py"
  - "tests/test_failures.py"
  - "tests/test_isolation.py"
---

# 에이전트 호출 · 격리 · 실패 갈래

다루는 것 — 파이프라인이 `claude -p` 를 부르는 법(호출 · 격리 · 응답 처리 · 격리 검증), AI 를 쓰는 자리의 원칙, 실패 갈래.

여기 없는 것 — 넘기는 플래그 · 환경변수는 `src/blog_auto/agent/invoke.py` 의 `build_args` · `build_env`, 단계마다 모델 · 도구 · 예산은 `config/config.toml` 의 `[agent.steps.*]`, 계정 고르기는 `.claude/rules/accounts.md` 「계정 고르기」, 모듈마다의 실패(임시저장 · 댓글 · 생성 사진 · 수집)는 그 모듈의 절.

## 호출

모든 단계가 `invoke()` 하나를 지난다. 단계 이름을 모르는 계층으로 둔다.

- **Claude 구독의 `claude -p` 만 쓴다** — 시작 전 검사(`agent.billing_guard`)가 현재 프로세스 환경에 `ANTHROPIC_API_KEY` 가 **존재하면**(빈 값이어도) 거부한다. 왜: 키가 있으면 구독 대신 API 과금으로 넘어간다
- **격리** — 무엇을 끄고 무엇만 넘기는지는 `build_args` · `build_env` 가 정본이다. Claude 홈은 설정 `[agent] config_dir`, 작업 폴더는 `[agent] cwd`. 왜: 전역 `CLAUDE.md` · 스킬 · 훅 · 플러그인 · MCP 가 파이프라인에 섞이지 않게 — `--bare` 는 구독 로그인을 읽지 않아(API 키 필요) 쓰지 못한다
- **프롬프트는 표준 입력으로** 넘긴다. 왜: 인자 길이 한도를 피한다
  - 그림을 보는 호출(생성 사진 확인, `.claude/rules/photo.md` 「생성 사진」)은 그림도 표준 입력의 메시지로 넣고(`build_stdin`) 도구는 주지 않는다. 원문 기록에는 그림 대신 그림 경로를 남긴다. 왜: 그림 파일을 읽는 도구(Read)를 주면 그 단계가 다른 파일도 읽을 수 있다 — `[실측] 2026-12-03` 이 길로 `--json-schema` 응답이 왔고, 그림 한 장 확인이 2.7 ~ 3.7초 · 0.018 ~ 0.032 USD(opus, effort low)였다
- **모델은 별칭이 아니라 전체 ID** 로 단계마다 설정(`[agent.steps.*] model` · `effort`)에 고정하고, 별칭은 설정이 거부한다. 왜: 별칭은 가리키는 모델이 바뀐다. 단계 모델은 선정 · 뉴스 키워드 고르기 · 후보 검토까지 모두 opus 다 — 「되도록 모델은 opus」
  - `--effort` 선택지(`src/blog_auto/config.py` 의 `Effort`)는 `claude --help`(CLI 2.1.280)에서 옮겼다 — CLI 가 선택지를 바꾸면 설정 모델도 고친다
- **`--max-budget-usd` 는 과금 방지가 아니라 폭주 감지** — 구독에서도 그 단계를 끊는다
- **`--allowedTools` 에 단계 도구를 다시 적는다** — `--permission-prompts none` 이면 허용 목록 밖의 도구는 묻지 않고 거부된다 (`[실측] 2026-11-17`)
- **시스템 프롬프트(`[agent] system_prompt_file`)는 CLI 기본 프롬프트에 덧붙인다**(`--append-system-prompt-file`) — 바꿔 쓰는 플래그(`--system-prompt-file`)는 싣지 않는다. 왜: replace 는 기본 프롬프트의 도구 안내까지 빼서 도구를 쓰는 단계(리서치 · 연례 행사 · 재테크 · 정책 일정 찾기)에 위험하고, `[실측] 2026-11-17` 방식마다 2회 — 평균 비용 차이(append 0.920 · replace 0.843 USD)가 같은 방식 안의 편차와 비슷했다
- **환경변수는 화이트리스트만** 넘긴다 — 목록은 `FIXED_ENV` · `build_env`, 넘긴 키가 정확히 그것뿐인지는 테스트가 고정한다. `PATH` 는 claude 실행 파일 위치로 시작하고, 토큰은 호출할 때마다 그 호출의 계정 토큰 파일(`.claude/rules/accounts.md` 「계정 고르기」)에서 읽는다 — 계정 우선순위가 비면 키 파일. `DISABLE_AUTOUPDATER` 는 실행 중 업데이트를 막는다
  - `FIXED_ENV` 의 끄는 스위치(이름에 `DISABLE`)와 `--setting-sources user,project`. 왜: `[실측] 2026-11-17` `CLAUDE_CONFIG_DIR` 격리로도 위쪽 폴더의 전역 · 저장소 `CLAUDE.md` 와 저장소 git 상태가 실렸고(입력 캐시 36052 토큰 → 끈 뒤 7653), git 루트의 `.claude/settings.local.json` 이 적용됐다 — `--setting-sources` 는 local 을 빼서 그 파일을 읽지 않게 한다
  - 저장소의 지침 파일을 막는 것은 `CLAUDE_CODE_DISABLE_CLAUDE_MDS` 하나다 — `[실측] 2026-12-03`(CLI 2.1.280, InstructionsLoaded 훅으로 셈) 끄는 스위치 없이 cwd 를 `agent/` 로 두면 루트 · `agent/` 의 `CLAUDE.md` 와 `paths` 없는 규칙 파일이 모두 세션 시작에 실렸고, `FIXED_ENV` 를 주면 하나도 실리지 않았다(공식 문서에는 `CLAUDE.md` 만 적혀 있다). 공유 설정 `.claude/settings.json` 은 cwd 의 것만 읽혀, 루트 설정의 훅은 돌지 않고 cwd 아래 설정의 훅은 돌았다. 그래서 `agent/` 아래에는 `CLAUDE.md` · `.claude/` 를 두지 않는다 — 그곳의 설정은 파이프라인이 읽고, 지침 파일은 이 스위치 하나만이 막는다
  - `PATH` 의 뒤쪽은 시스템 경로(`SYSTEM_PATH_DIRS`)뿐이다 — claude 가 git 같은 시스템 명령을 부르고, 사용자 셸의 PATH 는 물려주지 않는다

## 응답 처리

- **에이전트는 JSON 만 낸다**(`--json-schema` — pydantic 모델에서 만든 스키마) — 글 조립 · 이미지 렌더 · 파일 쓰기는 코드가 한다. 왜: 옮겨 적기 오류를 막고 응답을 검사할 수 있다
- `structured_output` 이 있으면 그것을, 없으면 `result` 에서 바깥 `{...}` 를 잘라 파싱한다 (코드펜스·군말 대비)
- stdout 이 결과 하나(JSON) · 메시지 배열 · 줄마다 메시지(stream-json) 어느 형식이어도 `type: result` 메시지를 찾는다 — 통째로 먼저 읽고, 안 되면 줄 단위로 뒤에서부터 읽으며 경고 줄 · 깨진 줄은 건너뛴다. 왜: CLI 응답 모양이 바뀌거나 경고 줄이 섞여도 결과를 잃지 않게
- `is_error: true` 이면 종료 코드가 0 이어도 실패로 본다
- 비용(`total_cost_usd`)과 `usage` 성분(`input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`)을 **그대로** 기록한다. 합계만 남기지 않는다
- 모델별 사용량 `modelUsage` 도 그대로 기록한다 — **사용량의 기준은 이것이다.** 최상위 `usage` 는 여러 턴의 합계가 아니고 예산 초과 응답에서는 0 이며, WebFetch 가 내부에서 쓰는 다른 모델의 양도 `modelUsage` 에만 있다 (`[실측] 2026-11-17`)
- 실패해도 stdout 에 응답이 있으면 쓴 비용을 기록한다
- 원문은 실행 폴더에 항상 저장한다
- 시간 초과로 끊으면 그때까지 모인 출력은 `text=True` 로 불렀어도 bytes 로 온다(Python `subprocess` 문서의 `TimeoutExpired`) — 글자로 풀어 원문에 남긴다
- **한도 사용률**(5시간 · 7일)은 `--output-format stream-json` 의 `rate_limit_event` 에만 있다(`json` 출력에는 없음) — 그래서 모든 호출을 stream-json 으로 받고(`-p` 의 stream-json 은 `--verbose` 가 있어야 한다), 마지막 이벤트의 `unifiedWindows.five_hour` · `seven_day` 의 `utilization`(0 ~ 1)을 `agent_calls` 에 남긴다. 읽지 못한 값은 NULL. 값은 호출 도중에 와서 그 호출이 쓴 양이 다 들어가지 않는다 — 호출별 사용량은 다음에 읽은 값과의 차이로 본다 (`[실측] 2026-11-18`)
  - `rate_limit_info.status` 는 `allowed` · `allowed_warning` · `rejected`(지금 호출이 거부됨) 셋이고(`[실측] 2026-11-22`), 창마다 다시 차는 시각 `resetsAt` 은 유닉스 초다 (`[실측] 2026-11-20`)
- 단계 호출 기록(`agent_calls` 한 행 · 원문 · 토큰 합계 · 부른 계정)은 `src/blog_auto/agent/calls.py` 의 `AgentCaller` 하나가 맡는다 — 수집과 글 작성이 같은 기록을 쓴다. 원문 폴더는 부르는 쪽이 정하고(수집 `raw/agent/`, 글 `post-NN-k<ID>/raw/`), `runs/` 밖이면 부르기 전에 거부한다
- 수집 · 작성이 부르는 쪽은 `src/blog_auto/agent/pool.py` 의 `step_caller` 가 만든다 — 계정 우선순위가 있으면 계정을 고르는 쪽(`.claude/rules/accounts.md` 「계정 고르기」), 없으면 키 파일 계정 하나의 `AgentCaller`

## 격리 검증

`blog doctor` 의 「Claude 인증·격리」 — `isolation.py` 의 `probe_isolation` 이 `claude auth status --json` 과 `select` 단계 설정의 짧은 호출을 한 번씩 하고, 무엇을 보는지는 `_check_auth_status` · `_check_init` · `_check_result` 가 정본이다.

- `claude auth status` 는 토큰이 맞는지 검사하지 않고, 틀린 토큰에도 `system/init` 은 나온다 — 그래서 짧은 호출의 응답까지 받아 토큰 거부를 가린다
- init 의 도구 목록에는 단계 도구와 함께 `StructuredOutput` 이 나온다 — `--json-schema` 가 더한다
- 사용량이 조금 든다. 사람이 부를 때만 돌고 `blog run` · `post` 사전 점검에는 넣지 않는다
- `CLAUDE.md` · git 상태가 실리지 않는 것은 init 에 드러나지 않으므로 화이트리스트 단위 테스트로 고정한다 (`[실측] 2026-11-17`)

## AI 를 쓰는 자리 — 기계적 1차 + AI 검토

- 순서: 규칙 · 지표로 **기계적 1차** → AI 가 뜻으로 **검토 · 고름** → 스크립트가 AI 응답을 **다시 검사**한다. 왜: `[실측] 2026-11-18` 기계적 거름(제외 키워드 · 월간 검색수 순)만으로는 재테크 상위 10개가 모두 종목 시세였고 뉴스 키워드는 인물 · 브랜드였다 — AI 검토를 넣은 수집에서 600개 중 289개를 사유 코드와 함께 걸렀다
- AI 응답은 스크립트가 바로 쓰는 모양으로 받는다 — pydantic 모델에서 만든 JSON 스키마, 입력에 붙인 id 로 돌려받기, 사유는 열거형 코드 + 짧은 설명
- 스크립트 검사: id 집합(모르는 id 는 버리고 · 두 곳에 있으면 쓰지 않는 쪽 · 빠진 id 는 판정 없음), 원문 근거(뉴스 키워드는 제목에 있는 글자로만), 개수 상한
- 검토 · 고르기 단계가 실패하면(사용 한도 · 스키마 불일치 등) 기계적 결과로 진행하고 경고를 남긴다 — AI 하나 때문에 수집을 멈추지 않는다. 판단 자체가 AI 인 단계(선정 · 작성)는 그 단계의 실패 처리(아래 「실패 처리」)를 따른다
- 호출마다 `agent_calls` 한 행과 실행 폴더의 원문(`raw/agent/`)을 남기고, 판정은 이력 테이블에 쌓는다

| 곳 | AI 를 쓰는 곳 |
| --- | --- |
| 수집 | 뉴스 키워드 고르기, 후보 키워드 검토 (`.claude/rules/collector.md` 「흐름」) |
| 스크래핑(측정) | 뉴스 홈 제목 줄에서 키워드 고르기 — 줄에 있는 글자인지 다시 검사, 후보 검토는 수집과 같은 판정이되 캐시는 읽기만 (`.claude/rules/scrape.md`) |
| 글 작성 | 선정 · 리서치 · 작성 · 검증 · 일러스트 · 생성 사진 확인 (`.claude/rules/select.md` · `.claude/rules/writer.md`). 기계 검사(`.claude/rules/gates.md` 「검사」)와 AI 검증을 함께 돌려 걸린 것을 재작성 단계가 고친다. 숫자 대조에 걸린 숫자는 AI 검증이 id 로 판정하고 스크립트는 관용 표현 · 글 구성만 통과로 받는다 |
| 말투 팩 | 추출 · 수치 분석은 기계, `tone.md` 작성은 사람 + 개발 세션의 Claude (`.claude/rules/style.md` 「말투 팩 · 스타일 추출」) |
| 임시저장 | 쓰지 않는다 — 누를 요소는 이름표 · 개수로만 찾고 클릭 가드를 거친다 (`.claude/rules/guard.md` 「클릭 가드」) |
| 시즌 달력 | 뉴스에서 개봉 · 공개 · 방송 · 중계 일정 뽑기 — 이름 · 날짜 · 어디서를 기사 글자로 다시 검사. 다음 두 달의 연례 행사 · 재테크 · 정책 일정 찾기(웹 검색, 따로 한 번씩) — 키 형식 · 기간 · 공식 출처가 열리는지 다시 검사 (`.claude/rules/season.md` 「시즌 달력」). 일정마다 사람들이 칠 검색어 내기 — 글자 · 개수를 다시 검사하고 검색수는 코드가 잰다 (`.claude/rules/season-volume.md` 「잴 검색어」) |
| 댓글 | 글 하나에 댓글 하나 — 등록할 수 있는 글인지 화면으로 먼저 본 뒤 부르고, 기계 검사에 걸리면 사유를 넣어 다시 쓴다 (`.claude/rules/commenter.md` 「이웃 글 댓글 · 공감」). 「등록」 · 공감은 AI 가 아니라 좁은 가드가 누른다 (`.claude/rules/guard.md` 「클릭 가드」) |

## 실패 처리

갈래를 가르는 문구는 `src/blog_auto/agent/failures.py` 의 패턴 — 실측 원문을 보고 더한다.

| 갈래 | 판별 | 대응 |
| --- | --- | --- |
| `limit` | 인증 문구가 없는 실패에서 그 호출의 «마지막» 사용률 이벤트가 `rejected`(예산 문구보다 앞선다), 사용 한도 문구(5시간 · 주간 한도), 계정 고르기의 「여유 있는 계정이 없습니다」 | 계정 우선순위가 있으면 먼저 기준 안의 다음 계정으로 같은 호출을 다시(`.claude/rules/accounts.md` 「계정 고르기」). 바꿀 계정이 없으면 남은 글 중단, 요약 알림. 멈춘 글은 `blog rewrite` 로 이어 쓴다(`.claude/rules/cli.md` 「명령」) — 알림이 그 명령 줄을 준다(원고까지 남았으면 `--keep-draft` — 멈춘 자리에서 이어 써 작성 호출 하나를 아낀다) |
| `auth` | 토큰 거부 · 만료 문구, 네이버 로그인 화면·캡차·보안 확인 감지 | **전체 중단** + 긴급 알림 |
| `budget` | 호출 예산 초과(`error_max_budget_usd` 등) | 그 글 실패. 재시도 안 함 (같은 결과) |
| `quality` | 게이트 실패 | 재작성(`max_rewrites`) → AI 마무리(`finalize_max_rounds`, `.claude/rules/writer.md` 「AI 마무리」) → 그래도 자동 검사에 걸리면 그 글 건너뜀. 리서치 검사 실패는 리서치 재실행(`max_research_reruns`) 뒤 |
| `other` | 그 외 전부 (네트워크, 파싱, 타임아웃, 모르는 실패) | 설정 횟수까지 재시도 → 그 글 건너뜀 |

- 모르는 실패는 `other` 로 떨어뜨리고 원문을 남긴다. 새 패턴은 실측 원문을 보고 추가한다
- 한도는 문구보다 사용률 이벤트로 가른다 — 순서는 인증 문구 → `rejected` → 한도 문구 → 예산 문구. 왜: `[실측] 2026-12-08` CLI 2.1.339 에서 한도 문구가 「session limit」에서 「5-hour limit」로 바뀌어 문구 패턴이 놓쳤고, 계정을 바꾸지 않은 채 댓글이 모르는 오류 2번으로 멈췄다. `[실측] 2026-12-11` 실행 폴더 원문(성공 643 · 실패 15)에서 실패는 모두 `rejected`, 성공에는 없었다. `rejected` 호출은 모두 비용 0 · 1턴이라, 문구 패턴이 보는 stdout 전체(리서치가 가져온 웹 본문 포함)에 예산 글자가 함께 있으면 진짜 한도일 가능성이 커 `rejected` 를 앞에 둔다
- `PublishGuardError` 는 `auth` 와 같이 취급한다 (전체 중단 + 긴급 알림)
- `blog run` · `post` 의 수집 실패는 위 갈래와 따로 — 키 없음 · API 인증 실패([긴급]) · 모르는 예외([수집 실패]) 모두 이전 후보로 이어서 쓴다 (`.claude/rules/run.md` 「`blog run` · `blog post`」). `auth` 의 전체 중단은 Claude 토큰 · 네이버 로그인(브라우저) 기준이다
- 임시저장의 실패(상황마다 갈래 · 글 상태)는 `.claude/rules/save.md` 「저장 순서」
- 이웃 글 댓글의 건너뜀 · 실패 · 멈춤은 `.claude/rules/commenter.md` 「이웃 글 댓글 · 공감」 — 로그인 · 캡차 · 가드는 위 `auth` 처럼 전체 중단이다
- 생성 사진의 실패(Cloudflare 한도 · 키 거부 · 바쁨 · 연결 · 응답에 그림 없음)는 위 갈래와 따로 — 그 사진만 빼고 글은 그대로 저장하며 「사람이 볼 것」에 남긴다. 고를 계정이 없거나 키 폴더 · 모델 설정이 틀리면 그 실행의 남은 사진도 만들지 않는다(`.claude/rules/photo.md` 「Cloudflare 계정 고르기」). 사진 확인 호출의 한도 · 인증 실패는 다른 단계처럼 글을 멈춘다
