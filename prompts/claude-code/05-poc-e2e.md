# 05 — PoC-D: 이미지 렌더 + 1편 E2E 사용량 → 하루 편수

## 먼저 읽을 것

`CLAUDE.md`, `docs/DESIGN.md` §7.2·§7.4·§8, `docs/POC.md` P10·P11, `agent/prompts/*.md`, `style_packs/default/`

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
   - 결과를 `poc/out/images/` 에 두고 나에게 보여준다 (SVG 품질은 내가 판단)
3. **P11 E2E** (`poc/e2e.py`, 운영 코드 아님)
   - 키워드는 내가 정한다 (물어볼 것)
   - `agent/prompts/research.md` → `write.md` 로 2단계 호출, `style_packs/default` 사용
   - 최소한의 검사(출처 URL 실재, 금지 표현)와 조립(`post.json`, `preview.html`)
   - 03 의 PoC 코드로 임시저장
   - 단계별 모델·effort·토큰·비용·시간을 표로
   - **실행 직전과 직후에 나에게 Claude 사용량 화면 수치를 물어본다** (프로그램으로는 남은 한도를 읽을 수 없다)
4. 결과로 하루 편수 후보 2~3개와 근거를 제시 → 내가 고른다

## 하지 않을 것

- 운영용 writer·gates 완성 (07 단계)

## 완료 기준

- `docs/POC.md` P10·P11 기록, D41(SVG 일러스트) 결정 제안
- 하루 편수 결정 → `config/config.example.toml` 의 `daily_drafts` 와 `docs/DECISIONS.md` D84 갱신
- 임시저장된 E2E 글 1편 (내가 검토)

## 끝나면

- `docs/ROADMAP.md` 05 ✅, 현재 단계 06
- 프롬프트 초안에서 고칠 점을 `agent/prompts/` 에 반영하거나 목록으로 남긴다
