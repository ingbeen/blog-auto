# 05 — PoC-D: 이미지 렌더 + 1편 E2E 사용량 → 하루 편수

## 먼저 읽을 것

`CLAUDE.md`, `docs/DESIGN.md` §7.2·§7.4·§7.6·§8, `docs/POC.md` P6 ~ P8 · P10 · P11, `docs/DECISIONS.md` D45 · D63 · D65, `poc/editor_notes.md`, `agent/prompts/*.md`, `style_packs/default/`

01 ~ 03 에서 만든 것을 쓴다. 다시 만들지 않는다.

- 에이전트 호출 · 실패 분류 · 사용량: `agent.invoke` (02)
- 전용 크롬: `blog_auto.browser.chrome` — `chrome_session`(띄움 → CDP 연결 → `Browser.close`), 실험하는 동안 띄워 두기는 `poc/editor_session.py start|stop|status`
- 클릭: `blog_auto.publisher.guard` 의 `safe_click`(이름표) · `safe_click_text`(제목 · 본문 글 영역) — 모든 클릭은 이것만
- 에디터 입력 · 대조 · 저장 · 확인: `poc/editor_p6_try.py`(합성 붙여넣기 · 파일 붙여넣기 · 키 입력 도우미) · `poc/editor_p7_save.py`(`build` → `save` → `verify` 흐름과 `compare`). E2E 임시저장은 이 흐름을 `post.json` 의 블록에 맞춰 쓴다
- 요소별 입력 방식은 D63, 표는 기본 에디터 표(D45) — 표 이미지 템플릿은 `render="image"` 블록에만 쓴다

## 최우선 규칙

- 누르는 것은 임시저장까지다. 발행 · 공개 · 게시 · 예약 발행은 누르지 않는다
- 임시저장은 누르기 «전»에 에디터의 제목 · 본문을 `post.json` 과 대조한다. **E2E 글의 첫 임시저장은 대조 결과와 스크린샷을 나에게 보여 주고 승인받은 뒤** 누른다
- 이어쓰기 팝업(「작성 중인 글이 있습니다」)이 뜨면 누르지 않고 멈춘다 (D65)
- 크롬 창을 앞으로 가져오지 않는다(`bring_to_front` 금지) — `[실측] 2026-11-17` 03 P6 에서 내가 다른 앱에 치던 글자가 에디터로 들어갔다
- 디버깅 포트를 연 크롬은 실험하는 동안만 띄우고 끝나면 닫는다

## 목표

1. 이미지 4종 렌더 방식 확정 (P10)
2. 키워드 1개로 리서치 → 작성 → 이미지 → 조립 → 임시저장을 한 번 돌려 **1편당 사용량** 측정 (P11)
3. 그 결과로 나와 함께 **하루 편수** 결정

## 할 것

1. **폰트**: 무료 한글 폰트(예: Pretendard, OFL)를 `assets/fonts/` 에 넣고 라이선스 파일도 함께
2. **P10 이미지**
   - `templates/table.html`, `templates/title_card.html` → 전용 크롬 렌더 → 스크린샷 PNG (`@font-face` 로 번들 폰트)
   - matplotlib 차트 (번들 폰트)
   - `claude -p`(도구 없음)로 SVG 일러스트 3개 → 검증(파싱, `<script>`·외부 참조 없음) → PNG
   - 결과를 `poc/out/images/` 에 두고 나에게 보여준다 (SVG 품질은 내가 판단). 파일 이름에 실행 시각을 넣어 다시 돌려도 앞 결과가 남게 한다
   - 에디터는 첫 이미지를 자동으로 「대표」(썸네일)로 잡는다(03 P6) — 제목 카드를 첫 이미지로 넣는다
3. **P11 E2E** (`poc/e2e.py`, 운영 코드 아님)
   - 키워드는 내가 정한다 (물어볼 것)
   - `agent/prompts/research.md` → `write.md` 로 2단계 호출, `style_packs/default` 사용
   - 최소한의 검사(출처 URL 실재, 금지 표현)와 조립(`post.json`, `preview.html`)
   - 03 의 PoC 코드로 임시저장
   - 단계별 모델·effort·토큰·비용·시간을 표로
   - **실행 직전과 직후의 5시간 · 7일 한도 사용률을 프로그램이 읽어 기록한다** — `stream-json` 의 `rate_limit_event` (`docs/POC.md` P11). 사용량 화면 수치는 묻지 않는다 (2026-11-18 결정)
4. 결과로 하루 편수 후보 2~3개와 근거를 제시 → 내가 고른다

## 하지 않을 것

- 운영용 writer·gates 완성 (07 단계)
- 운영용 publisher 완성 (08 단계)

## 멈추고 물어볼 때

- 로그인 화면 · 캡차 · 보안 확인, 이어쓰기 팝업이 보일 때 — 누르지 않는다
- 누를 요소가 0개이거나 2개 이상일 때(가드가 멈춤), 임시저장 전 대조가 다를 때
- `post.json` 의 블록 중 03 에서 시험하지 않은 모양(예: 이미지 캡션, 표 셀 정렬)이 나올 때 — 넣는 법을 먼저 제안

## 완료 기준

- `docs/POC.md` P10·P11 기록, D41(SVG 일러스트) 결정 제안 — 에디터 이미지의 「AI 활용 설정」을 일러스트에 켤지도 함께
- 하루 편수 결정 → `config/config.example.toml` 의 `daily_drafts` 와 `docs/DECISIONS.md` D84 갱신
- 임시저장된 E2E 글 1편 (내가 검토)

## 끝나면

- `docs/ROADMAP.md` 05 ✅, 현재 단계 06
- 프롬프트 초안에서 고칠 점을 `agent/prompts/` 에 반영하거나 목록으로 남긴다
- 내가 지울 테스트 임시저장 글 목록을 알려준다
