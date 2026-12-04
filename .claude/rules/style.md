---
paths:
  - "src/blog_auto/style/**"
  - "src/blog_auto/style_packs.py"
  - "style_packs/**"
  - "tests/test_style_*.py"
  - "tests/test_sticker_map.py"
---

# 말투 팩 · 스타일 추출

다루는 것 — 말투(tone) · 글 구조(format) 팩의 원칙, 참고 블로그에서 스타일을 뽑고(`blog style extract`) 재고(`analyze`) 스티커를 확인하는(`stickers`) 도구, 팩을 다듬는 사람 + Claude 의 몫.

여기 없는 것 — 새 팩 만드는 법과 `tone.md` · `sticker_map.json` 형식은 `style_packs/_template/README.md`, 팩 파일을 읽는 코드는 `src/blog_auto/style_packs.py`, 구성 변주 · 글의 흐름은 `.claude/rules/writer.md` 「글의 모양」, 참고 샘플 겹침 검사는 `.claude/rules/gates.md`, 기준 값은 `config/config.toml` 의 `[style]`, 명령 옵션은 `uv run blog style <명령> --help`.

## 팩

- **말투 학습은 필요할 때만** — 추출기(자동) → 개발 세션의 Claude 와 사람이 다듬는다
- **팩은 말투(tone)와 글 구조(format)를 나눈다** — 설정 `[style] tone` · `format_pack`. 왜: 참고한 맛집 블로그(팩 `casual`)는 말투만 참고한다 — 맛집 글 구조는 정보성 글에 맞지 않는다
  - `style_packs/_template/` 새 팩 만드는 법(그 폴더의 README — 이 파일에 합치지 않는다: 새 팩을 만들 사람이 그 폴더에서 보고, README 를 열면 이 파일이 실린다), `default/` 기본 말투 + 글 구조(추출 전에도 동작), `<name>/` 추출 · 다듬은 팩
  - 팩 파일 · 스티커 매핑은 `src/blog_auto/style_packs.py` 가 읽는다 — 작성 · 임시저장 · 스티커 확인이 같이 읽는다
- **참고 샘플은 로컬에만**(`samples/` git 제외) 두고 패턴만 쓴다. 왜: 남의 글 문장을 재사용하지 않게

## 추출

- `blog style extract` (`style/extract.py`)
  - **빈 임시 프로필(로그인 없음)의 일반 크롬**, 화면 390 × 844. 아무것도 누르지 않는다 — 블로그가 아닌 호스트(로그인 · 보안 확인 등)로 넘어가면 남은 글을 읽지 않고 멈추고 마지막 화면을 실행 폴더에 남긴다. 전용 프로필은 내 스티커 패널을 볼 때만 쓴다. 왜: 남의 글을 연달아 읽는 행동을 내 계정과 떼고, 로그인된 브라우저에 디버깅 포트가 열리는 시간을 줄인다. 공개 글은 로그인 없이 읽힌다. 헤드리스는 UA 에 남아 쓰지 않는다(위장 패치를 하지 않으므로 — `.claude/rules/browser.md` 「브라우저」)
  - 글 목록은 RSS `https://rss.blog.naver.com/<ID>.xml`(최근 50편까지, `[실측] 2026-11-19`)의 최근 N편, 글은 모바일 주소 `https://m.blog.naver.com/<ID>/<글번호>`
    - `--urls` 파일은 PC · 모바일 · `PostView` 형식 주소를 받는다. 글 화면은 load 뒤에 본문 · 글꼴이 늦게 그려져 읽기 전에 몇 초(`SETTLE_SECONDS`) 기다린다 (`[실측] 2026-11-19` — 그때 시험은 4초)
  - **캡처보다 HTML(본문 블록 구조)**: 본문은 `.se-main-container` 가 정확히 1개일 때만 읽고(아니면 사유를 남기고 건너뜀) 직속 `.se-component` 를 순서대로. 종류는 클래스(`COMPONENT_TYPES`), 모르는 것은 `other` 와 원래 클래스. 줄은 `p.se-text-paragraph`, 빈 줄은 `​` 뿐인 줄, 줄마다 390px 에서 접힌 줄 수. 스티커는 `a.__se_sticker_link` 의 `data-linkdata` → `<packCode>-<seq>`(에디터 이름표 형식). 왜: 스티커 위치 · 종류를 정확히 얻는다 — `[실측] 2026-11-19` 30편에서 컴포넌트 · 줄 · 빈 줄 · 정렬과 스티커를 HTML 에서 모두 읽었다(스티커 250개 중 식별 못 한 것 0)
    - 종류 표의 소제목 · 구분선 · 표 · 링크 카드는 에디터 클래스를 옮긴 것이다 — 글 화면에서는 아직 보지 못했다(미검증). 그림만 든 줄(협찬 표시 등)은 글자 줄도 빈 줄도 아니다 (`[실측] 2026-11-19`)
    - 글 화면 스티커의 `packCode` 를 에디터 이름표 `<팩>-<순번>` 으로 바꿀 수 있는 것은 스티커 그림 주소 `<팩>/original_<순번>` 이 글 화면과 에디터 패널에서 같아서다 (`[실측] 2026-11-19`)
  - 결과: `style_packs/<팩>/samples/<글번호>.json` + 본문 원문 `<글번호>.html`(+ `--screenshot` 이면 `.png`) — 원문을 남겨 다시 방문 없이 다시 뽑는다. **git 제외**. 이미 있는 글은 다시 방문하지 않는다. 글 사이 대기는 설정 `[style] extract_wait_seconds_min ~ max`. 실행 기록은 `runs`(STYLE_EXTRACT) · `run.jsonl`

