# 전역 `~/.claude` 인벤토리

> 전역 Claude Code 설정 중 이 저장소로 옮길 것을 고르는 표다. `결정` 칸은 사용자가 정하고 (2026-11-17 확정 — 제안 조치대로), 01 단계가 그 칸대로 반영한다 (`docs/DESIGN.md` §4.4, `docs/DECISIONS.md` D22).
> 조사 시점: 2026-11-17, Claude Code 2.1.280. 토큰·키·비밀번호 값은 싣지 않는다 — 키 이름과 건수만 적는다.

## 읽는 법

- **관계**: `개발`(이 저장소를 고치는 Claude Code 세션) / `파이프라인`(`claude -p` 에이전트) / `둘 다` / `불필요` / `충돌`
- **제안 조치**: `저장소 .claude/ 로 복사` / `agent/.claude/ 로 복사` / `고쳐서 복사` / `CLAUDE.md 에 규칙으로 반영` / `전역 유지 (복사 안 함)` / `버림` / `충돌 — CLAUDE.md 에 우선 규칙 명시`
  - `전역 유지 (복사 안 함)` 은 킥오프 목록에 없던 값이다 (2026-11-17 확정). 개발 세션에는 이 맥의 전역 설정이 이미 실리므로, 쓸모는 있어도 복사하지 않는 항목에 쓴다. 두 벌이 되면 한쪽이 낡고 훅은 두 번 돈다.
  - `버림` 은 전역에서 지운다는 뜻이 아니라 이 저장소로 옮기지 않는다는 뜻이다.
- **파이프라인 쪽 전제**: D21 격리(`CLAUDE_CONFIG_DIR` 분리 · `--tools` · `--strict-mcp-config`)로 전역 `~/.claude` 항목은 파이프라인에 실리지 않는다. 그래서 파이프라인 관점에서는 「옮겨야 할 만큼 필요한가」만 본다. `[실측] 2026-11-17` P1: 도구 · MCP · 훅 · 플러그인 · 사용자 스킬은 D21 로 막혔고, 위쪽 폴더의 전역 · 저장소 `CLAUDE.md` · git 상태 · 자동 메모리는 새서 D28(끄는 환경변수)로 막았다 (`docs/POC.md` P1).
- **스케줄 실행을 방해하지 않는다** (2026-11-17 사용자 지시): 저장소로 옮기는 것은 00:00 launchd 실행의 `claude -p` 에 실리면 안 된다. 그래서 이 표는 훅을 저장소로 옮기자고 제안하지 않는다. `[실측] 2026-11-17` P1: 파이프라인(`cwd=agent/`)은 저장소 루트의 `.claude/settings.json` 을 읽지 않지만 루트의 `.claude/settings.local.json` 은 읽는다 — `--setting-sources user,project` 로 막았다 (D28, 대조 실험은 `docs/POC.md` P1). 이 결과와 무관하게 훅은 옮기지 않는다.

## 조사 범위

| 곳 | 본 것 | 방법 |
| --- | --- | --- |
| `~/.claude/CLAUDE.md` | `##` 절 17개와 그 아래 `###` | `grep -n '^#'` + 본문 |
| `~/.claude/rules/` | 파일 3개 | 머리말(`paths:`) + 본문 |
| `~/.claude/skills/` | 사용자 스킬 5개 + `synced/` 5개 (`.trash` 제외) | `SKILL.md` 머리말, `web-research` 는 전문 |
| `~/.claude/commands/` | 파일 2개 | 머리말 |
| `~/.claude/agents/`, `~/.claude/output-styles/` | 없음 | `ls` |
| `~/.claude/settings.json` | 최상위 키 17개, `hooks` 7개 이벤트 33건 등록, `permissions`, `env` 키 이름 | `jq` (훅은 스크립트 파일 이름만) |
| 훅 스크립트 | `~/.claude/hooks/` 의 17개 파일(18건 등록), `~/Workspace/ghg-docs/_bootstrap/` 의 3개 파일(12건 등록), 셸 한 줄 3건 | docstring, 필요한 곳은 판정 함수 |
| 플러그인 | `claude plugin list`, `~/.claude/plugins/` | 명령 출력 + 폴더 이름 |
| MCP | `~/.claude.json` 의 user·프로젝트 스코프 서버 이름, 저장소 `.mcp.json`, 이 세션에 보이는 claude.ai 커넥터·IDE·호스트 서버 | `jq` (이름·종류만) |
| `~/.claude/docs/`, `~/.claude/tools/` | 문서 3개, 도구 5개 | 제목 · README 첫 줄 |

열지 않은 곳: `~/.claude/keys/`, `~/.claude/db/`, `~/.claude/projects/`, `~/.claude/sessions/`, `~/.claude/history.jsonl` (비밀값·실행 기록). `~/.claude.json` 은 `jq` 로 키 이름만 봤다. `~/.claude/hooks/` 의 `test_*.py` 4개는 훅 시험 파일이라 등록돼 있지 않다.

