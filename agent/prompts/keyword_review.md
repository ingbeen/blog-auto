{#
변수:
  today            오늘 날짜 (YYYY-MM-DD, KST)
  topics           수집 주제 — 재분류해도 되는 형식
  candidates_json  검토할 후보 — [{id, keyword, topic}]
  reasons          제외 사유 코드와 뜻 (마크다운 표)
  topic_policy     agent/rules/topic_policy.md 내용
출력: KeywordReview
#}
# 후보 키워드 검토

오늘은 {{ today }} 이다. 아래 후보 키워드가 이 블로그의 **주제 정책에 맞는 검색어인지** 판정한다.
키워드 글자만 보고 판단한다 — 월간 검색수 · 순위는 다른 단계가 본다.

## 판정

1. 맞으면 `keep` 에 그 `id` 를 넣는다
2. 맞지 않으면 `reject` 에 `{id, reason, note}` 를 넣는다 — `reason` 은 아래 코드 중 하나, `note` 는 30자 이내 한국어 설명
3. `keep` 한 후보의 `topic` 이 틀렸으면 `topic_changes` 에 `{id, topic}` 을 넣는다 (예: 「적금계산기」가 economy 로 들어옴 → finance). 바꿀 `topic` 은 **수집 주제({{ topics }}) 중에서만** 고른다 — 그 밖의 형식에만 맞는 후보는 `reject`(`off_topic`)
4. **모든 `id` 를 `keep` 과 `reject` 중 정확히 한 곳에 넣는다.** 빠뜨리거나 두 곳에 넣지 않는다. 입력에 없는 `id` 를 만들지 않는다

## 애매할 때

- 정보성 글로 풀 수 있는 제도 · 지표 · 상품 유형 · 계산 방법이면 keep 한다 (예: 「주휴수당계산기」 → 주휴수당 계산 방법 글)
- 특정 기업 · 종목 · 브랜드의 시세나 상품 자체가 검색 의도면 reject 한다
- 그 밖에 판단이 애매하면 주제 정책대로 **쓰지 않는 쪽(reject)** 을 고른다

## 제외 사유 코드

{{ reasons }}

## 주제 정책

{{ topic_policy }}

## 후보

```json
{{ candidates_json }}
```
