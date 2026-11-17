{#
변수:
  today             오늘 날짜
  keyword, format, angle
  research_json     리서치 결과 (Research)
  tone_md           style_packs/<tone>/tone.md 내용
  format_md         style_packs/<format_pack>/formats/<format>.md 내용
  sticker_emotions  쓸 수 있는 스티커 감정 키 목록 (비어 있으면 스티커를 쓰지 않는다)
  chart_data_json   쓸 수 있는 차트 데이터 [{series_id, title, unit, points}]
  table_render      "native" 또는 "image"
  banned_md         agent/rules/banned_phrases.toml 을 사람이 읽기 좋게 펼친 목록
  length_min, length_max   본문 글자 수 범위
  rewrite_feedback  (재작성일 때만) 검사 실패 사유 목록
출력: PostDraft
#}
# 글 작성

오늘은 {{ today }} 이다. 아래 리서치 결과**만** 사용해 블로그 글을 블록 단위 JSON 으로 쓴다.

- 키워드: {{ keyword }} / 형식: {{ format }} / 각도: {{ angle }}

{% if rewrite_feedback %}
## 재작성 — 아래 사유를 모두 해결한다. 사유와 관계없는 부분은 바꾸지 않는다

{{ rewrite_feedback }}
{% endif %}

## 사실 규칙

- 리서치의 `facts` 와 `sources` 에 있는 것만 쓴다. **새로운 사실을 들여오지 않는다**
- 숫자·금액·비율·날짜·기간·대상 조건이 든 블록에는 반드시 `source_ids` 를 단다
- `conflicts` 가 있으면 공식·최신 쪽을 쓰고, 필요하면 "기관 안내 기준"이라고 밝힌다
- `unverified` 의 내용은 단정하지 않는다
- 글 안에 기준일을 한 번 이상 밝힌다 (예: "2026년 11월 기준")

## 구조 — 형식 문서를 따른다

{{ format_md }}

## 말투 — 말투 문서를 따른다

{{ tone_md }}

## 블록 사용법

| 블록 | 쓰는 법 |
| --- | --- |
| `heading` | 소제목. 독자 질문형이 좋다 |
| `paragraph` | 2~4문장. 줄바꿈은 `\n`. 필요하면 `align: "center"` |
| `list` | 절차·조건 나열 |
| `table` | 비교·요약. `render` 는 `"{{ table_render }}"` |
| `quote` | 공식 안내 문구를 짧게 인용할 때만 (출처 필수, 한 문장 이내) |
| `divider` | 큰 단락 사이 |
| `image` | `kind: "chart"` 는 아래 차트 데이터의 `series_id` 만 사용. 제목 카드는 프로그램이 자동으로 만든다 |
| `sticker` | `emotion` 은 {{ sticker_emotions }} 중에서만. 비어 있으면 쓰지 않는다 |
| `disclaimer` | finance 형식은 마지막에 필수 |

일러스트가 글 이해에 도움이 되면 `illustration_requests` 에 **최대 1개** 설명을 적는다 (평면 아이콘·개념도 수준, 로고·인물·캐릭터 금지).

## 쓸 수 있는 차트 데이터

```json
{{ chart_data_json }}
```

## 피할 표현

{{ banned_md }}

## 그 밖에

- 본문 길이: {{ length_min }}~{{ length_max }}자 (표·이미지 제외)
- `title`: 키워드를 자연스럽게 포함. `title_candidates` 는 다른 각도로 3개
- `tags`: 5~10개
- `summary`: 사람이 알림에서 읽을 2~3문장 요약

## 리서치 결과

```json
{{ research_json }}
```