## 1. 전역 `CLAUDE.md`

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| `CLAUDE.md` 전체 (파이프라인 관점) | 규칙 | 대화형 개발 작업의 규율 | 불필요 | 버림 | 질문하고 멈추는 규율은 무인 JSON 응답(D23)과 맞지 않음. D21 격리만으로는 막히지 않음 — 「Claude Code loads `CLAUDE.md` and `CLAUDE.local.md` from your current working directory and every directory above it」(code.claude.com/docs/en/memory). `[실측] 2026-11-17` P1 에서 전역 · 저장소 `CLAUDE.md` 가 모두 실렸고 `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` 로 막음 (D28) | 버림 |
| 사고 절차 (+ 질문 형식 표준화) | 규칙 절 | 가정 명시, 모호하면 묻기, 질문 라운드·형식 | 개발 | 전역 유지 (복사 안 함) | 개발 세션에 이미 실림 | 전역 유지 |
| 원본을 가공하지 않는다 (값·숫자·문장) | 규칙 절 | 조회 결과 마스킹·요약 금지, 숫자는 도구 출력 그대로, 인용과 내 말 구분 | 개발 | 전역 유지 (복사 안 함) | 파이프라인 쪽 같은 취지는 이미 `agent/prompts/system.md` 3·4·10항. DESIGN §10 의 로그·알림 마스킹은 비밀값 대상이라 이 절과 부딪히지 않음 | 전역 유지 |
| 수술적 변경 (+ 기존 함수 재사용 전 검증) | 규칙 절 | 요청 밖 코드 수정 금지, 재사용 전 호출처 전수 확인 | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |
| 개발 원칙 (사다리 · 이웃 · 근원 · 단순화하지 않을 것) | 규칙 절 | YAGNI, 만들기 전 확인 순서, 새 파일은 저장소 규약 확인 | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |
| 목표 주도 실행 | 규칙 절 | 검증 가능한 성공 기준, 기준을 결과에 맞춰 고치지 않음 | 개발 | 전역 유지 (복사 안 함) | 검증 수단은 저장소 `CLAUDE.md` 「명령어」의 전체 검사 | 전역 유지 |
| 계획서 선행 | 규칙 절 | 소스 변경 전 `/impl-plan` 계획서(`docs/plans/PLAN_*.md`) 승인 | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | 저장소 `CLAUDE.md` 는 「계획을 먼저 제시 → 사용자 승인」만 적고 계획서 파일 여부를 정하지 않음. 전역 절은 「저장소가 다른 계획 절차를 정했으면 그것을 따른다」이므로, 대화로 낸 계획 + 단계 프롬프트가 이 저장소의 절차인지 명시 필요. 계획서 게이트 훅은 `docs/plans/` 가 없으면 동작하지 않음 (5절) | 대화로 계획 제시 + 단계 프롬프트를 이 저장소의 계획 절차로 명시 (계획서 파일 안 씀) — 01 단계 |
| 검증 지침 — 계획서 검증 · 소스코드 검증 | 규칙 절 | 계획서 자체 검증 반복, 소스 비판적 검증 | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |
| 검증 지침 — 화면 자동 조작 (쓰기 버튼은 누르기 «전»에 대조) | 규칙 절 | 요소는 이름표로 찾고 정확히 1개인지 셈, 누르기 전에 화면 값을 처음 값과 대조 | 둘 다 | CLAUDE.md 에 규칙으로 반영 | 03·08 단계 임시저장 버튼과 같은 상황. DESIGN §7.6 클릭 가드는 금지 낱말만 보고, 「대상이 정확히 1개」·「저장 전 본문 대조」는 없음. 운영 코드(`publisher`)의 규칙이라 개발 세션 밖에서도 남아야 함 | 반영 — 01 단계 |
| 주석은 코드가 못 하는 말만 한다 | 규칙 절 | 주석보다 이름·구조, 간결체 | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |
| 문서 — 리팩토링을 견디게 쓴다 | 규칙 절 | 역할 중심, 현재형, 임시 문서 참조 금지 | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | 대부분 호환. 다만 `docs/DECISIONS.md` 머리말은 「결정이 바뀌면 줄을 지우지 말고 `폐기` 로 바꾼다」를 규칙으로 둠 — 전역의 「「전에는 X 였다」는 잡음, git 이 말한다」와 갈림 | 우선 규칙 명시 — `DECISIONS.md` 는 폐기 줄을 남긴다 — 01 단계 |
| 코드 파일에는 이모지를 쓰지 않는다 | 규칙 절 | `.md` 밖 파일의 이모지 금지 (훅이 시행) | 개발 | 전역 유지 (복사 안 함) | 09 단계 이모지 빈도 분석의 코드·테스트는 이모지 리터럴 대신 `\U` 이스케이프를 써야 훅에 막히지 않음. 파이프라인 응답(JSON 안의 글)은 훅 대상 아님 | 전역 유지 |
| 하네스 동작 (경로 규칙 · 막히면 우회 금지 · auto 모드) | 규칙 절 | 규칙이 실리는 조건, 막히면 보고, 기본 권한 모드 | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |
| 하네스 동작 — 전역 Claude 설정을 저장소 경유로 나르지 않는다 | 규칙 절 | `~/.claude` 를 저장소로 옮기지 않음 (회사 정보 통로 방지) | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | D22 는 「필요한 것만 저장소로 복사」. 목적은 다르지만(다른 PC 이전 / 프로젝트 재현성) 회사 정보가 저장소로 들어갈 위험은 같음. 「회사 업무용 항목(이 표의 `ghg`·`bo`·`kubectl`·`atlassian` 계열)은 복사 대상에서 뺀다」를 명시 제안 | 우선 규칙 명시 — 회사 업무용 항목은 복사하지 않는다 — 01 단계 |
| 환경 설치 (+ 새 의존성 검토) | 규칙 절 | 설치 범위별 승인, 새 패키지 검토 항목 | 개발 | 전역 유지 (복사 안 함) | 저장소 `CLAUDE.md` 「새 의존성은 이유를 커밋 메시지에」와 호환. 06 단계 `kiwipiepy` 추가 때 적용 | 전역 유지 |
| 표기와 전달 (실무 용어 · 경로 · `~` 공백 · 아티팩트 · 산출물 위치) | 규칙 절 | 사용자에게 보이는 글의 표기 | 개발 | 전역 유지 (복사 안 함) | 산출물 위치는 저장소 규칙(`poc/out/`, `runs/`)이 앞섬 | 전역 유지 |
| 외부 도구와 환경 (Context7 · 출처 있는 이름 · 「안 보인다」≠「없다」 · zsh) | 규칙 절 | 라이브러리 확인 순서, 이름 지어내기 금지 | 개발 | 전역 유지 (복사 안 함) | 파이프라인 쪽 「URL 지어내기 금지」는 이미 `system.md` 4항 | 전역 유지 |
| 외부 도구와 환경 — 비밀값은 값을 보지 않는다 | 규칙 절 | `.env`·키 파일 값 출력 금지, 존재·개수만 확인 | 개발 | 전역 유지 (복사 안 함) | 저장소 절대 규칙(비밀값 git 금지)과 같은 방향. `blog doctor` 의 키 파일 점검도 값이 아니라 존재·권한만 봐야 함 (01 단계) | 전역 유지 |
| 도구 함정 색인 | 규칙 절 | 도구별 조용한 실패 색인 (본문은 `docs/도구_함정.md`) | 개발 | 전역 유지 (복사 안 함) | 관련 절은 10절 | 전역 유지 |
| 개인 프로젝트 공통 — `docs/COMMANDS.md` · `validate_project.py` | 규칙 절 | 그 파일이 있는 저장소의 명령 관리·검사 방식 | 불필요 | 버림 | 이 저장소에 둘 다 없음. 명령은 저장소 `CLAUDE.md` 「명령어」 | 버림 |
| 개인 프로젝트 공통 — 공통 스택 (Poetry · Black · Ruff · PyRight) | 규칙 절 | 개인 프로젝트 기본 도구 | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | D10·D11 은 uv · ruff 포맷. 저장소 `CLAUDE.md` 에 「전역과 충돌하면 이 문서가 우선」은 있지만, 전역 절은 「저장소 규칙이 이 절을 적용하지 않는다고 밝힌」 경우만 빠지므로 명시 필요 | 우선 규칙 명시 — 공통 스택 절은 적용하지 않음 (uv · ruff) — 01 단계 |
| 개인 프로젝트 공통 — 보관 폴더 금지 · `.claude/rules`·`settings.json` git 추적 | 규칙 절 | `docs/archive/` 금지, 저장소 `.claude/` 설정 추적 | 개발 | 전역 유지 (복사 안 함) | `.gitignore` 가 `settings.local.json` 만 빼므로 호환 | 전역 유지 |
| 개인 프로젝트 공통 — 진행 상태 문서 · 인계 문서를 두지 않는다 | 규칙 절 | 진행 상태는 git·계획서가 말함 | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | `docs/ROADMAP.md` 의 상태 칸과 D91(「결과는 문서에 남기고 다음 세션은 문서를 읽고 시작」)이 이 저장소의 방식 | 우선 규칙 명시 — `ROADMAP.md` 상태 칸을 유지 — 01 단계 |
| 개인 프로젝트 공통 — `docs/MEMORY.md` | 규칙 절 | 그 파일이 있으면 하네스 메모리 대신 거기에 씀 | 불필요 | 버림 | 파일 없음. 하네스 메모리 차단 훅도 이 저장소는 대상 밖 (5절) | 버림 |
| 개인 프로젝트 공통 — 개인 저장소는 공개(PUBLIC) 저장소다 | 규칙 절 | 커밋에 회사 정보·자격증명 금지 | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | D12 는 **비공개** 저장소. 「회사 정보·자격증명 금지」는 그대로 지키되 공개 전제는 아님을 명시 | 우선 규칙 명시 — 비공개 저장소 (D12) — 01 단계 |
| Git | 규칙 절 | git 상태 변경은 사용자가 직접 | 개발 | 전역 유지 (복사 안 함) | 01 단계 「git 커밋 — 내가 확인한 뒤 커밋한다」와 같음. 권한 `deny` 41건이 같은 것을 막음 (6절) | 전역 유지 |

