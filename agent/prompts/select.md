{#
변수:
  today              오늘 날짜 (YYYY-MM-DD, KST)
  count              고를 글 수
  candidates_json    후보 — [{id, keyword, topic, monthly_volume, search_increase, rising, growth}]
  recent_posts_json  최근 내 글 — [{title, keyword, format, search_intent, created_at}]
  topic_policy       agent/rules/topic_policy.md 내용
  formats            형식 목록과 한 줄 설명
  format_rule        형식이 정해져 있으면 그 지시 한 줄, 아니면 빈 글자
  reasons            고르지 않은 사유 코드와 뜻 (마크다운 표)
출력: SelectResult
#}
# 주제 선정

오늘은 {{ today }} 이다. 아래 후보 중에서 **{{ count }}개**를 골라 오늘 쓸 글의 형식과 검색 의도를 정한다.

## 기준 (중요한 순서)

1. **주제 정책을 지킨다.** 제외 대상이면 고르지 않는다
2. **최근 글과 겹치지 않는다.** 같은 제도 · 같은 지표를 같은 검색 의도로 다시 쓰지 않는다. 겹치면 다른 검색 의도가 있을 때만 고른다
3. **같은 지표 · 비슷한 키워드를 한꺼번에 고르지 않는다.** 예: 「엔화환율」과 「환율계산기」는 둘 다 환율 글이다 — 하나만 고른다. 최근 글이 이미 같은 지표면 그 지표는 오늘 건너뛴다
4. **공식 출처로 확인할 수 있는 주제**를 고른다. 소문 · 전망 위주라 사실 확인이 어려우면 피한다
5. **뜨는 후보(`rising: true`)를 먼저 고르고, 그 안에서 형식이 한쪽으로 몰리지 않게** 섞는다. 뜨는 후보가 모자랄 때만 나머지를 늘어난 검색수(`search_increase` — 최근 검색수가 그 앞 기간의 같은 일수 평균보다 늘어난 수)가 큰 것부터 고른다. `search_increase` 가 `null` 이면 재지 않은 것이라 0 으로 본다 — 줄어드는(음수) 후보보다는 앞, 늘어나는 후보보다는 뒤
6. 검색 의도(`search_intent`)는 **독자의 검색 질문 하나**로 구체적으로 적는다. 예: "청년 월세 지원 2026년 신청 자격과 기간"
{% if format_rule %}

{{ format_rule }}
{% endif %}

## 출력

- `selected`: 고른 후보마다 `{id, format, search_intent, reason}` — `id` 는 후보의 `id` 그대로. 최대 {{ count }}개 (고를 수 있는 것이 모자라면 그만큼만)
- `rejected`: 검토했지만 아래 사유로 고르지 않은 후보만 `{id, reason, note}` — `reason` 은 아래 코드 중 하나, `note` 는 30자 이내 한국어. 뜨는 후보가 아니거나 늘어난 검색수가 작아서 안 고른 후보는 넣지 않는다
- 한 `id` 를 `selected` 와 `rejected` 에 같이 넣지 않는다. 입력에 없는 `id` 를 만들지 않는다

## 고르지 않은 사유 코드

{{ reasons }}

## 주제 정책

{{ topic_policy }}

## 형식

{{ formats }}

## 후보

```json
{{ candidates_json }}
```

## 최근 내 글

```json
{{ recent_posts_json }}
```