## 분석 · 다듬기

- `blog style analyze` → `profile.json`(커밋 — 숫자 · 어미 형태 · 스티커 식별자만. 참고 블로그의 ID · 글번호는 넣지 않는다 — 공개 저장소에서 그 블로그로 이어진다) · `samples/sticker_contexts.json`(스티커 앞뒤 줄 원문, git 제외) (`style/analyze.py`)
  - 본문은 글 블록(`se-text`)의 글자 줄, 블록은 빈 줄 사이의 줄 묶음(우리 `paragraph` 블록에 해당). 재는 값과 그 정의는 `profile.json` 의 `definitions`
    - kiwi 는 문장 끝 「~음 · ~함」을 종결어미 「음」 · 「ㅁ」으로 준다(개조식 끝말). `compatible_jamo` 로 받침 어미를 호환 자모(「ᆸ니다」 → 「ㅂ니다」)로 받고, 끝의 기호(`S*` — 마침표 · ㅋㅋ · ~)와 이모지(`W_*`)는 끝말에서 뺀다 (`[실측] 2026-11-19`)
- `blog style stickers --name <팩>` — 전용 프로필로 글쓰기 화면에 들어가 매핑한 스티커가 내 패널에 정확히 하나씩 있는지(`Editor.check_stickers`, 임시저장과 같은 길)와 내 팩 목록 · 팩마다 패널 화면. 글은 쓰지 않는다 (`style/stickers.py`)
- 사람 + Claude Code 가 `profile.json` 과 샘플을 보고 `tone.md`, `sticker_map.json` 을 작성 (`style_packs/_template/README.md`). 내 패널에 없는 팩(OGQ 마켓 스티커 등)은 매핑하지 않는다 — 원본에서는 스티커의 위치 · 빈도 · 감정만 가져온다
- `casual` 팩은 원본의 해요체 · 합쇼체 섞임(약 55 : 45)을 가져오지 않고 해요체로 통일한다. 왜: 책 「어떤 문체든 처음부터 끝까지 통일」(사용자) — `[실측] 2026-11-30` 임시저장된 28편 중 27편이 두 문체를 섞었다(문장 2,061개 중 해요체 1,354 · 합쇼체 515)
- 참고 샘플은 작성 검사의 「참고 샘플 겹침」이 대조한다 (`.claude/rules/gates.md` 「검사」)
