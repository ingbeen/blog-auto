---
paths:
  - "src/blog_auto/db/**"
  - "tests/test_db*.py"
---

# SQLite — 테이블의 뜻 · 연결 · 백업

다루는 것 — DB 파일 하나를 쓰는 까닭, 연결 · 트랜잭션 · 시각 문자열의 규칙, 테이블마다 칸 이름만 봐서는 모르는 뜻 · 세는 법, `keyword_snapshots` 칸의 뜻, 백업 · 내보내기.

여기 없는 것 — 칸 목록 · 마이그레이션은 `src/blog_auto/db/schema.py`, 백업 · 복원 명령은 `docs/COMMANDS.md`, 테이블을 쓰는 흐름은 그 모듈의 규칙 파일.

위치: `data/blog.db`. WAL 모드. 시각은 KST ISO8601 문자열. 만든 테이블의 정본은 `src/blog_auto/db/schema.py` 다 — 스키마를 바꿀 때는 기존 마이그레이션을 고치지 않고 하나를 덧붙인다(`PRAGMA user_version` = 적용된 마이그레이션 수).

- **저장소는 SQLite 파일 하나** — DB 는 git 제외, `blog db backup` · `export` 로 백업 · 이전한다. 왜: 조건으로 트렌드를 골라 쓰는 기능에 쿼리가 맞고, 서버 없이 파일 복사로 옮긴다
- 연결은 `autocommit=True` 로 열고 쓰기는 `transaction()` 으로만 묶는다 — `PRAGMA journal_mode` 는 트랜잭션 밖에서만 바뀐다. `transaction()` 은 `BEGIN IMMEDIATE` 로 쓰기 잠금을 처음에 잡는다 — 읽은 뒤 쓰려다 다른 쓰기와 부딪히지 않게
- 시각 문자열은 오프셋(`+09:00`)이 모두 같아야 한다 — 기간을 문자열 비교로 자른다. 키워드 목록으로 조회할 때는 나눠 묻는다 — SQLite 한 문장의 바인딩 변수 상한 아래로

칸 목록의 정본은 `src/blog_auto/db/schema.py` 다 — 아래는 칸 이름만 봐서는 모르는 뜻 · 세는 법만 둔다.