## 2. 규칙 (`~/.claude/rules/`)

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| `rules/python.md` | 경로 규칙 (`**/*.py`) | 파이썬 구현 규칙 — 불변성, 입력 `ValueError` · 불변조건 `RuntimeError`, 타입 힌트, `Path`, 이름, 로깅(`INFO` 금지), 함정 | 개발 | 전역 유지 (복사 안 함) | `.py` 를 `Read` 로 열면 자동으로 실림. 「`validate_project.py`」·「시세·수집 데이터 저장소」 절은 해당 없음 | 전역 유지 |
| `rules/python.md` 「비율 표기」 | 경로 규칙의 절 | 접미사 `_rate`·`_ratio`·`_pct` 는 0 ~ 1 범위 | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | DESIGN §7.1 의 `ratio = volume / (doc_count + 1)` · `RATIO_CAP`, `config.example.toml` 의 `ratio_cap = 5.0`, DESIGN §6.1 의 `TREND_RATIO`(최근 7일 / 이전 21일)는 1을 넘는 값. 이름을 바꿀지 예외로 둘지 06 단계 전에 결정 | 이름을 바꾼다 (`DESIGN.md` · `config.example.toml`) — 01 단계, 설정 모델을 만들기 전 |
| `rules/python-tests.md` | 경로 규칙 (테스트 파일) | Given-When-Then, 경계 조건, 결정적(시간 고정 · `tmp_path`), 외부 호출 금지 | 개발 | 전역 유지 (복사 안 함) | 저장소 규칙(외부 호출은 주입 가능한 인터페이스, 녹화된 응답)과 같은 방향 | 전역 유지 |
| `rules/java.md` | 경로 규칙 (`**/*.java`) | 자바 규칙 | 불필요 | 버림 | 자바 코드 없음 | 버림 |

