# 11 — 노출 모니터링 + 자동 감속

## 전제

발행된 글이 몇 편 이상 있다 (모니터링할 대상이 있어야 한다).

## 먼저 읽을 것

`CLAUDE.md`, `docs/DESIGN.md` §6.1(`exposure_checks`)·§7.10, `docs/DECISIONS.md` D85

## 목표

발행된 글이 검색에서 빠지는지 확인하고, 누락이 늘면 다음 실행의 편수를 자동으로 줄이고 알린다.

## 할 것

1. **발행 감지**: 블로그 RSS 를 읽어 `posts` 와 제목으로 매칭 → `PUBLISHED_URL`, `PUBLISHED_AT`, 상태 `PUBLISHED`
   - RSS 주소 형식을 먼저 확인한다 (설정의 블로그 ID 로 실제 요청). 기존 블로그를 개편해 쓰므로(D07) 예전 글도 RSS 에 섞여 나온다
   - 제목을 내가 고쳐서 발행하면 매칭이 안 될 수 있다 → 유사도 매칭 + 못 찾은 글은 요약 알림에 표시
2. **노출 확인**: 발행 후 `min_age_days` ~ `max_age_days` 인 글을 검색 API(블로그)로 제목·키워드 검색 → 내 글 링크가 상위 N 안에 있는지 → `exposure_checks`
3. **실효 편수 계산**: DESIGN §7.10 규칙. 저장하지 않고 매 실행 계산. 감속이 걸리거나 풀리면 알림
4. **연결**: `blog run` 첫 단계로 실행, `blog monitor` 단독 명령
5. **테스트**: 매칭, 감속 계산(경계값), RSS·검색 응답 fixtures

## 완료 기준

- 실제 발행 글로 `blog monitor` 실행 → 결과 표를 나에게 보여준다
- 전체 검사 통과

## 끝나면

- `docs/DESIGN.md` §7.10 갱신, 기준값을 정했으면 `docs/DECISIONS.md` D85 메모
- `docs/ROADMAP.md` 11 ✅
