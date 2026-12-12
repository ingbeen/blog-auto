---
paths:
  - "src/blog_auto/scrape/**"
  - "agent/prompts/scrape_keywords.md"
  - "tests/test_scrape.py"
---

# 스크래핑 — 뉴스 홈 화면에서 키워드 재기 (측정)

다루는 것 — `blog scrape` 가 뉴스 홈 화면의 HTML 을 받아 제목 줄에서 키워드를 고르고 수집과 같은 검색광고 · 검토 · 데이터랩으로 재 실행 폴더의 `scrape.json` 에 남기는 흐름, 화면마다의 robots.txt · 약관 사실, 예약.

여기 없는 것 — 화면 주소 · robots 모양 · 시각 · 기간은 `config/config.toml` 의 `[scrape]`, 검색광고 · 검토 판정 캐시 · 데이터랩 · 뜨는 후보의 뜻은 `.claude/rules/collector.md` 「흐름」, launchd 등록의 공통은 `.claude/rules/run.md` 「예약 (launchd)」, 실패 알림은 `.claude/rules/notify.md` 「메시지 종류」, 명령의 종료 코드는 `.claude/rules/cli.md` 「명령」.

## 범위

- **선정에 넣지 않는 측정이다** — `keywords` · `keyword_snapshots` · `keyword_reviews` 에 쓰지 않는다(테스트). DB 에 남는 것은 `runs`(`SCRAPE`) · `api_calls`(`SCREEN` 포함) · `agent_calls` 이고 결과는 `scrape.json` 이다. 왜: 「화면캡쳐도 해서 같이 성과를 비교해보자」(사용자) — 2주 동안 수집과 견준 뒤 넣을지 정한다. 기준은 «스크래핑에만 있던 뜨는 후보와 그중 사람이 쓸 글감으로 고른 수»다 — 「검색어로 유입 될수 있는 소재」(사용자)
- **판정 캐시는 읽기만 한다** — 캐시는 키워드 · 판정 기준 지문으로만 찾고 수집은 그 판정의 주제로 `keywords` 의 주제를 바꾼다(`collector/pipeline.py` 의 `_review` · `_store`). 스크래핑이 판정을 쌓으면 스크래핑 AI 가 붙인 주제가 `review_valid_days` 동안 선정에 새어 든다
- `[scrape] last_day` 가 지나면 시작하지 않는다. `[scrape] collect` 면 같은 잠금 안에서 스크래핑 뒤 수집도 돈다 — 스크래핑이 실패하거나 예외로 끝나도. 왜: «수집보다 먼저 잡았나»는 같은 날 수집과 견줘야 재고, 수집이 빠진 날은 그 값을 조용히 부풀린다

## 화면 · robots.txt · 약관 (`[실측] 2026-12-09`)

| 화면 | robots.txt (`User-agent: *`) | 약관 |
| --- | --- | --- |
| 네이버 뉴스(`news.naver.com` · `n.news.naver.com`) — 받지 않는다 | `Disallow: /`, 주석 「BOT ACCESS FOR THE PURPOSES OF AI TRAINING AND RETRIEVAL-AUGMENTED GENERATION (RAG) IS STRICTLY PROHIBITED.」 | 이용약관의 «자동화된 수단(매크로 프로그램, 로봇(봇), 스파이더, 스크래퍼 등)» 조항 중 «수집» 부분은 2차 자료로만 봤다(미검증) |
| 네이버 첫 화면 `www.naver.com/` — 받지 않는다 | `/` 만 허용 | HTML 에 뉴스 제목이 없다 — JS 가 다른 주소에서 불러온다 |
| 다음 뉴스 홈 | 없음(404). 기사 화면 `v.daum.net` 은 `Disallow: /` 와 Claude 계열 봇 금지 — 기사는 열지 않는다 | 다음 이용약관(시행 2026-09-22) · 카카오 통합서비스약관 · 두 운영정책에 자동 수집 낱말이 없다. 가까운 조항은 다음 이용약관 제12조 ①2 「회사의 서비스 정보를 이용하여 얻은 정보를 회사의 사전 승낙 없이 복제 또는 유통시키거나 상업적으로 이용하는 행위」 — 키워드만 뽑아 우리 글을 쓰는 것이 닿는지는 판단하지 않았다 |
| 구글 뉴스 한국 `/topics/` 「주요 뉴스」 · 「비즈니스」 | `/topics/` · `/home?` 허용, `anthropic-ai` · `ClaudeBot` · `Claude-Web` 은 전면 금지 | 서비스 약관(발효 2026-07-30) — robots.txt 같은 «컴퓨터가 읽을 수 있는 요청 사항»에 위배되는 자동화된 수단의 접근 금지, 접근 정지 사유 예에 「귀하 소유가 아닌 콘텐츠의 스크랩」 |