## 3. 스킬 (`~/.claude/skills/`)

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| `web-research` | 스킬 | 웹 조사 규율 — 검색어 3회 이상 바꾸기, 반증 검색, 출처 독립성(복제는 1개로 셈), 1차 출처, 날짜, 「미검증」 구분 | 둘 다 | 고쳐서 복사 (→ `agent/prompts/research.md` 에 녹임) · 개발은 전역 유지 | 리서치 단계에 가장 필요한 규율. 다만 스킬 파일로 `agent/.claude/` 에 넣으면 동작하지 않을 가능성이 큼 — 스킬은 Skill 도구로 불리는데 리서치 단계 도구는 `WebSearch,WebFetch` 뿐 (D21. `[실측] 2026-11-17` P1 의 `system/init` 도구는 `StructuredOutput` · `WebFetch` · `WebSearch` 뿐 — Skill 도구 없음). `research.md` 에 이미 있음: 검색어 3개 이상, 공식 출처 우선, 블로그는 실마리만, 기준일, `conflicts`·`unverified`. 빠짐: ① 같은 보도자료를 받아쓴 기사들은 출처 1개로 셈 ② 기사가 인용한 원문(보도자료·공고)을 직접 엶 ③ 반대쪽 검색 — 정책 글에서는 「종료·변경·연기·마감」 검색. 버릴 것: Context7, 한·영 검색, 대화 보고 형식 | `research.md` 에 반영 — 01 단계 · 개발은 전역 유지 |
| `grilling` | 스킬 | 계획 확정 전 라운드 인터뷰 | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |
| `diagnosing-bugs` | 스킬 | 재현 절차부터 세우는 버그 진단 | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |
| `impl-plan` (+ `review.md`, `template.md`) | 스킬 | `docs/plans/PLAN_*.md` 계획서 절차 · 코드 리뷰 | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | 1절 「계획서 선행」과 같은 결정. 채택하면 `docs/plans/` 가 생기고 계획서 훅 3개가 켜짐 (5절) | 같은 결정 — 이 저장소에서는 쓰지 않음 |
| `writing-for-agents` | 스킬 | 에이전트가 읽는 문서(스킬 · `CLAUDE.md`) 쓰는 법 | 개발 | 전역 유지 (복사 안 함) | `CLAUDE.md`, `agent/prompts/*.md` 를 고칠 때(05·07·09 단계) 쓰임 | 전역 유지 |
| `synced/` 의 `morning` (같은 스킬 5벌) | claude.ai 동기화 스킬 | 아침 브리핑 아티팩트 | 불필요 | 버림 | 이 프로젝트와 무관. `[실측] 2026-11-17` P1: 파이프라인에는 동기화되지 않음 — 사용자 스킬은 격리 폴더(`claude-home/skills`)만 읽고, init 의 스킬은 CLI 내장뿐 (8절) | 버림 |

