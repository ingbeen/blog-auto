---
paths:
  - "src/blog_auto/writer/assemble.py"
  - "src/blog_auto/writer/emphasis.py"
  - "src/blog_auto/models.py"
  - "tests/test_writer_emphasis.py"
  - "tests/test_models.py"
---

# 글 패키지 — 조립 · 모델

다루는 것 — 검사를 통과한 원고를 임시저장의 유일한 입력(글 패키지, `post.json`)으로 조립하는 규칙(강조 · 뺀 블록 · 그림 번호 · 출처 · 사람에게 보이는 위치)과, 응답 · 패키지 모델에서 코드만 봐서는 알 수 없는 계약.

여기 없는 것 — 모델의 칸은 `src/blog_auto/models.py`(`--json-schema` 의 정본), 이미지를 그리는 법은 `.claude/rules/images.md` · `.claude/rules/photo.md`, 임시저장은 `.claude/rules/save.md` 「저장 순서」, 기준 값은 `config/config.toml` 의 `[writer]`.

## 조립

검사를 통과한 `PostDraft` + 일러스트 → `PostPackage`(`post.json`). 미리보기는 만들지 않는다 (`.claude/rules/writer.md` 「남기는 것과 상태」). 모델은 `src/blog_auto/models.py` (아래 「글 패키지 모델」).

- **강조**: 조립 직전 `writer/emphasis.py` 가 문단의 강조 조각을 고른다 — 그 문단의 한 줄 안에 그대로 있는 조각만, 한 문단에 하나, 글당 굵게 `emphasis_bold_max` · 강조색 `emphasis_accent_max`(조각 `emphasis_accent_chars_max` 자 이내), 넘으면 글 순서대로 앞의 것. 소제목 · 표 · 목록 · 고지문에는 넣지 않는다. 버린 조각은 `gate.json` 의 `emphasis_dropped` 에만 남기고 재작성하지 않는다 — 본문 글자는 바꾸지 않아 검사 · 저장 전 대조와 무관하다
  - 왜: 「중요한 부분만 강조, 너무 많거나 색감이 중구난방이면 안 된다」 — 굵게와 강조색 한 가지(설정 `[writer] emphasis_accent_color`)만 쓰고 밑줄 · 형광펜은 쓰지 않는다. 밑줄은 모바일에서 링크처럼 보이고 굵게와 역할이 겹친다. 강조색은 흰 바탕 대비가 웹 접근성 기준 4.5:1 미만이면 설정 검사가 시작을 거부한다(`CONTRAST_MIN` — 참고 블로그의 `#ff5f45` 는 3.01:1). 색은 블로그 강조색과 같은 브랜드 초록이다 — 책의 「포인트 색은 한두 가지」와 브랜드 색 하나(사용자). 본문 글자를 그대로 두면 숫자 · 길이 · 유사도 검사와 저장 전 대조가 바뀌지 않는다. 굵게는 「한 줄 안」만 지키고 글자 수 상한은 두지 않는다 — 요약 한 문장을 통째로 굵게 할 수 있게
- 그리지 못한 일러스트 블록(검사 실패 · 호출 실패)과 만들지 못한 · 확인을 끝내 통과하지 못한 생성 사진 블록은 빼고 조립한다 — 이미지 블록은 왼쪽 정렬 문단 바로 뒤에만 와서 빼도 블록 순서 규칙이 깨지지 않는다. 일러스트 블록의 대체 텍스트는 그림 쪽 설명으로 바꾼다
- `images` 는 블록 번호(뺀 뒤의 번호) → 그림 상대 경로(PNG, 생성 사진은 JPEG), 제목 카드는 `title_card`. 제목 카드는 본문 맨 앞의 첫 이미지라 에디터에서 「대표」가 된다(`[실측] 2026-11-18`)
- `sources` 는 블록이 가리킨 리서치 출처만(리서치 순서) — 본문에는 보이지 않는다(`.claude/rules/writer.md` 「글의 모양」)
- 사람이 보는 검토 항목 · 가독성 알림의 위치는 블록 번호가 아니라 바로 앞 소제목(「소제목 「…」 아래」, 첫 소제목 앞은 「도입부」), 검토 항목의 종류는 우리말(오해 소지 · 과장 · 단정 · 근거 없음 · 자료와 다름 · 출처 틀림 · 주제 정책 위반) — `gates/location.py` · `writer/review.py`. 왜: 블록 번호는 0부터 세고 스티커 · 표 · 소제목도 한 칸이라 에디터 화면의 위치와 맞지 않았다 (`.claude/rules/notify.md` 「알림」). 재작성 AI 에게 넘기는 사유는 블록 번호 · 영어 코드 그대로 — 그 AI 는 번호로 고칠 자리를 찾는다
- 검사에 끝내 걸린 글은 패키지를 만들지 않는다

