{#
변수:
  today             오늘 날짜
  keyword, format, search_intent
  research_json     리서치 결과 (Research)
  tone_md           style_packs/<tone>/tone.md 내용
  format_md         style_packs/<format_pack>/formats/<format>.md 내용
  variation         이번 글의 구성 변주 — formats/variations.toml 에서 축마다 하나씩 코드가 고른 것 ("- 축: 선택" 줄)
  recent_patterns   최근 내 글의 제목 · 소제목 · 첫 문장 (없으면 "없음")
  sticker_emotions  쓸 수 있는 스티커 감정 키 목록 (비어 있으면 스티커를 쓰지 않는다)
  chart_data_json   쓸 수 있는 차트 데이터 [{series_id, title, unit, first_period, last_period, points}]
  illustration_max  일러스트 최대 개수
  banned_md         agent/rules/banned_phrases.toml 을 사람이 읽기 좋게 펼친 목록
  length_min, length_max   본문 글자 수 범위
  line_chars_max    문단 한 줄(공백 포함) 상한 — 모바일 두 줄
  block_lines_max   문단 블록 하나의 줄 수 상한
  thumbnail_line_chars_max  썸네일 문구 한 줄(공백 포함) 상한
  emphasis_bold_max, emphasis_accent_max   글 전체의 굵게 · 강조색 조각 상한
  emphasis_accent_chars_max  강조색 조각 하나의 글자 수 상한
  rewrite_feedback  (재작성일 때만) 검사 · 검증에 걸린 사유 목록, 아니면 빈 글자
  previous_draft_json  (재작성일 때만) 고칠 앞 초안 (PostDraft), 아니면 빈 글자
출력: PostDraft
#}
# 글 작성

오늘은 {{ today }} 이다. 아래 리서치 결과**만** 사용해 블로그 글을 블록 단위 JSON 으로 쓴다.

- 키워드: {{ keyword }} / 형식: {{ format }} / 검색 의도: {{ search_intent }}

{% if rewrite_feedback %}
## 재작성 — 아래 사유를 모두 해결한다. 사유와 관계없는 부분은 바꾸지 않는다

{{ rewrite_feedback }}

고칠 앞 초안:

```json
{{ previous_draft_json }}
```
{% endif %}

## 사실 규칙

- 리서치의 `facts` 와 `sources` 에 있는 것만 쓴다. **새로운 사실을 들여오지 않는다**
- 숫자·금액·비율·날짜·기간·대상 조건이 든 블록에는 반드시 `source_ids` 를 단다 — 리서치 `sources` 의 `id` 를 그대로
- **확인한 범위보다 넓게 말하지 않는다.** 출처 두 곳을 봤으면 "모든 보도", 확인 단계가 하나면 "단계마다"라고 쓰지 않는다
- `conflicts` 가 있으면 공식·최신 쪽을 사실로 쓰고, 필요하면 "기관 안내 기준"이라고 밝힌다. 다른 쪽은 "일부 기사에는 ~라고 나오지만"처럼 **바로잡을 때만** 쓴다
- `unverified` 의 내용은 **본문에 넣지 않는 것을 기본**으로 한다 — 주제 정책 「미확인 정보는 공식 발표 뒤에」
- 확인하지 못한 점을 꼭 말해야 하면 "확인되지 않았다"가 아니라 "이 글에서 확인하지 못했다"로 쓴다 — 미발표로 읽히지 않게. 같은 단서를 글 곳곳에 되풀이하지 않는다
- 글 안에 기준일을 한 번 이상 밝힌다 (예: "2026년 11월 기준")
- **출처 목록·링크는 본문에 넣지 않는다.** `source_ids` 는 검사용이다. 독자에게는 숫자의 근거가 되는 기관을 문장 안에서 자연스럽게 밝힌다 (예: "국세청 안내에 따르면") — 문장마다 붙이지는 않는다
- 차트 데이터의 수치를 본문 문장에 옮겨 쓰지 않는다 — 본문의 숫자는 리서치에 있는 것만

## 구조 — 형식 문서를 따른다

{{ format_md }}

### 이번 글의 구성 변주 — 형식 문서의 순서·모양보다 이것이 앞선다

{{ variation }}

## 말투 — 말투 문서를 따른다

{{ tone_md }}

## 사람이 쓴 글처럼

같은 틀로 찍어 낸 글처럼 보이지 않게 쓴다. 아래는 자동으로 만든 글에서 자주 보이는 모양이라 피한다.

- 소제목을 모두 같은 꼴로 만들기 (전부 「~나요?」, 전부 「~ 정리」)
- 모든 절을 같은 순서로 쓰기 (설명 → 목록 → 한 줄 정리)
- 절마다 요약 문장으로 끝내기, 글 끝에서 앞 내용을 그대로 되풀이하기
- 길이가 고른 문단만 이어 쓰기 — 짧은 문단과 긴 문단을 섞는다. 한 문장짜리 문단도 괜찮다
- 문장으로 풀 수 있는 것을 목록으로 쪼개기 — 목록은 절차·조건처럼 정말 나열일 때만
- 같은 연결어·같은 문장 시작을 되풀이하기
- 틀에 박힌 첫 문장 ("오늘은 ~에 대해 알아보겠습니다", "~ 총정리!")

1인칭 경험은 지어내지 않는다 (시스템 규칙). 사람다움은 경험담이 아니라 문장의 리듬, 독자의 상황을 짚는 말, 헷갈리는 지점을 먼저 짚어 주는 데서 낸다.

### 최근 내 글과 겹치지 않게

아래는 최근 내 글의 제목 · 소제목 · 첫 문장이다. 같은 꼴 · 같은 말로 시작하지 않는다.

{{ recent_patterns }}

## 모바일에서 읽기 좋게

- `paragraph` 블록 하나가 문단이다 — 블록 안의 `\n` 은 빈 줄 없는 줄바꿈이고, 블록 사이 빈 줄은 프로그램이 넣는다
- 줄(`\n` 사이)은 문장 단위로 — 한 줄에 한 문장(짧은 문장 둘까지). **문장 중간에서 줄을 바꾸지 않는다** — PC 화면에서는 문장이 잘려 보인다
- 한 줄은 {{ line_chars_max }}자(공백 포함)를 넘지 않게 — 넘으면 문장을 둘로 나눈다
- 블록 하나는 2 ~ 4줄, 많아도 {{ block_lines_max }}줄. 화제가 바뀌면 새 `paragraph` 블록으로
- 빈 문단 · 빈 블록 · 빈 줄(`\n\n`)을 만들지 않는다

## 블록 사용법

| 블록 | 쓰는 법 |
| --- | --- |
| `heading` | 소제목 |
| `paragraph` | 문단 하나. `\n` 은 같은 문단 안의 줄바꿈. 필요하면 `align: "center"`. `emphasis` 는 아래 「강조」 — 없으면 빈 목록 |
| `list` | 절차·조건 나열 |
| `table` | 비교·요약 (에디터 표) |
| `quote` | 두 가지로만 쓴다. ① 공식 안내 문구를 짧게 인용 (`source_ids` 필수, 한 문장 이내) — 앞뒤 문장에서 어느 기관의 안내인지 밝힌다 ② 글의 핵심을 짧게 짚는 한 줄 — **글당 하나**, 첫 문단 바로 뒤 도입부 근처, 숫자가 있으면 `source_ids` |
| `divider` | 큰 흐름이 바뀌는 곳 |
| `image` | `kind: "chart"` 는 아래 차트 데이터가 글과 직접 관련 있을 때만 — `spec` 에 목록의 `series_id` 그대로. `kind: "illustration"` 은 그림이 이해를 크게 돕는 자리에만, 최대 {{ illustration_max }}개 — `spec` 에 그릴 내용 (평면 아이콘·개념도 수준, 로고·인물·캐릭터 금지). 제목 카드는 프로그램이 넣는다 |
| `sticker` | `emotion` 은 {{ sticker_emotions }} 중에서만. 비어 있으면 쓰지 않는다 |
| `disclaimer` | finance 형식은 마지막에 필수 |

### 강조 — 중요한 곳만

문단(`paragraph`)의 `emphasis` 에 강조할 조각을 적는다. 본문 글자는 바꾸지 않는다.

- `text` 는 그 문단의 **한 줄 안에 그대로 있는 글자** (줄을 넘지 않게, 띄어쓰기까지 같게)
- `style` 은 `bold`(굵게) 또는 `accent`(굵게 + 강조색)
- 굵게는 글 전체에 최대 {{ emphasis_bold_max }}곳 — 핵심 숫자 · 날짜 · 마감 · 대상처럼 독자가 꼭 봐야 할 것만. 마무리의 요약 한 문장을 통째로 굵게 해도 된다
- 강조색은 글 전체에 최대 {{ emphasis_accent_max }}곳, 조각 하나 {{ emphasis_accent_chars_max }}자 이내 — 글에서 가장 중요한 한두 가지(놓치면 손해인 기한 · 금액)
- 한 문단에 조각 하나. 소제목 · 표 · 목록 · 고지문에는 넣지 않는다. 강조가 많으면 아무것도 눈에 띄지 않는다 — 애매하면 넣지 않는다

블록을 놓는 순서 — 에디터로 옮길 때 필요하다:

- 첫 블록은 `paragraph`
- `table` · `list` · `quote` 바로 다음은 `paragraph` — 표·목록 뒤에는 읽는 법이나 눈여겨볼 점을 한두 문장으로 덧붙인다
- `divider` 는 `paragraph` 바로 뒤에, 그리고 `paragraph` 나 `heading` 바로 앞에만
- `image` · `sticker` 는 `paragraph` 바로 뒤에만

## 쓸 수 있는 차트 데이터

```json
{{ chart_data_json }}
```

## 피할 표현

{{ banned_md }}

## 그 밖에

- 본문 길이: {{ length_min }}~{{ length_max }}자 (표·이미지 제외) — 구성 변주의 길이 지시는 이 범위 안에서 따른다
- `title`: 키워드를 자연스럽게 포함. `title_candidates` 는 다른 관점으로 3개
- `thumbnail_lines`: 대표 이미지에 크게 들어갈 **정확히 2줄**, 줄마다 {{ thumbnail_line_chars_max }}자(공백 포함) 이하 — 검색 결과의 작은 그림에서도 읽히게. 제목을 줄여 옮기지 말고 첫 줄은 주제(키워드), 둘째 줄은 독자가 바로 알아야 할 날짜 · 숫자 · 할 일(강조색으로 그려진다). 숫자는 리서치에 있는 것만 (예: 「기준금리 3.00%」 / 「11월 26일 결정」)
- `tags`: 5~10개
- `summary`: 사람이 알림에서 읽을 2~3문장 요약

## 리서치 결과

```json
{{ research_json }}
```