## 4. 명령 · 에이전트 · 출력 스타일

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| `commands/commit.md` | 명령 | 변경을 읽고 커밋 메시지 후보 5개 제시 (커밋은 사용자) | 개발 | 전역 유지 (복사 안 함) | 01 단계 「커밋 메시지 초안만 제안」과 같음 | 전역 유지 |
| `commands/settings-merge.md` | 명령 | 프로젝트 `settings.local.json` 의 권한을 전역 `settings.json` 으로 병합 | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | 전역 `settings.json` 을 고침 ↔ 저장소 절대 규칙 「전역 `~/.claude` 를 수정하지 않는다」. 사용자가 직접 부를 때만 쓰는지 명시 필요 | 우선 규칙 명시 — 사용자가 직접 부를 때만 — 01 단계 |
| `~/.claude/agents/` | 에이전트 | — | 불필요 | 버림 | 폴더 없음 | 버림 |
| 출력 스타일 (`~/.claude/output-styles/`, `outputStyle` 키) | 출력 스타일 | — | 불필요 | 버림 | 폴더 없음, `settings.json` 에 키 없음 | 버림 |

## 5. 훅 (`settings.json` 의 `hooks`)

7개 이벤트에 33건 등록돼 있다: PreToolUse 15 · PostToolUse 4 · SessionStart 6 · SubagentStart 4 · UserPromptSubmit 1 · Stop 2 · PermissionRequest 1. **저장소로 옮길 훅은 없다** — 위 「스케줄 실행을 방해하지 않는다」.

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| `block-emoji-in-code.py` | PreToolUse (Write·Edit·NotebookEdit·Bash) | `.md` 밖 파일에 이모지를 쓰면 차단 | 개발 | 전역 유지 (복사 안 함) | 1절 이모지 행 | 전역 유지 |
| `csv-bom-for-excel.py` | PostToolUse (Write·Edit) | Write/Edit 로 저장한 한글 CSV 에 UTF-8 BOM 을 붙임 | 개발 | 전역 유지 (복사 안 함) | 테스트용 CSV 를 Write 로 만들면 BOM 이 붙음 → 읽는 코드는 `utf-8-sig`. 프로그램이 쓰는 CSV(`blog db export`)에는 걸리지 않음 (10절) | 전역 유지 |
| `plan_gate.py` · `plan_lint.py` · `plan_unfinished_on_stop.py` | PreToolUse (Edit·Write·Bash) · PostToolUse (Edit·Write·Bash) · Stop | 계획서 없는 코드 편집에 확인창, 계획서 Done 규칙 검사, 미완 계획서로 턴 종료 차단 | 개발 | 전역 유지 (복사 안 함) | `docs/plans/` 또는 `.claude/plan` 폴더가 있을 때만 동작 (`plan_lint.py` 의 `project_uses_plans`). 지금 이 저장소에서는 동작하지 않음. 1절 「계획서 선행」 결정을 따라감 | 전역 유지 |
| 알림 훅 3건 (셸 한 줄, `terminal-notifier`) | PreToolUse (AskUserQuestion) · Stop · PermissionRequest | 질문 · 작업 완료 · 권한 요청 때 맥 알림 | 개발 | 전역 유지 (복사 안 함) | **저장소로 옮기지 않는다** — 파이프라인이 저장소 설정을 읽게 되면 00:00 실행의 `claude -p` 호출마다 「작업 완료」 알림이 뜸 | 전역 유지 |
| `block-bo-secret.py` | PreToolUse (Bash) | 회사 일일점검 도구의 비밀값 보호. Bash 명령 글자에 Claude 세션 표시 변수 이름이 들어 있으면(대소문자 무관) 차단 | 충돌 | 충돌 — CLAUDE.md 에 우선 규칙 명시 | `[실측] 2026-11-17` 이 조사 중 그 변수 이름이 든 `grep` 명령이 막힘. 02 단계에서 환경변수 화이트리스트(DESIGN §4.1)를 셸로 확인하면 같은 식으로 막힘 → 확인은 테스트 코드로 한다(`uv run pytest` 명령 글자에는 그 이름이 없음). 셸 확인이 꼭 필요하면 사용자 터미널에서. `launchctl kickstart` 차단은 일일점검 도구와 함께일 때만이라 10 단계에는 영향 없음 | 우선 규칙 명시 — 그 변수 확인은 테스트 · 사용자 터미널로 — 01 단계 |
| `block-db-connect.py` | PreToolUse (Bash) | DB 라이브 접속 명령 차단 | 불필요 | 버림 | 판정 대상에 SQLite 없음 (`grep -c -i sqlite` 0건) → 이 저장소의 SQLite 작업에 영향 없음 | 버림 |
| `block-harness-memory-write.py` | PreToolUse (Write·Edit·NotebookEdit·Bash) | 지정 저장소의 하네스 메모리 쓰기를 `docs/MEMORY.md` 로 유도 | 불필요 | 버림 | 대상 저장소(`quant` · `quant-notify` · `verify-lab`)에 이 저장소가 없어 동작 안 함 | 버림 |
| `report_lint.py` | PostToolUse (Edit·Write) | `지라티켓/`·`조사리포트/` 리포트의 절 검사 | 불필요 | 버림 | 해당 폴더 없음 | 버림 |
| 회사 업무 훅 8개 파일 · 9건 등록: `block-ghg-prd-write.py` · `block-kubectl-write.py` · `block-ghgq-script-registry.py` · `ask-ghgq-approval.py` · `block-ghg-unsafe-run.py` · `block-ghg-pay-api.py`(Bash · Monitor 2건) · `ghg-team-hygiene.py` · `block-ghg-memory-write.py` | PreToolUse | 회사 서버 · DB · 운영 API · 팀 저장소 보호 | 불필요 | 버림 | 회사 저장소·서버 대상. 전역이라 이 저장소 세션에서도 돌지만 대상 글자가 없으면 통과 | 버림 |
| `ghg-docs/_bootstrap` 의 `session_start.py`(SessionStart 6 · SubagentStart 4) · `prompt_router.py`(UserPromptSubmit 1) · `budget_guard.py`(PostToolUse 1) | SessionStart · SubagentStart · UserPromptSubmit · PostToolUse | 회사 문서함 규칙 주입 · 키워드 라우팅 · 주입 예산 검사 | 불필요 | 버림 | `대상레포.txt` 에 이 저장소 0건 → 주입 안 됨 (이 세션에도 실리지 않았음) | 버림 |