| 테이블 | 한 행 · 뜻 |
| --- | --- |
| `runs` | 실행 한 번. 끝 시각이 없으면 중단된 실행. `blog run` · `post` 는 수집 · 작성 · 저장(`run` 은 댓글까지)을 한 행에 담는다(요약에 수집 · 글 · 댓글 · 백업 · 알림 실패) |
| `keywords` | 후보 키워드 — 상태 NEW · USED · SKIPPED · EXCLUDED. 수집은 USED · SKIPPED 를 바꾸지 않고, 주제는 처음 본 값을 두되 AI 검토가 재분류하면 그 값. 선정이 고른 시즌 후보의 글이 끝나 키워드가 USED · SKIPPED 가 될 때 그 일정의 표식(`SEASON_EVENT`)을 단다 — «작성됨»(`.claude/rules/season.md` 「시즌 달력」) |
| `keyword_snapshots` | 키워드 · 날짜당 한 행의 지표 (아래) |
| `api_calls` | 외부 API 호출 한 번. 호출 상한을 이 기록으로 센다 (`.claude/rules/collector.md` 「API 호출과 상한」) |
| `indicators` | 차트용 지표 시계열(ECOS). 같은 기간은 덮어쓴다 |
| `agent_calls` | 에이전트 호출 한 번. 토큰은 `modelUsage` 합(`.claude/rules/agent.md` 「응답 처리」), 한도 사용률은 0 ~ 1, 부른 계정(`ACCOUNT`, `.claude/rules/accounts.md` 「계정 고르기」)은 그 칸을 만들기 전 행이 NULL 이고 사용률 확인 호출은 단계 `USAGE_CHECK`. `POST_ID` 는 `posts` 보다 먼저 만든 칸이라 외래 키가 없다 |
| `keyword_reviews` | AI 후보 검토 판정 이력 — 덧붙이기만 하고, 유효 기간 안에서 판정 기준 지문(`CRITERIA_HASH`)이 지금과 같은 마지막 판정은 다시 묻지 않고 쓴다. 지문이 없는 행(그 칸을 만들기 전)은 쓰지 않는다 (`.claude/rules/agent.md` 「AI 를 쓰는 자리」 · `.claude/rules/collector.md` 「흐름」) |
| `posts` | 글 한 편 — 글 폴더는 `runs/` 기준. 상태는 STARTED → RESEARCHED → DRAFTED(패키지 완성) / GATE_FAILED(검사 실패) / SKIPPED(호출 · 이미지 실패) → SAVED(임시저장, `SAVED_AT`) / SAVE_FAILED(입력을 시작한 뒤 저장 실패). 이미 SAVED 인 글을 다시 저장하다 실패하면 SAVED 그대로. STARTED · RESEARCHED 로 남으면 중단된 글. 발행은 기록하지 않는다 (`docs/DESIGN.md` 「범위 · 원칙」) |
| `saves` | 임시저장 시도 한 번 — 글은 DB 에 없는 패키지면 NULL, 패키지 경로는 `runs/` 기준(밖이면 절대 경로), 결과는 SAVED · FAILED · DECLINED(NULL 이면 끊김). 누른 시각은 누르기 «직전»에 커밋하고 하루 상한은 이 칸으로 센다. 이어쓰기 팝업이 우리 것인지도 이 기록으로 가른다 (`.claude/rules/save.md` 「저장 순서」) |
| `comments` | 이웃 글 댓글 시도 한 번(`docs/DESIGN.md` 「범위 · 원칙」) — 출처 `SOURCE` 는 REPLY 답방 · THEME 이웃 찾기(지난 기록의 LIST 는 걷어 낸 «댓글 대상 목록» — 지우지 않는다, «이미 단 글» · «만난 블로그»가 출처와 상관없이 본다), 대상 주소 `TARGET_LINE` 은 이웃 찾기는 글 주소 · 답방은 블로그 주소 · LIST 는 목록의 원래 줄, 결과는 COMMENTED · SKIPPED · FAILED · STOPPED(NULL 이면 끊김), 공감은 1 · 0 · NULL. 누른 시각은 누르기 «직전»에 커밋하고 하루 댓글 상한 · «이미 단 글» · 이웃 찾기의 «만난 블로그»(이웃 찾기의 건너뜀 · 실패는 결과 칸으로도) · 최근 댓글을 이 칸으로 센다 |
| `buddy_requests` | 서로이웃 신청 시도 한 번(`.claude/rules/buddy.md`) — 그 댓글을 가리킨다(`COMMENT_ID`). 결과는 REQUESTED · NOT_ACCEPTING · PENDING · UNKNOWN · FAILED(NULL 이면 끊김). 누른 시각(마지막 「다음」)은 누르기 «직전»에 커밋하고 하루 서로이웃 신청 상한을 이 칸으로 센다 |
| `season_events` | 시즌 일정 한 줄 — 출처는 SPECIAL_DAY · FESTIVAL · NEWS · ANNUAL · MONEY(재테크 · 정책 일정) · MANUAL(손 표 — 키워드 · 발행 권장을 가진다), 쉬는 날은 특일만. 출처 · 키 하나에 한 줄이고 바꾸는 법은 출처마다(`.claude/rules/season.md` 「시즌 달력」) |
| `season_fetches` | 출처마다 받은 기록 — 기간은 특일이면 받은 달, 연례 행사 · 재테크 · 정책 일정이면 찾은 달, 관광정보 · 뉴스는 빈 글자. 갱신의 «받을 때가 됐는가»를 이 기록으로 가른다 |
| `season_retries` | 다시 찾기로 남긴 첫 실패 — 기간은 연례 행사 · 재테크 · 정책 일정이면 찾은 달(출처마다 따로). 이 줄이 있는 달의 두 번째 실패는 `season_fetches` 에 기록해 다시 찾지 않는다(`.claude/rules/season-yearly.md` 「다시 찾기」) |
| `season_news_seen` | 뉴스 일정 AI 에 넘긴 기사의 제목 글자 — 다시 넘기지 않는다 |
| `season_measures` | 시즌 일정 표식(종류 · 이름 · 시작일)마다 한 줄 — AI 가 낸 검색어(`TERMS` NULL = AI 검색어로 잰 측정이 아직 없음 — 묻지 않았거나, 받았지만 측정과 함께 저장하지 못함)와 마지막 측정(검색어 · 지금 월간 · 작년 어림 · 검색수 · 작년 검색이 오르기 시작한 날까지의 일수 `RISE_LEAD_DAYS`(NULL = 모름) · `MEASURED_AT` — 비면 다음 갱신이 다시 잰다). AI 검색어는 그것으로 잰 측정과 같은 트랜잭션에서만 저장하고, 측정을 다시 저장해도 그대로 둔다 (`.claude/rules/season-volume.md`) |
| `photo_calls` | 생성 사진 요청 한 번(`.claude/rules/photo.md` 「생성 사진」) — Cloudflare 계정은 가입 이메일, 뉴런은 응답 헤더 `cf-ai-neurons`, 결과는 OK · LIMIT · CAPACITY · AUTH · FAILED · MANUAL(기록 전 사용을 사람이 넣은 행), 날짜는 UTC. 계정마다 하루 뉴런을 이 표로 센다 |

