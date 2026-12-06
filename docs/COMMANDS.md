# 실행 명령어

> 실행 명령어는 이 파일에만 둔다 — README · CLAUDE.md 는 이 파일을 가리킨다. 「사람이 하는 것」은 사람이 직접 하는 일, 「Claude 가 돌리는 것」은 말로 부탁하면 Claude 가 골라 돌리는 명령이다. 새 PC · 계정 추가 · 키 만료 때 할 것은 `docs/SETUP.md` 에 둔다.
> 명령과 한 줄 주석만 둔다. 옵션 전체는 `uv run blog <명령> --help`, 동작은 `.claude/rules/cli.md` 「명령」 · `.claude/rules/run.md` 「실행 · 예약」.

## 사람이 하는 것

### 글 · 댓글 실행

```bash
uv run blog run               # 글 → 댓글 (글이 편수만큼 임시저장됐을 때만 댓글) — 편수는 [run] daily_posts, 댓글 수는 [comment] daily_limit
uv run blog run --post-count 1 --comment-count 5   # 이 실행만 글 1편 · 댓글 5개까지 (하루 댓글 상한은 그대로)
uv run blog post              # 글만 — 수집 → 선정 → 작성 → 임시저장 → 텔레그램 요약 (daily_posts 가 0 이면 --post-count 1)
uv run blog write --pick 1    # 같은 날 한 편 더 — 수집 없이 쌓인 후보에서 (blog post 를 다시 돌리면 그날 수집 결과를 통째로 바꾼다)
uv run blog comment           # 댓글만 — 답방 → 이웃 찾기(주제별 보기 글에 댓글 · 공감 · 서로이웃 신청) (--comment-count N 이면 이 실행은 N개까지)
```

### 설정 바꾸기 — `config/config.toml` · `config/local.toml` 한 줄

말로 부탁해도 된다. 블로그 ID · 블로그명 · 계정 우선순위는 `config/local.toml`(git 제외), 나머지는 `config/config.toml` 이다. 설정은 실행이 시작할 때 읽는다 — 이미 돌고 있는 실행에는 반영되지 않는다.

| 하고 싶은 것 | 고칠 곳 | 반영 |
| --- | --- | --- |
| 예약 시각 | `[run] schedule_time` | `uv run blog schedule install` 로 다시 등록한다(plist 를 보이고 y 를 받는다). 안 하면 `blog schedule status` 가 「설정과 다릅니다」 |
| 하루 편수 | `[run] daily_posts` | 다음 예약 실행부터. 0 이면 예약 실행이 시작하지 않고 그 까닭을 알린다 |
| 시즌 · 일정 글의 글 주제 후보 | `[blog.themes]` — 형식마다 목록, 첫째가 기본 · 비우면 카테고리의 주제분류 그대로. 이름은 발행 창 「주제 설정」의 글자 그대로(가운데점 붙여 씀 — 틀리면 시작을 거부한다) | 다음 실행부터 (이미 만든 글 패키지는 그 글의 글 주제로 저장) |
| 한 실행의 시즌 글 상한 · 급함 기준 | `[writer] season_posts_max`(0 이면 시즌 글을 고르지 않음) · `[season] urgent_days` | 다음 실행부터 (`blog write --pick` 포함) |
| 시즌 일정의 검색수 문턱 · 다시 재는 간격 | `[season] volume_min`(이보다 작으면 약함) · `measure_every_days` · `measure_strip_words`(손 표 키워드에서 빼고 잴 낱말) | 문턱은 다음 `blog season` · 실행부터, 간격 · 낱말은 다음 시즌 갱신부터 |
| 계정 우선순위 | `local.toml` 의 `[agent] accounts` 순서 | 다음 실행부터 — 앞 계정부터 여유 기준 안인지 본다 |
| 계정 쉬게 하기 · 다시 쓰기 | `local.toml` 의 `[agent] accounts` 에서 빼기 · 넣기 | 다음 실행부터 — 토큰 파일은 남아 다시 넣으면 바로 쓴다 |
| 계정 추가 · 토큰 만료 | `docs/SETUP.md` 「Claude 장기 토큰 · 계정」 대로 토큰을 저장한 뒤 `local.toml` 의 `[agent] accounts` 에 넣기 | 다음 실행부터 |
| 계정 지우기 | 아래 「계정 지우기」 | 순서를 거꾸로 하면 `blog run` · `post` 가 시작을 거부한다 |
| 이웃 찾기 | `[comment]` 의 `theme_pages_max`(한 실행에서 읽는 주제별 보기 목록 쪽 수 — 0 이면 이웃 찾기 안 함) · `buddy_daily_limit`(하루 서로이웃 신청 상한 — 0 이면 이웃 찾기 안 함) · `buddy_chars_*`(신청 메시지 글자 수, 네이버 상한 400 안) | 다음 댓글 실행부터 |
| 답방 기간 | `[comment] reply_visit_days`(최근 며칠 안에 내 글에 댓글을 단 사람까지 — 0 이면 답방 안 함) | 다음 댓글 실행부터 |
| 대표 이미지 색 | `[images] title_card_palettes` 에 배경 · 강조색 한 쌍을 더하거나 빼기, 최근 몇 편의 배경을 피할지는 `title_card_avoid_recent_count` — 흰 글자 · 강조색 대비가 4.5 미만이거나, 배경이 겹치거나, 쌍 수가 피할 편수 이하면 시작을 거부한다 | 다음 실행부터 |
| 하루 댓글 수 · 간격 | `[comment]` 의 `daily_limit`(0 이면 댓글을 달지 않음) · `visits_extra_*`(한 실행에서 여는 글 수 = 오늘 남은 등록 수(`--comment-count` 가 더 작으면 그 수) + 여유) · `read_seconds_*` · `typing_ms_*` · `gap_seconds_*` | 다음 실행부터 |