## 6. 권한 (`settings.json` 의 `permissions`)

이 프로젝트와 관련된 규칙만 원문으로 싣고(부록), 나머지는 건수만 적는다 (2026-11-17 확정). 관련 여부는 `uv` · `python` · `pytest` · `ruff` · `pyright` · `git` · `gh` · `playwright` · `Chrome` · `launchctl` · `plutil` · `caffeinate` · `pmset` · `WebFetch` · `WebSearch` · `sqlite` · `curl` · `claude` · `jq` · `open` · `defaults` · `security` 낱말로 거른 뒤 하나씩 판단했다.

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| `defaultMode` (`auto`) | 권한 모드 | 분류기가 명령을 심사 | 개발 | 전역 유지 (복사 안 함) | 파이프라인은 `--permission-prompts none` + `--allowedTools` (DESIGN §4.1) | 전역 유지 |
| `allow` 관련 6건 (부록) | 허용 규칙 | 확인 없이 허용 | 개발 | 전역 유지 (복사 안 함) | 파이프라인 도구는 호출 인자로 따로 정함 (D21) | 전역 유지 |
| `allow` 낱말만 걸린 6건 (`claude mcp` 1건, 전역 도구 venv 파이썬 5건) | 허용 규칙 | 전역 도구 실행 허용 | 불필요 | 버림 | 회사 DB 래퍼 · 문서 도구 | 버림 |
| `allow` 나머지 106건 | 허용 규칙 | — | 불필요 | 버림 | 관련 낱말 없음 (건수만) | 버림 |
| `deny` git · gh 41건 (부록) | 거부 규칙 | git 상태 변경 · push · gh 병합 등 차단 | 개발 | 전역 유지 (복사 안 함) | 1절 Git 과 같은 취지 | 전역 유지 |
| `deny` 나머지 29건 | 거부 규칙 | — | 불필요 | 버림 | 관련 낱말 없음 (건수만) | 버림 |
| `ask` 낱말만 걸린 4건 (회사 DB · Redis 래퍼 승인 옵션) | 확인 규칙 | — | 불필요 | 버림 | 회사 DB | 버림 |
| `ask` 나머지 26건 | 확인 규칙 | — | 불필요 | 버림 | 관련 낱말 없음 (건수만) | 버림 |
| `additionalDirectories` 5건 (부록) | 작업 폴더 | 세션이 접근할 추가 폴더 | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |

