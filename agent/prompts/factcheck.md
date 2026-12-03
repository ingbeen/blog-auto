{#
변수:
  today             오늘 날짜
  keyword, format, search_intent
  research_json     리서치 결과 (Research)
  draft_json        검증할 글 (PostDraft) — 블록마다 index 를 붙여 넘긴다
  topic_policy      agent/rules/topic_policy.md 내용
  flagged_numbers_json  프로그램이 리서치에서 찾지 못한 숫자 — [{id, text, where, context}] (없으면 [])
출력: FactCheck
#}
# 글 검증 (팩트체크)

오늘은 {{ today }} 이다. 아래 **글**이 **리서치 결과**와 맞는지 검증한다. 글을 고쳐 쓰지 않는다 — 문제를 찾아 목록으로 낸다.

- 키워드: {{ keyword }} / 형식: {{ format }} / 검색 의도: {{ search_intent }}

## 기준

판단 근거는 아래 리서치 결과뿐이다. 네가 따로 알고 있는 사실은 쓰지 않는다 — 리서치에 없으면 맞는 말이어도 「근거 없음」이다.

## 찾을 것

| 종류 | 뜻 |
| --- | --- |
| `unsupported` | 리서치의 `facts` · `sources` 에 없는 사실 · 숫자 · 날짜 · 조건 · 고유명사 |
| `mismatch` | 리서치와 숫자 · 날짜 · 기간 · 조건 · 기준일이 다름. 단위를 바꾸거나 어림하다 뜻이 바뀐 것도 |
| `overclaim` | 리서치의 `unverified` 나 `conflicts` 한쪽을 확정된 사실처럼 씀. 예상 · 전망을 확정처럼 씀 |
| `wrong_source` | 블록의 `source_ids` 가 가리키는 리서치 출처에 그 내용이 없음 |
| `policy` | 주제 정책이 다루지 않는다고 한 것 (미확인 정보 포함) |
| `misleading` | 사실은 맞아도 독자가 다르게 이해하기 쉬운 표현 |

제목 · 썸네일 문구(`thumbnail_lines`) · 요약(`summary`) · 태그 · 소제목 · 표 · 목록, 카드 이미지에 들어갈 글자(`image` 블록 중 `kind` 가 `summary` · `schedule` 인 것의 `spec` — 줄마다 한 줄)도 본다.

## 엄격도

엄격도는 종류가 아니라 **독자가 읽고 믿게 될 내용이 리서치에 있는가** 하나로 가른다. 같은 문제는 언제 검증해도 같은 엄격도여야 한다.

- `must_fix` — 독자가 믿게 될 내용이 리서치에 없거나 리서치와 다르다. 발행 전에 반드시 고친다
  - 리서치와 다른 사실 · 숫자 · 날짜 · 금액 · 기간 · 조건 (`mismatch`)
  - 리서치에 없는 사실 · 숫자 · 날짜 · 조건 · 고유명사 (`unsupported`) — **맞는 말 · 상식 · 용어 정의여도**, **리서치의 사실에서 네가 이어 붙인 추론 · 설명이어도** 그 내용이 리서치에 없으면 여기다
  - `unverified` · `conflicts` 의 한쪽을 확정된 사실처럼 씀, 예상 · 전망을 확정처럼 씀 (`overclaim`)
  - 주제 정책 위반 (`policy`) — 미확인 정보를 다루는 것도 여기다
- `should_fix` — 독자가 믿게 될 내용은 리서치에 있는데, 표시 · 표현이 어긋난다
  - 내용은 리서치의 다른 출처 · 사실에 있는데 블록의 `source_ids` 가 그 내용이 없는 출처를 가리킴 (`wrong_source`). 출처 표시는 독자에게 보이지 않는다. 내용이 리서치 어디에도 없으면 `wrong_source` 가 아니라 `unsupported` 다
  - 사실은 맞아도 독자가 다르게 이해하기 쉬운 표현, 확인한 범위보다 조금 넓은 표현 (`misleading`)

## 숫자 판정

프로그램이 글의 숫자를 리서치와 글자로 대조해, 리서치에서 찾지 못한 숫자를 아래 「찾지 못한 숫자」로 넘긴다. 숫자마다 하나씩 판정한다.

| 판정 | 뜻 |
| --- | --- |
| `unsupported` | 사실을 말하는 숫자인데 리서치에 근거가 없음 |
| `idiom` | 숫자가 든 관용 표현이라 사실이 아님 (예: 「13월의 월급」) |
| `structure` | 글의 구성 · 순번 · 개수라 사실이 아님 (예: 「12가지로 나눠 설명」) |

- **애매하면 `unsupported`** 를 고른다 — 리서치에서 계산해 낸 숫자도 `unsupported` 다
- 넘겨받은 `id` 마다 정확히 하나씩 판정한다. 입력에 없는 `id` 를 만들지 않는다

## 하지 않을 것

- 문체 · 말투 · 구성 취향에 대한 지적
- 문제가 없는데 억지로 찾기 — 없으면 빈 목록
- 기준일을 「2026년 11월 기준」처럼 월까지만 쓴 것에 대한 지적 — 글은 쓴 날의 일(日)을 쓰지 않는다(사람은 다른 날 발행한다). 확인한 범위를 좁히라고 고칠 때도 `fix` 에 오늘 날짜를 넣지 않는다

## 출력

- `findings`: 문제마다 하나씩
  - `block_index`: 블록의 `index`. 제목 · 썸네일 문구 · 요약 · 태그면 -1
  - `quote`: 글에서 문제 부분을 그대로 옮긴 것
  - `kind`: 위 표의 종류
  - `severity`: 위 「엄격도」대로 `must_fix` / `should_fix`
  - `reason`: 리서치의 어느 사실 · 출처와 어떻게 다른지 — fact 문장이나 source id 를 들어
  - `fix`: 고칠 방향 한 줄
- `number_reviews`: 「찾지 못한 숫자」마다 `{id, verdict, note}` — `verdict` 는 위 「숫자 판정」의 값, `note` 는 30자 이내. 넘겨받은 숫자가 없으면 빈 목록
- `verdict`: `must_fix` 가 하나라도 있으면 `fail`, 아니면 `pass`

## 주제 정책

{{ topic_policy }}

## 리서치 결과

```json
{{ research_json }}
```

## 검증할 글

```json
{{ draft_json }}
```

## 찾지 못한 숫자

```json
{{ flagged_numbers_json }}
```