### 계정 지우기

1. `config/local.toml` 의 `[agent] accounts` 에서 그 이름을 뺀다 — 목록에 남은 이름의 토큰이 없으면 `blog run` · `post` 가 시작을 거부한다
2. 아래를 차례로 친다

```bash
uv run blog account list                     # 「지금 계정」이 지울 계정이면 다음 줄을 먼저
uv run blog account use <남길 계정 이름>       # 지금 계정(doctor · usage 가 쓰는 계정)을 다른 계정으로
rm ~/.blog-auto/keys/claude/<지울 계정 이름>   # 토큰 파일 삭제
```

Cloudflare 계정(생성 사진)은 키 파일만 지운다 — `rm ~/.blog-auto/keys/cloudflare/<지울 가입 이메일>`. 그 토큰은 Cloudflare 대시보드에서 폐기한다(`docs/SETUP.md` 「Cloudflare Workers AI — 생성 사진」)

### 알림이 시킬 때

```bash
uv run blog chrome login       # 「blog chrome login 으로 다시 로그인하세요」 — 「로그인 상태 유지」로 로그인한 뒤 ⌘Q, 그다음 Claude 에게 다시 저장을 부탁한다
```

### 확인

```bash
uv run blog schedule status    # 예약 시각 · 등록 상태 · 마지막 종료 코드
uv run blog account list       # 우선순위 · 쉬는 계정 · 지금 계정 — 우선순위의 계정이 blog run · post 시작을 막으면 [문제] 와 종료 코드 1
uv run blog usage --all        # 계정마다 5시간 · 7일 사용률 · 다시 차는 시각 (계정마다 짧은 호출 1번)
```

### 운영 루틴

명령이 아니라 블로그에서 사람이 꾸준히 하는 일이다. 근거는 블로그 운영 책.