`PostPackage` 는 임시저장 단계의 **유일한 입력**이다. 사람이 `post.json` 을 고친 뒤 `blog save` 로 다시 저장할 수도 있다.

## 글 패키지 모델

모델의 정본은 `src/blog_auto/models.py` 다 — `--json-schema` 에 넘기는 스키마도 거기서 만든다. 손으로 따로 쓰지 않는다. 여기에는 코드만 봐서는 알 수 없는 계약만 둔다.

| 모델 | 쓰는 곳 | 계약 |
| --- | --- | --- |
| `SelectResult` | 선정 응답 | 후보 id 로 돌려받는다(`.claude/rules/agent.md` 「AI 를 쓰는 자리」). 제외 사유는 코드(`policy` · `recent_duplicate` · `similar_to_selected` · `hard_to_verify`) + 짧은 메모 |
| `Research` (`Source` · `Fact`) | 리서치 응답 | `Fact.as_of` 는 그 정보의 기준일 — 바뀌는 정보는 필수(프롬프트). `conflicts` 의 숫자는 바로잡는 문장에 쓸 수 있고 `unverified` 는 본문에 넣지 않는 것이 기본(`.claude/rules/gates.md` 「검사」) |
| `Block` 9종 · `PostDraft` | 작성 · 재작성 응답 | 블록은 **판별 유니온이 아니라 일반 유니온(anyOf)** — `Field(discriminator=)` 는 스키마에 discriminator 키워드를 넣어 CLI 가 「strict mode: unknown keyword」로 거부한다(`[실측] 2026-11-18`). `PostDraft` 에는 출처 목록이 없다 — 블록의 `source_ids` 가 리서치 출처 id 를 가리키고 패키지의 출처는 코드가 그 id 만 골라 채운다(아래). 블록마다 `text_lines()` 가 독자가 읽는 글자(표 칸 · 캡션 포함)를 주고 검사들이 이것을 본다. 문단의 `emphasis`(강조 조각, 위 「조립」) · 인용구의 `style` 은 응답 스키마에서 필수다 — 칸이 없는 옛 모양은 읽지 않는다 — 호환을 지우기 전에 옛 패키지를 옮긴다. 왜: 최근 글 대조(`load_recent`)가 읽지 못한 글을 조용히 건너뛰어, 옮기지 않고 호환을 지우면 그 글들이 유사도 대조에서 빠진다 |
| `FactCheck` (`Finding` · `NumberReview`) | 검증 응답 | `block_index` 는 넘겨 준 번호, 제목 · 요약 · 태그면 -1. `number_reviews` 는 넘겨 준 숫자 id 마다 `unsupported` · `idiom` · `structure` — 스크립트는 뒤 둘만 통과로 받는다(`.claude/rules/gates.md` 「검사」). 판정은 `verdict` 가 아니라 `must_fix` 개수로 한다 |
| `Illustration` | 일러스트 응답 | `alt` 가 일러스트 블록의 대체 텍스트를 대신한다 |
| `PostPackage` | 조립 결과 · 임시저장 입력 | `PostDraft` + 블록이 가리킨 출처 · 키워드 · 형식 · 검색 의도 · 글 주제(`theme` — 선정이 고른 것, null 이면 카테고리의 주제분류 그대로) · 말투 · 구성 변주 · `images`(블록 번호 → 그림 — PNG, 생성 사진은 JPEG, 제목 카드는 `title_card`) · 제목 카드 색(`title_card_palette`, `.claude/rules/images.md` 「제목 카드」) · 만든 시각. 제목 카드 색이 없는 옛 패키지는 그때의 유일한 색으로 옮겼다 — 까닭은 위 `Block` 줄과 같다. 글 주제가 없는 옛 패키지와 옛 `select.json` 의 선정은 옮기지 않고 null 로 읽는다(기본값) — 그 글들은 카테고리의 주제분류로 저장돼 null 이 뜻 그대로다 |

- **작성 응답(`PostDraft`)에 출처 목록을 두지 않는다**. 왜: 에이전트가 옮겨 적는 것을 막는 원칙(`.claude/rules/agent.md` 「응답 처리」)과 같다 — 작성이 출처를 다시 옮겨 적으면 「리서치에 없는 출처」 실패 갈래가 따로 생겼다
