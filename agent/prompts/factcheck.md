{#
변수:
  today             오늘 날짜
  keyword, format, search_intent
  research_json     리서치 결과 (Research)
  draft_json        검증할 글 (PostDraft) — 블록마다 index 를 붙여 넘긴다
  topic_policy      agent/rules/topic_policy.md 내용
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
| `wrong_source` | 블록의 `source_ids` 가 가리키는 출처에 그 내용이 없음 |
| `policy` | 주제 정책이 다루지 않는다고 한 것 (미확인 정보 포함) |
| `misleading` | 사실은 맞아도 독자가 다르게 이해하기 쉬운 표현 |

제목 · 요약(`summary`) · 태그 · 소제목 · 표 · 목록도 본다.

## 하지 않을 것

- 문체 · 말투 · 구성 취향에 대한 지적
- 문제가 없는데 억지로 찾기 — 없으면 빈 목록

## 출력

- `findings`: 문제마다 하나씩
  - `block_index`: 블록의 `index`. 제목 · 요약 · 태그면 -1
  - `quote`: 글에서 문제 부분을 그대로 옮긴 것
  - `kind`: 위 표의 종류
  - `severity`: `must_fix`(사실이 틀리거나 근거가 없음 — 발행 전에 반드시 고친다) / `should_fix`(고치면 낫다)
  - `reason`: 리서치의 어느 사실 · 출처와 어떻게 다른지 — fact 문장이나 source id 를 들어
  - `fix`: 고칠 방향 한 줄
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
