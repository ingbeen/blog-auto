# 02 — PoC-A: 에이전트 격리·인증·JSON 응답·사용량

## 먼저 읽을 것

`CLAUDE.md`, `docs/DESIGN.md` §4·§9, `docs/POC.md` P1~P4, `agent/prompts/system.md`

## 목표

파이프라인의 `claude -p` 호출 계층을 **운영 코드로** 만들고(`src/blog_auto/agent/`), PoC 로 P1~P4 를 확인한다.

## 할 것

1. **호출 계층** `agent/invoke.py` — DESIGN §4.1·§4.2 대로
   - 인자 구성은 실행과 분리된 순수 함수 (테스트 가능하게)
   - 세션 ID 는 미리 만든 UUID, 프롬프트는 표준 입력, `cwd=<repo>/agent`
   - 환경변수는 화이트리스트만. 토큰은 실행 시점에 키 파일에서 읽는다
   - 과금 가드를 가장 먼저 호출
   - 응답 파싱은 관대하게: `structured_output` 우선, 없으면 `result` 에서 바깥 `{...}`. `is_error` 확인. 원문 보존
   - 사용량 성분을 그대로 반환 (합계만 남기지 않는다). 실패해도 stdout 에 응답이 있으면 쓴 양을 함께 반환
   - 단계별 모델·effort·도구·예산 상한·턴 상한은 호출하는 쪽이 넘긴다 (설정에서 읽음)
2. **실패 분류** `agent/failures.py` — DESIGN §9 의 초기 패턴. 모르는 것은 `other`
3. **단위 테스트**: 인자 구성, 환경 화이트리스트(특히 `ANTHROPIC_API_KEY` 가 절대 넘어가지 않음), 파싱(코드펜스·군말·`is_error`·객체 응답), 실패 분류
4. **PoC 스크립트** (`poc/agent_*.py`) 로 실제 실행
   - P1: `claude auth status` + `stream-json` 한 번 → `system/init` 저장·분석
   - P2: append vs replace 비교 (같은 짧은 리서치 요청, 각 2회)
   - P3: pydantic 모델 → `--json-schema` 왕복, 예산 초과 응답 원문 확보 (`--max-budget-usd` 를 아주 작게)
   - P4: launchd 1회성 테스트 — **plist 를 등록하기 전에 내용을 보여주고 승인받는다.** 끝나면 `bootout` + plist 삭제
   - 결과 원문은 `poc/out/` (git 제외)
5. `docs/POC.md` P1~P4 표 채우기, D27 결정 제안

## 하지 않을 것

- 리서치·작성 프롬프트 본격 튜닝 (07 단계)
- 전역 `~/.claude` 수정

## 완료 기준

- P1: 격리 확인 (도구·MCP·플러그인·전역 지시 흔적)
- P3: 모델 검증 통과, 사용량 기록
- P4: launchd 에서 성공
- 전체 검사 통과

## 멈추고 물어볼 때

- 전역 설정이 새어 들어오는 흔적이 보일 때 (원인 후보와 막는 방법을 제시)
- replace 방식이 동작하지 않거나 품질이 확연히 다를 때
- 인증이 실패할 때 (토큰 재발급이 필요한지)

## 끝나면

- `docs/POC.md` 기록, `docs/DECISIONS.md` D21·D27 상태 갱신
- 실측한 실패 문구를 `failures.py` 패턴에 추가
- `docs/ROADMAP.md` 02 ✅, 현재 단계 03