`keyword_snapshots` 칸의 뜻:
- `ORIGIN`: SEED(시드 키워드의 연관 키워드) / NEWS(뉴스 키워드) / GOV24(정부24 서비스의 정규화한 이름 — `.claude/rules/gov24.md`)
- `MONTHLY_PC` · `MONTHLY_MOBILE`: 월간 검색수. NULL = 검색광고가 `'< 10'` 으로 줌 — 0 으로 보아 후보가 되지 못한다. 지어낸 숫자를 칸에 넣지 않는다
- `COMP_IDX`: 경쟁 정도 원문(높음 · 중간 · 낮음)
- `TREND_MULTIPLE`: 검색량 증가율의 배수 값. 사람에게는 `+24%` 로 보인다. NULL = 재지 않음
- `SEARCH_INCREASE`: 늘어난 검색수(`.claude/rules/collector.md` 「흐름」 5). NULL = 데이터랩을 재지 않음, 또는 이 칸을 만들기 전 행
- `RISING`: 뜨는 후보면 1, 아니면 0. NULL = 이 칸을 만들기 전 행 — 순서에서는 0
- `DOC_COUNT` · `SCORE`: 블로그 문서 수와 옛 점수식의 점수 — 늘어난 검색수로 바꾸기 전 행에만 값이 있다. 새 행은 NULL 이고, 같은 날 다시 쓰면 지운다(한 행에 옛 값과 새 값이 섞이지 않게)
- `RAW_JSON`: 검색광고 행 · 데이터랩 일별 비율 · AI 판정
- **키워드 · 날짜당 한 행이고, 같은 날 다시 수집하면 그 날 결과를 통째로 바꾼다** — 이번 실행이 쓰지 않은 그 날 행은 지운다. 한 행도 못 쓴 실행은 지우지 않는다. 지운 행의 원문은 실행 폴더에 있다. 왜: 늘어난 검색수 · 뜨는 후보는 여러 출처(검색광고 · 데이터랩 · AI 검토)를 합쳐야 나와 출처별 행이면 둘 곳이 없고, `[실측] 2026-11-18` 행 단위로만 덮었더니 규칙을 바꾸고 다시 수집했을 때 첫 수집에만 나온 뉴스 키워드 9개가 새 규칙을 거치지 않은 채 그 날 정책 1위로 남았다

- 백업: `VACUUM INTO` (실행 중에도 일관된 복사본, `blog db backup`). 백업 · 내보내기는 **마이그레이션 없이** 연다 — 스키마를 올리기 전의 사본을 뜰 수 있게(`[실측] 2026-11-18` 백업이 먼저 v3 으로 올렸음). 텍스트 덤프: `iterdump()`
  - `VACUUM INTO` 는 대상 파일이 있으면 실패한다(SQLite 문서) — 임시 이름(남은 것은 먼저 지움)에 쓴 뒤 이름을 바꾼다. 이미 있는 백업 이름은 덮어쓰지 않고 거부한다
- 누적 통계 테이블은 만들지 않는다. 필요하면 조회 시점에 계산한다
