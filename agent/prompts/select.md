{#
변수:
  today              오늘 날짜 (YYYY-MM-DD, KST)
  count              고를 글 수
  candidates_json    후보 목록 JSON — [{keyword, topic, monthly_volume, doc_count, trend_multiple, score}]
  recent_posts_json  최근 30일 글 — [{title, keyword, format, created_at}]
  topic_policy       agent/rules/topic_policy.md 내용
  formats            사용할 수 있는 형식 목록과 한 줄 설명
출력: SelectResult
#}
# 주제 선정

오늘은 {{ today }} 이다. 아래 후보 중에서 **{{ count }}개**를 골라 오늘 쓸 글의 주제와 검색 의도를 정한다.

## 기준 (중요한 순서)

1. **주제 정책을 지킨다.** 제외 대상이면 고르지 않고 `rejected` 에 사유를 적는다
2. **최근 글과 겹치지 않는다.** 같은 제도·같은 지표를 같은 검색 의도로 다시 쓰지 않는다. 겹치면 다른 검색 의도가 있을 때만 고른다
3. **공식 출처로 확인할 수 있는 주제**를 고른다. 소문·전망 위주라 사실 확인이 어려우면 피한다
4. 점수(검색량 대비 경쟁)가 높은 것을 우선하되, **형식이 한쪽으로 몰리지 않게** 섞는다
5. 검색 의도(`search_intent`)는 **독자의 검색 질문 하나**로 구체적으로 적는다. 예: "청년 월세 지원 2026년 신청 자격과 기간"

## 주제 정책

{{ topic_policy }}

## 형식

{{ formats }}

## 후보

```json
{{ candidates_json }}
```

## 최근 30일 글

```json
{{ recent_posts_json }}
```

## 출력

- `selected`: `{keyword, format, search_intent, reason}` × {{ count }}개 (후보가 모자라면 고를 수 있는 만큼만)
- `rejected`: 검토했지만 고르지 않은 후보 중 **주제 정책·중복** 때문에 뺀 것만 `{keyword, reason}`
