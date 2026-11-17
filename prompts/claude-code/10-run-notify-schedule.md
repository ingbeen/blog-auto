# 10 — 전체 실행 · 알림 · 스케줄

## 전제

`.env` 에 텔레그램 봇 토큰과 chat id 가 있다. 하루 편수(`daily_drafts`)가 정해져 있다 (05 단계).

## 먼저 읽을 것

`CLAUDE.md`, `docs/DESIGN.md` §7.8·§7.9·§9, `docs/DECISIONS.md` D80~D86

## 목표

`blog run` 한 번으로 수집 → 선정 → 글마다 작성·검사·이미지·조립·임시저장 → 텔레그램 요약까지. launchd 로 매일 00:00 (설정값) 실행.

## 할 것

1. **오케스트레이션** `run.py` — DESIGN §7.9
   - 사전 점검(과금 가드, 키 파일, 설정), 동시 실행 잠금(`flock`, 잠금 파일은 지우지 않는다)
   - `runs` 시작 기록 → 단계 실행 → 끝 기록. 끝 기록이 없으면 중단된 실행으로 본다
   - 실패 갈래별 대응(DESIGN §9): `limit` 남은 글 중단, `auth`·가드 전체 중단 + 긴급 알림, `quality` 재작성 1회 후 건너뜀, `other` 재시도 후 건너뜀
   - `daily_drafts = 0` 이면 `--trigger schedule` 실행을 거부
2. **알림** `notify/`
   - 텔레그램 `sendMessage` (httpx), 조용한 시간이면 `disable_notification`
   - 평일 00~08시, 토·일·공휴일(`holidays` KR) 00~10시 — 설정값
   - 요약 메시지 형식: 날짜, 저장한 글(제목·형식·키워드), 건너뛴 글(사유), 사용량 합계, 실패 갈래. 길면 나눠 보냄. 마스킹 적용
   - `blog notify test` (지금 시각 기준 무음 여부도 출력)
3. **스케줄** `blog schedule install / status / remove` — DESIGN §7.9
   - plist 를 생성하기 전에 **내용을 보여주고 승인받는다**
   - 해제는 `bootout` + `disable` 둘 다, 상태는 `print` 와 `print-disabled` 로 따로
4. **백업**: `blog run` 시작 시 주 1회 `blog db backup` (설정)
5. **테스트**: 조용한 시간 판정(평일·주말·공휴일 경계), 실패 갈래별 흐름(에이전트·브라우저 가짜), 잠금, 요약 메시지 생성

## 완료 기준

- 나와 함께 `blog run --count 1 --trigger manual` 실제 실행 → 임시저장 + 텔레그램 수신 확인
- `blog schedule install` → `status` 확인 (다음 00:00 실행 후 로그를 함께 본다)
- 전체 검사 통과

## 끝나면

- `docs/DESIGN.md` §7.8·§7.9 갱신
- `docs/ROADMAP.md` 10 ✅, 현재 단계 11
