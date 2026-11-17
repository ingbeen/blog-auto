# 09 — 스타일 추출기 + 스타일 팩

## 먼저 읽을 것

`CLAUDE.md`, `docs/DESIGN.md` §7.7, `docs/DECISIONS.md` D50~D53, `style_packs/_template/README.md`, `style_packs/default/`

## 배경

- 말투 학습은 **필요할 때만** 한다. 추출은 프로그램이, 말투 정리는 나와 이 세션이 함께 한다
- smy375 는 **맛집 블로그**다. 이번 블로그는 정책·경제·재테크 정보성 글이라 **말투(tone)만** 가져오고 글 구조(format)는 가져오지 않는다
- 다른 블로그도 참고할 수 있다. 추출 샘플은 로컬에만 두고(git 제외) **패턴만** 쓴다. 문장을 재사용하지 않는다

## 할 것

### A. 추출기 (운영 코드)
1. `blog style extract --name <팩> (--blog-id <ID> --count <N> | --urls <파일>)`
   - 전용 크롬(브라우저 계층 재사용)으로 글을 열어 본문을 **블록 순서대로** 추출: 문단(줄바꿈 유지)·소제목·인용·구분선·이미지·스티커(팩·번호 등 식별 정보)·표·링크
   - 먼저 글 1~2편으로 DOM 구조를 확인하고 셀렉터를 정한다 (스크린샷과 함께 나에게 보여준다)
   - 결과: `style_packs/<팩>/samples/<글ID>.json` (+ `--screenshot` 옵션)
   - 글 사이에 사람 속도 대기
2. `blog style analyze --name <팩>` → `style_packs/<팩>/profile.json`
   - 종결어미 분포, 문장·문단 길이, ㅋㅋ·ㅎㅎ·ㅠㅠ·이모지 빈도(1,000자당), 줄바꿈 밀도
   - 스티커: 글당 개수, 위치(도입/중간/마무리), 직전 문장 (감정 분류는 C 에서)
3. 테스트: 저장된 샘플 JSON 으로 분석 함수 테스트

### B. smy375 추출
- `blog style extract --name smy375 --blog-id smy375 --count 30` (개수는 나와 정한다) → `analyze`

### C. 스타일 팩 정리 (대화형)
- `profile.json` 과 샘플을 보고 나와 함께 `style_packs/smy375/tone.md` 와 `sticker_map.json` 을 쓴다
  - `_template/README.md` 의 형식을 따른다
  - 정보성 글에 맞게 **강도 조절**(예: ㅋㅋ 빈도 상한)을 tone.md 에 명시
  - `sticker_map.json`: 감정 → 실제 스티커 식별 정보 (08 단계 입력 방식과 맞춘다)
- `formats/` 는 만들지 않는다 (default 팩의 정보성 구조를 쓴다)
- 설정 `[style] tone = "smy375"` 으로 바꿔 `blog write --no-save` 1편 → 나와 비교 검토

## 완료 기준

- 추출·분석 명령 동작, smy375 팩 완성, 비교 결과 내가 확인
- `.gitignore` 로 `samples/` 가 커밋되지 않음
- 전체 검사 통과

## 끝나면

- `docs/DESIGN.md` §7.7 확정 내용, `docs/DECISIONS.md` D52 갱신
- `docs/ROADMAP.md` 09 ✅, 현재 단계 10