`uv` · `pytest` · `ruff` · `pyright` · `playwright` · `launchctl` 을 허용하는 규칙은 0건이다. auto 모드에서는 분류기가 판단하므로 지금은 필요 없다. 다른 PC 나 manual 모드에서 쓰게 되면 저장소 `.claude/settings.json` 에 새로 둘 후보다 — 전역에서 옮기는 것이 아니라 새로 만드는 것이라 이 표의 행으로 두지 않았다.

## 7. `settings.json` 의 그 밖의 키

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| `env` 키 2개: `SSH_ASKPASS` · `SSH_ASKPASS_REQUIRE` | 환경변수 | 세션 셸의 ssh 암호 입력 방식 | 개발 | 전역 유지 (복사 안 함) | 파이프라인은 환경변수 화이트리스트라 넘어가지 않음 (DESIGN §4.1). 값은 싣지 않음 | 전역 유지 |
| `model` · `effortLevel` · `modelSettings` (`claude-opus-5-5` 항목) | 모델 설정 | 개발 세션 기본 모델 · effort | 개발 | 전역 유지 (복사 안 함) | 파이프라인은 단계별 전체 모델 ID · effort 를 인자로 넘김 (D25, `config.example.toml` 의 `[agent.steps.*]`) | 전역 유지 |
| `ultracode` · `enableWorkflows` | 기능 스위치 | 워크플로 · Ultracode | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |
| `autoMode` (`allow` 4건 · `environment` 4건) | auto 분류기 설정 | 회사 DB · Redis 조회 상시 승인 등 | 불필요 | 버림 | 회사 업무용 | 버림 |
| `language` · `theme` · `tui` · `autoCompactEnabled` · `switchModelsOnFlag` · `remoteControlAtStartup` · `inputNeededNotifEnabled` · `agentPushNotifEnabled` | 화면 · 알림 설정 | 응답 언어 · 화면 · 알림 | 개발 | 전역 유지 (복사 안 함) | 파이프라인 출력 언어는 프롬프트가 정함 | 전역 유지 |
| `apiKeyHelper` | 인증 | — | 불필요 | 버림 | 키 없음 (최상위 키 17개에 없음). 있으면 구독 대신 API 과금 경로가 될 수 있어 확인한 항목 | 버림 |

## 8. 플러그인

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| 사용자 설치 플러그인 | 플러그인 | — | 불필요 | 버림 | `claude plugin list` 출력 「No plugins installed.」, `settings.json` 에 `enabledPlugins` 키 없음 | 버림 |
| `claude-plugins-official` | 마켓플레이스 | 공식 플러그인 목록 | 불필요 | 버림 | 등록만 돼 있음 (`~/.claude/plugins/known_marketplaces.json`) | 버림 |
| `easel`(MCP `chart`) · `anthropic-skills:*` 15개 · Claude Code 내장 스킬 | 세션 호스트 · claude.ai 계정이 넣는 것 | 차트 · 문서 파일 · 아티팩트 등 | 불필요 | 버림 | `~/.claude` 설정이 아니라 VS Code 확장 · claude.ai 계정 쪽에서 들어옴. `[실측] 2026-11-17` P1: 파이프라인에는 들어오지 않음 — MCP 0(`--strict-mcp-config`), 플러그인은 CLI 내장 `telemetry` 하나였고 `DISABLE_TELEMETRY=1` 뒤 0, 스킬은 CLI 내장 18개만 보이나 Skill 도구가 없어 쓸 수 없음 → `--disable-slash-commands` · `--safe-mode` 는 쓰지 않음 | 버림 |

## 9. MCP 서버

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| `context7` | MCP (user 스코프, http) | 라이브러리 최신 문서 조회 | 개발 | 전역 유지 (복사 안 함) | httpx · pydantic · playwright · typer 사용법 확인에 씀 (전역 「외부 도구 확인」). 파이프라인은 `--strict-mcp-config` 로 MCP 를 받지 않음 (D21) | 전역 유지 |
| `google-sheets` | MCP (user 스코프, stdio) | 구글 시트 읽기 · 쓰기 | 불필요 | 버림 | | 버림 |
| `atlassian` | MCP (user 스코프, http) | 회사 Jira · Confluence | 불필요 | 버림 | 회사 업무용 | 버림 |
| Claude Docs | claude.ai 커넥터 | claude.ai 문서 만들기 · 편집 | 불필요 | 버림 | 전역 「아티팩트를 요청 없이 만들지 않는다」 | 버림 |
| `claude-vscode` | IDE 연결 | 편집기 진단 정보 | 개발 | 전역 유지 (복사 안 함) | VS Code 확장이 자동으로 붙임 | 전역 유지 |
| 프로젝트 스코프 서버 · `.mcp.json` | MCP | — | 불필요 | 버림 | blog-auto 프로젝트 스코프 0개, 저장소 `.mcp.json` 없음. 프로젝트 스코프 서버가 있는 곳은 다른 프로젝트 3곳 | 버림 |

