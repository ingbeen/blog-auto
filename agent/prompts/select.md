{#
변수:
  today              오늘 날짜 (YYYY-MM-DD, KST)
  count              고를 글 수
  season_max         고를 수 있는 시즌 후보 수(재테크 · 정책 일정 제외) — 그런 후보가 없으면 0
  money_max          고를 수 있는 재테크 · 정책 일정 후보 수 — 그런 후보가 없으면 0
  money_kinds        재테크 · 정책 일정의 형식 목록
  keyword_chars_max  시즌 후보의 검색 키워드 글자 수 상한
  candidates_json    후보 — [{id, keyword, topic, monthly_volume, search_increase, rising, evergreen, growth}], 시즌 후보는 [{id, keyword, season: {kind, start, end, deadline, urgent, late, detail, origin, keyword, search_term, volume}}]
  recent_posts_json  최근 내 글 — [{title, keyword, format, search_intent, created_at}]
  topic_policy       agent/rules/topic_policy.md 내용
  formats            형식 목록과 한 줄 설명
  themes             형식마다 고를 수 있는 글 주제 — 목록이 있는 형식이 없으면 빈 글자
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
5. **뜨는 후보(`rising: true`)를 먼저 고르고, 그 안에서 형식이 한쪽으로 몰리지 않게** 섞는다. 뜨는 후보가 모자랄 때만 에버그린 후보(`evergreen: true` — 뜨지는 않지만 늘 많이 찾는 글감)를 월간 검색수(`monthly_volume`)가 큰 것부터, 그래도 모자라면 나머지를 늘어난 검색수(`search_increase` — 최근 검색수가 그 앞 기간의 같은 일수 평균보다 늘어난 수)가 큰 것부터 고른다. `search_increase` 가 `null` 이면 재지 않은 것이라 0 으로 본다 — 줄어드는(음수) 후보보다는 앞, 늘어나는 후보보다는 뒤. 에버그린 후보 중 조회 · 계산 도구를 찾는 검색(예: 「퇴직금계산」)은 고르지 않는다
6. 검색 의도(`search_intent`)는 **독자의 검색 질문 하나**로 구체적으로 적는다. 예: "청년 월세 지원 2026년 신청 자격과 기간"
{% if season_max or money_max %}
7. **시즌 후보**(`season` 칸이 있는 후보 — 공휴일 · 축제 · 개봉 · 세금 신고 · 신청 기간처럼 날짜가 정해진 일정)는 `season.kind` 가 {{ money_kinds }} 중 하나인 것(재테크 · 정책 일정)을 **많아도 {{ money_max }}개**, 그 밖의 것을 **많아도 {{ season_max }}개** 고른다. 고르는 순서는 ① 급한 시즌 후보(`season.urgent: true` — 늦어도 임시저장 날짜 `season.deadline` 이 코앞) ② 뜨는 후보 ③ 급하지 않은 시즌 후보 ④ 에버그린 후보 ⑤ 나머지 후보다
   - 시즌 후보의 형식(`format`)은 `season.kind` 그대로 쓴다
   - `season.volume` 은 그 일정을 찾는 검색수, `season.search_term` 은 그 검색수를 잰 검색어(띄어쓰기 없음)다. 프로그램이 검색수가 적은 일정을 이미 뺐다. `season.volume` 이 `null` 이면 검색수로 가르지 못한 일정이다 — 아래 기준으로 판단한다
   - 찾는 사람이 적은 지역 · 소규모 행사나 기념일, 날짜 말고는 알려 줄 정보가 없는 일정은 고르지 않는다 — 사유 `weak_season`
   - 시즌 후보를 고르면 `keyword` 에 **사람들이 검색창에 칠 말**을 적는다 — 한글 · 영문 · 숫자와 낱말 사이 공백만, {{ keyword_chars_max }}자 이내 (예: "듄 파트3 개봉일", "크리스마스 연휴"). `season.keyword` 가 있으면 그것을 그대로 쓴다. 없고 `season.search_term` 이 있으면 그 검색어를 바탕으로 띄어 쓴다. 시즌 후보가 아니면 `keyword` 는 null
   - 급하지 않아서 · 상한이 차서 안 고른 시즌 후보는 `rejected` 에 넣지 않는다
{% endif %}
{% if format_rule %}

{{ format_rule }}
{% endif %}

## 출력

- `selected`: 고른 후보마다 `{id, format, search_intent, reason, keyword, theme}` — `id` 는 후보의 `id` 그대로. 최대 {{ count }}개 (고를 수 있는 것이 모자라면 그만큼만)
{%- if themes %}
- `theme`: 그 글의 `format` 이 아래 「글 주제」에 있으면 무엇을 다루는 글인지(영화 · 드라마 · 축제 · 전시 · 제철 음식 · 나들이 …)에 맞는 것 하나를 목록의 글자 그대로 적는다. 목록에 없는 형식이면 null
{%- else %}
- `theme`: 언제나 null
{%- endif %}
- `rejected`: 검토했지만 아래 사유로 고르지 않은 후보만 `{id, reason, note}` — `reason` 은 아래 코드 중 하나, `note` 는 30자 이내 한국어. 뜨는 후보가 아니거나 늘어난 검색수가 작아서 안 고른 후보는 넣지 않는다
- 한 `id` 를 `selected` 와 `rejected` 에 같이 넣지 않는다. 입력에 없는 `id` 를 만들지 않는다

## 고르지 않은 사유 코드

{{ reasons }}

## 주제 정책

{{ topic_policy }}

## 형식

{{ formats }}
{%- if themes %}

## 글 주제

네이버 블로그가 글을 나누는 분류(블로그 홈의 주제별 보기)다. 형식마다 고를 수 있는 것:

{{ themes }}
{%- endif %}

## 후보

```json
{{ candidates_json }}
```

## 최근 내 글

```json
{{ recent_posts_json }}
```
