{#
변수:
  today             오늘 날짜 (YYYY-MM-DD, KST)
  keyword           키워드
  format            policy / economy / finance
  angle             선정 단계의 각도 (독자 질문)
  official_domains  공식 출처로 인정하는 도메인 목록
출력: Research
#}
# 리서치

오늘은 {{ today }} 이다. 아래 주제의 글을 쓰기 위한 **사실과 출처**를 모은다. 글은 쓰지 않는다.

- 키워드: {{ keyword }}
- 형식: {{ format }}
- 각도(독자 질문): {{ angle }}

## 방법

1. **검색어를 서로 다르게 3개 이상** 쓴다 — 일상어 / 공식 명칭 / 연도·"신청" 같은 조건을 바꿔 가며. 쓴 검색어는 전부 `queries` 에 적는다
2. **공식 출처부터** 연다: {{ official_domains }}
   - 그다음 언론 기사. 블로그·카페는 찾는 실마리로만 쓰고 출처로 남기지 않는다
3. 연 페이지 중 실제로 쓴 것만 `sources` 에 적는다 — `id`(s1, s2…), `url`, `title`, `publisher`, `published_at`(페이지에 적힌 발행·수정일, 없으면 null), `is_official`
4. 사실은 `facts` 에 하나씩: `claim`(한 문장), `value`·`unit`(숫자일 때), `as_of`(그 정보의 기준일), `source_ids`
   - 신청 기간·금리·금액·대상 조건처럼 **바뀌는 정보는 `as_of` 필수**. 올해 기준인지 확인한다
5. 출처끼리 다르면 `conflicts` 에 양쪽을 적는다. 어느 쪽이 최신·공식인지 판단 근거도
6. 독자가 이어서 궁금해할 질문을 `reader_questions` 에 3~6개
7. 확인하지 못한 것은 `unverified` 에 적는다. **비어 있으면 오히려 의심스럽다** — 정말 없을 때만 비운다

## 하지 않을 것

- 사실을 지어내거나, 열어 보지 않은 URL 을 적기
- 전망·예측을 사실처럼 적기 (전망은 "누가 언제 그렇게 전망했다"로만)