## 10. 참조 문서 (`~/.claude/docs/`) · 도구 (`~/.claude/tools/`)

| 항목 | 종류 | 하는 일 (한 줄) | 이 프로젝트와의 관계 | 제안 조치 | 근거 | 결정 |
| --- | --- | --- | --- | --- | --- | --- |
| `docs/하네스_동작.md` | 참조 문서 | 규칙 로드 확인법 · 훅과 권한의 우선순위 · 서브에이전트가 받는 것 | 개발 | 전역 유지 (복사 안 함) | 02 단계 격리 판단에 씀 (§5 훅 우선순위, §6 서브에이전트) | 전역 유지 |
| `docs/도구_함정.md` | 참조 문서 | 도구별 조용한 실패 | 개발 | 전역 유지 (복사 안 함) | 관련 절은 아래 두 행 | 전역 유지 |
| `docs/도구_함정.md` §3 (한글 CSV 는 BOM, CSV 는 NULL 과 빈 문자열을 구분 못 함) | 참조 문서의 절 | Excel 에서 한글 CSV 가 깨지는 문제 | 개발 | CLAUDE.md 에 규칙으로 반영 | `blog db export --format csv` (DESIGN §7.9) 는 한글 키워드를 냄 → `utf-8-sig` 로 쓰고 NULL 표기를 정해야 함. CSV 훅은 Write/Edit 로 쓴 파일만 고치므로 프로그램 출력에는 걸리지 않음 | 반영 — 01 단계 |
| `docs/도구_함정.md` §6 · §7 (`python3` 두 갈래, 다른 가상환경이 잡힘) | 참조 문서의 절 | 에이전트 셸에 다른 프로젝트의 가상환경이 남는 문제 | 개발 | 전역 유지 (복사 안 함) | `[실측] 2026-11-17` 이 세션의 `VIRTUAL_ENV` 가 `~/Workspace/verify-lab/.venv` 이고 `python3` 도 그쪽. `[실측] 2026-11-17` uv 0.13.8 은 「`VIRTUAL_ENV=…/verify-lab/.venv` does not match the project environment path `.venv` and will be ignored」 경고만 내고 프로젝트 `.venv` 를 썼다. launchd 실행에는 이 변수가 없음 | 전역 유지 |
| `docs/실무_용어.md` | 참조 문서 | 실무 용어 대조표 | 개발 | 전역 유지 (복사 안 함) | | 전역 유지 |
| `tools/playwright` | 도구 (전용 venv) | Chrome for Testing 으로 화면 검증 | 불필요 | 버림 | 이 저장소는 자체 `.venv` 의 playwright + 시스템 크롬 CDP (D60). 섞으면 P5 의 자동화 흔적 비교가 흐려짐 | 버림 |
| `tools/maestro` · `tools/msg` · `tools/pptx` · `tools/xlsx` | 도구 | 모바일 화면 조작 · Outlook 메일 · 파워포인트 · 엑셀 | 불필요 | 버림 | | 버림 |

## 부록 — 권한 규칙 원문 (이 프로젝트 관련분)

`~/.claude/settings.json` 의 `permissions` 에서 그대로 옮겼다 (`jq` 출력, 2026-11-17).

**allow — 관련 6건**

```text
Bash(curl:*)
Bash(jq:*)
Bash(pmset -g *)
Bash(python3:*)
WebFetch
WebSearch
```

**deny — git · gh 41건**

```text
Bash(git commit *)
Bash(git commit)
Bash(git add *)
Bash(git add)
Bash(git rm *)
Bash(git rebase *)
Bash(git merge *)
Bash(git restore *)
Bash(git checkout *)
Bash(git switch *)
Bash(git stash *)
Bash(git cherry-pick *)
Bash(git revert *)
Bash(git tag *)
Bash(git branch -d *)
Bash(git branch -D *)
Bash(git branch -m *)
Bash(git branch -M *)
Bash(git branch --delete *)
Bash(git branch --move *)
Bash(git push:*)
Bash(git -c * push*)
Bash(git -c * reset*)
Bash(git -c * clean*)
Bash(git -c * commit*)
Bash(git -c * add*)
Bash(git -c * rm*)
Bash(git -c * checkout*)
Bash(git -c * switch*)
Bash(git -c * restore*)
Bash(git -c * rebase*)
Bash(git -c * merge*)
Bash(git -c * stash*)
Bash(git -c * cherry-pick*)
Bash(git -c * revert*)
Bash(git -c * tag*)
Bash(git reset:*)
Bash(git clean:*)
Bash(gh pr merge:*)
Bash(gh repo delete:*)
Bash(gh release create:*)
```

**additionalDirectories — 5건**

```text
/Users/yubeen/Workspace
/tmp
/Users/yubeen/.claude
/Users/yubeen/Downloads
/private/tmp
```
