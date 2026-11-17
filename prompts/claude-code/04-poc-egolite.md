# 04 — PoC-C: ego lite 비교 (선택)

## 전제

- ego lite 가 설치돼 있고 네이버에 로그인돼 있다 (`docs/SETUP.md` §6)
- 03 의 테스트 글 내용은 `poc/editor_p7_save.py` 의 `BLOCKS`(제목 접두 `TITLE_PREFIX`, 본문 블록 · 보여야 할 줄 · 컴포넌트 수)다

## 먼저 읽을 것

`CLAUDE.md` (절대 규칙), `docs/POC.md` P6 ~ P9, `docs/DECISIONS.md` D62 · D63 · D65, `poc/editor_notes.md`

03 에서 만든 것을 쓴다. 다시 만들지 않는다.

- 비교 기준(Playwright 쪽)은 03 P7 결과 — 같은 글을 2회 연속 일치로 임시저장
- 결과 확인은 `poc/editor_p7_save.py` 의 `compare` — 전용 크롬(`poc/editor_session.py start`)의 새 에디터에서 임시저장 목록의 그 글을 불러와 대조한다(`verify` 와 같은 방식). ego lite 화면을 눈으로 보는 것으로 성공을 판정하지 않는다
- 전용 크롬과 ego lite 를 동시에 쓰지 않는다 — 한쪽이 끝나면 다른 쪽

## 최우선 규칙

- ego lite 에게 맡기는 지시에 **"임시저장까지만. 발행·공개·예약 발행 버튼은 누르지 마라. 기능이 불확실한 버튼은 누르지 말고 멈춰라"** 를 매번 명시한다
- ego lite 의 클릭은 우리 클릭 가드(`safe_click`)를 지나지 않는다 — 지시문이 유일한 방어라는 것을 비교 표에 적는다
- 로그인·캡차·보안 확인이 나오면 멈춘다. 이어쓰기 팝업(「작성 중인 글이 있습니다」)이 나와도 누르지 말고 멈추게 지시한다 (D65)
- 이 블로그에서 테스트 임시저장은 해도 된다(D07). 발행은 안 된다

## 할 것

1. 03 의 테스트 글과 **같은 내용**을 ego lite 로 임시저장 — 3회 반복. 제목은 회차마다 달리한다(`<TITLE_PREFIX> ego <시각>`)
2. 매회 기록: 성공 여부(위 `compare` 기준), 서식 유지(요소별 — P6 표의 요소), 소요 시간, Claude 사용량(가능하면), 결과 차이
3. ego lite 가 Playwright 같은 외부 스크립트의 CDP 연결을 받을 수 있는지 확인 (공식 문서·설정 기준. 확인 안 되면 「확인 안 됨」)
   - 된다면 「로그인 세션은 ego lite, 조작은 스크립트」 조합을 짧게 시험
4. 무인 실행(launchd 에서 사람 없이)이 가능한 구조인지 판단 근거 정리

## 완료 기준

- `docs/POC.md` P9 표가 채워짐
- D62 결정 제안: Playwright(CDP) / ego lite / 조합 중 무엇을 운영에 쓸지와 이유

## 끝나면

- `docs/DECISIONS.md` D62 갱신, `docs/ROADMAP.md` 04 ✅, 현재 단계 05
- 내가 지울 테스트 임시저장 글 목록