- 우리 요청은 `User-agent: *` 에 든다 — User-Agent 는 httpx 기본 그대로 둔다. 받은 줄을 Claude 에 넣는 위험은 사용자가 듣고 정했다
- 다음 「많이 본 뉴스」 화면은 없다(`/ranking/popular` 404) — 홈 HTML 에 「실시간 트렌드」(검색어 15개)가 있다
- 구글 홈(`/home`) HTML 에는 맨 위 묶음 제목 약 11개뿐이고 나머지는 JS 가 robots 가 막은 `/_/` 경로로 부른다 — 그래서 `/topics/` 를 받는다(HTML 에 제목 약 270개씩). 주제 id 는 홈의 링크에서 읽었다

## 받는 법

- **브라우저 없이 HTML 만 받는다** — 화면마다 주소 하나를 GET 하고, 리다이렉트는 따라가지 않고 그 화면을 건너뛴다. 왜: 브라우저로 열면 페이지 JS 가 robots 가 막은 주소를 부르고, 받으려는 제목은 HTML 에 이미 있다. 블로그 계정이 로그인된 전용 크롬 프로필은 쓰지 않는다(사용자 — 네이버 약관 원문을 확인하지 못해서)
- **robots.txt 는 실행마다 받아 확인해 둔 모양과 견준다** — 200 이면 글자의 sha256, 404 면 `absent`. 다르거나 받지 못하면 그 호스트의 화면을 받지 않고 경고한다(알림이 간다). 사람이 다시 읽고 허용이면 설정의 모양을 고친다. 왜: 표준 `urllib.robotparser` 는 처음 맞는 줄을 써서 구글의 `Disallow: /` 뒤 `Allow: /topics/` 를 금지로 읽는다(RFC 9309 는 가장 긴 줄이 이긴다) — 파서 대신 사람이 읽은 그 글이 그대로인지만 본다
- 호출은 `ApiCaller` 의 `Api.SCREEN`(하루 상한 `[collector.limits] screen_per_day`) — 원문 HTML 이 `raw/api/` 에 gzip 으로 남는다
- 제목 줄은 `<a>` 글자(`script` · `style` 밖, 공백은 하나로) 중 `line_chars_min` 자 이상이고, 겹친 줄은 하나로 둔다. 요약 · 언론사 · 시각 · 메뉴 글자가 섞여 AI 가 거른다

## 키워드 고르기와 재기

- 수집의 뉴스 키워드와 같은 길이다 — kiwi 빈도순 후보 → AI 고르기(단계 `SCRAPE_KEYWORDS`) → 줄에 있는 글자인지 다시 검사(`accept_news_picks`) → 검색광고의 그 키워드 자기 행 → 제외 키워드 → 후보 검토 → 데이터랩(월간 검색수 큰 순으로 5개씩, 수집과 같은 창) → 뜨는 후보(수집과 같은 문턱)
- AI 에는 줄을 한 번만 넘기고 주제를 붙이게 한다 — 뉴스 키워드 프롬프트처럼 주제마다 같은 줄을 넣으면 입력이 주제 수만큼 곱절이 된다. 같은 키워드가 두 주제로 오면 `[collector] topics` 순서로 앞선 주제 하나로 둔다
- 받은 줄이 0 이거나 AI 고르기가 실패하면 그날 스크래핑은 실패다(종료 코드 1). 검토가 실패하면 캐시 판정만 쓰고 검토 모드를 `FAILED` 로 남긴다
- 데이터랩 재기 · 검토 묶음은 수집과 같은 순서 · 창으로 이 모듈에 따로 두었다 — 측정 때문에 수집 흐름을 고치지 않으려고. 선정에 넣기로 정하면 합친다

## 예약

- `blog schedule install --scrape` — 라벨 `local.blog-auto.scrape`, 시각 `[scrape] schedule_time`, 로그 `scrape.out.log` · `scrape.err.log`. 그 밖은 글 예약(`.claude/rules/run.md` 「예약 (launchd)」)과 같다
- 글 · 댓글 예약과 같은 실행 잠금을 쓴다 — 스크래핑은 기다리지 않아, 글 · 댓글 실행 중에 뜨면 시작 거부로 끝난다(알림). 글 · 댓글 예약은 스크래핑이 끝나기를 기다린다. 글 · 댓글 예약 시각을 바꿀 때 스크래핑 시각과 겹치지 않는지 본다 — 스크래핑 · 함께 도는 수집이 걸리는 시간은 `runs` 의 `SCRAPE` · `COLLECT` 행의 시작 · 끝 시각
- 측정을 접을 때는 예약을 먼저 걷고(`blog schedule remove --scrape`) 코드와 설정 키를 같은 변경에서 걷는다 — 코드를 먼저 걷으면 남은 plist 가 밤마다 사용 오류로 끝나고(알림 없음), 설정 키만 남으면 모르는 키라 모든 명령이 시작을 거부한다
