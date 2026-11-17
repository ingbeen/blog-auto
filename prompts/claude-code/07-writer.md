# 07 — 글 작성: 선정·리서치·작성·검사·이미지·조립

## 먼저 읽을 것

`CLAUDE.md`, `docs/DESIGN.md` §6.2·§7.2~§7.5·§8·§9, `agent/prompts/*.md`, `agent/rules/*`, `style_packs/default/`, `docs/POC.md` P2·P10·P11 결과

## 목표

`blog write --keyword K --no-save` 로 검사를 통과한 글 패키지(`post.json`, `preview.html`, 이미지)가 실행 폴더에 만들어진다.

## 할 것

1. **모델** `models.py`: DESIGN §8 (`Source`, `Block` 판별 유니온, `PostDraft`, `PostPackage`, `Research`, `SelectResult`, `Illustration`). `--json-schema` 는 모델에서 생성
2. **단계** `writer/`
   - 선정(실행당 1회), 리서치, 작성, 재작성(검사 실패 시 1회), 일러스트(선택)
   - 프롬프트는 `agent/prompts/*.md` 를 jinja2 로 채운다. 파일 머리의 변수 목록과 코드가 맞는지 테스트
   - 단계별 모델·effort·도구·예산 상한은 설정에서
   - 리서치와 작성은 별도 세션. 작성 단계에는 도구를 주지 않는다
3. **검사** `gates/`: DESIGN §7.3 전부. 게이트는 값을 받아 사유 목록을 돌려주고 예외를 올리지 않는다
   - 출처 실재: HEAD 가 404 등이면 GET 으로 재확인. 확인 호출은 실패 후보에만
   - 금지 표현은 `agent/rules/banned_phrases.toml` 을 프롬프트와 게이트가 **같이** 읽는다
   - 유사도: 최근 내 글(DB의 post.json들)과 `style_packs/*/samples/` (있으면)
4. **이미지** `images/`: PoC(P10) 결과를 운영 코드로. 차트 데이터는 수집 지표·ECOS·Research 수치만
5. **조립**: `post.json`, `preview.html` (에디터와 비슷하게 보이는 간단한 HTML)
6. **기록**: `posts`, `agent_calls` 테이블, 실행 폴더(DESIGN §6.2), 에이전트 원문
7. **CLI**: `blog write --keyword K [--format] [--tone] [--no-save]`, `blog write --pick N`
8. **테스트**: 게이트 단위 테스트를 촘촘하게 (특히 경험 꾸며내기·투자 권유·숫자 출처). 에이전트는 가짜로 바꿔 단계 흐름 테스트

## 하지 않을 것

- 임시저장 연결 (08 단계) — 이번엔 `--no-save` 만

## 완료 기준

- 실제로 정책·경제·재테크 키워드 각 1개씩 `--no-save` 실행 → 결과를 나에게 보여준다 (`preview.html` 경로, 검사 결과 요약, 단계별 사용량)
- 일부러 금지 표현을 넣은 가짜 응답으로 재작성 경로가 동작함을 테스트로 확인
- 전체 검사 통과

## 멈추고 물어볼 때

- 프롬프트를 크게 바꿔야 할 때 (변경안을 보여주고 승인받기)
- 게이트 기준값(유사도·길이·상투어 개수)을 정해야 할 때

## 끝나면

- `docs/DESIGN.md` §7.2~§7.5·§8 을 실제 구현에 맞게 수정
- `docs/ROADMAP.md` 07 ✅, 현재 단계 08