- 예약 발행으로 하루에 나눠서 발행한다 — 몰아서 발행하지 않게(`docs/DESIGN.md` 「범위 · 원칙」). 책의 「하루 1~2개 · 1~2시간 텀」을 보고도 편수 · 간격을 더하지 않았다(사용자 — 발행 글이 늘어날 수 있다)
- 주 1회 10분 통계 점검 — 방문자 · 유입 경로 · 유입 키워드 · 인기 글 패턴 · 다음 주 주제(`uv run blog season` 의 시즌 후보 표). 평소보다 2 ~ 3배 오른 글(방문 분석 그래프가 튄 날 · 인기글의 증가 폭)이 있으면 그 키워드의 연관 검색어로 관련 글 1 ~ 2편을 Claude 에게 부탁한다(`blog write --keyword` — 책의 «묶음 트래픽»)
- 내 글 댓글에 답글, 이웃 블로그 방문 — 내 글에 댓글을 단 사람의 블로그 방문(답방)과 주제별 보기에서 새 블로거에게 댓글 · 서로이웃 신청(이웃 찾기)은 `blog run` · `blog comment` 가 한다
- 서로이웃 신청이 쌓이면 블로그 관리 → 이웃 관리 → 서로이웃 신청 → «보낸신청»에서 본다 — 오래 수락되지 않은 신청의 「신청취소」는 사람이 한다(프로그램은 이 화면을 누르지 않는다)
- 월 1회 반응 좋은 글의 사실 오류 고치기 — 날짜 · 금액 · 일정만. 왜: 책은 발행 뒤 잦은 수정을 저품질 신호로 본다(「발행 후에는 필수적인 오탈자·사실 오류 정도만 최소한으로 수정」). 지난 시즌 글은 고치지 않고 새 글로 다시 쓴다

## Claude 가 돌리는 것

말로 부탁하면 Claude 가 여기서 골라 돌린다.

### 글 쓰기 · 임시저장

```bash
uv run blog write --keyword "<키워드>"                           # 수집 없이 이 키워드로 1편 → 임시저장 (알림은 실패 · 사람이 볼 것이 있을 때만)
uv run blog write --pick 1                                      # 쌓인 후보에서 선정 단계가 골라 1편 → 임시저장 (수집 없음 · 알림은 실패 · 사람이 볼 것이 있을 때만)
uv run blog rewrite --post-dir runs/<실행 키>/<글 폴더>           # 그 글의 선정 · 리서치로 작성부터 다시 → 임시저장 (리서치 사용량을 아낌)
uv run blog rewrite --post-dir runs/<실행 키>/<글 폴더> --keep-draft   # 저장된 원고(한도로 멈춘 글은 마지막 원고)를 둔 채 검증 · 검토 재작성만 → 임시저장
uv run blog save --post-dir runs/<실행 키>/<글 폴더> --confirm    # post.json 을 고친 뒤 다시 임시저장 — 누르기 직전 y 를 받는다
```

### 댓글 · 공감

```bash
uv run blog comment              # 답방 · 이웃 찾기 글에 댓글 · 공감 · 서로이웃 신청
```

### 점검

```bash
uv run blog doctor             # 환경 점검 — Claude 인증 · 격리는 짧은 실제 호출 1번
uv run blog notify test        # 텔레그램 시험 한 통 — 지금 무음인지도 보여 준다
uv run blog trends             # 최근 7일 후보 (--topic 으로 형식 하나 — 값은 --help)
uv run blog season             # 시즌 후보 표 — 일정마다 늦어도 임시저장 · 상태(급함 · 작성됨 등), 받을 때가 된 출처
uv run blog season --refresh   # 받을 때가 된 출처만 받고 잴 때가 된 일정의 검색수를 재 표를 보인다 — 뉴스 일정 · 연례 행사 · 처음 보는 일정의 검색어는 AI 비용 (예약 실행이 쉴 때)
```

### 사용 한도 · 계정

```bash
uv run blog usage                   # 지금 계정의 5시간 · 7일 사용률 · 다시 차는 시각 (짧은 호출 1번)
uv run blog account use <계정 이름>  # 지금 계정(doctor · usage)을 바꾸고 사용률을 잰다 — 실행은 [agent] accounts 순서로 고름
```

### 예약 실행

```bash
uv run blog schedule install   # plist 를 보이고 y 를 받아야 등록 — 시각은 설정 [run] schedule_time
uv run blog schedule remove    # 해제 — bootout · disable · plist 삭제
```

### 가끔

```bash
uv run blog collect            # 수집만
uv run blog db backup          # DB 백업 — blog run · post 도 주 1회 한다
```

### 개발

```bash
scripts/check.sh               # 전체 검사 — 단계를 마칠 때 · 세션을 끝낼 때 통과해야 한다
uv run ruff format .           # 포맷 적용
uv sync                        # uv.lock 대로 의존성 맞추기 — 잠금 파일이 바뀐 뒤
```
