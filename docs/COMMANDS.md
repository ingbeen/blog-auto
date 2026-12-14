# 실행 명령어

> 실행 명령어는 이 파일에만 둔다 — README · CLAUDE.md 는 이 파일을 가리킨다. 「사람이 하는 것」은 사람이 직접 하는 일, 「Claude 가 돌리는 것」은 말로 부탁하면 Claude 가 골라 돌리는 명령이다. 새 PC · 계정 추가 · 키 만료 때 할 것은 `docs/SETUP.md` 에 둔다.
> 명령과 한 줄 주석만 둔다. 옵션 전체는 `uv run blog <명령> --help`, 동작은 `.claude/rules/cli.md` 「명령」 · `.claude/rules/run.md` 「실행 · 예약」.

## 사람이 하는 것

Claude 는 사용자가 넣으라고 한 것만 이 절에 더한다 — 기능을 더하거나 바꿀 때 명령 · 설정 행을 붙이지 않고, 넣을 만한 것이 생기면 사용자에게 묻는다. 새 명령은 「Claude 가 돌리는 것」, 새 설정 키의 뜻은 `config/config.toml` 주석에 둔다. 있는 줄의 명령 · 키 이름이 바뀌면 그 줄만 고친다. 왜: 기능 커밋마다 「설정 바꾸기」 표에 행이 붙어 사람이 직접 바꾸지 않는 설정까지 쌓였다

### 글 · 댓글 실행

```bash
uv run blog run                                    # 글 → 댓글 — 편수 · 댓글 수는 설정
uv run blog run --post-count 1 --comment-count 5   # 이 실행만 글 1편 · 댓글 5개
uv run blog post --post-count 1                    # 글만 1편 — 수집부터
uv run blog comment --comment-count 5              # 댓글만 5개 — 빼면 하루 상한까지
uv run blog trends                                 # 후보 키워드 보기 — 뜨는 후보 먼저
uv run blog season                                 # 시즌 후보 표 보기 — 급함 · 발행 권장 기간
uv run blog write --keyword "<키워드>"             # 그 키워드로 1편 — 수집 없이
uv run blog write --pick 1                         # 후보에서 알아서 1편 — 같은 날 한 편 더는 post 대신 이것
```

### 설정 바꾸기 — `config/config.toml` · `config/local.toml` 한 줄

말로 부탁해도 된다. 블로그 ID · 블로그명 · 계정 우선순위는 `config/local.toml`(git 제외), 나머지는 `config/config.toml` 이다. 설정은 실행이 시작할 때 읽는다 — 이미 돌고 있는 실행에는 반영되지 않는다.

| 하고 싶은 것 | 고칠 곳 | 반영 |
| --- | --- | --- |
| 하루 편수 | `[run] daily_posts` | 다음 예약 실행부터. 0 이면 글 예약이 시작하지 않고 그 까닭을 알린다(댓글 예약은 그대로 돈다) |
| 하루 댓글 수 · 간격 | `[comment]` 의 `daily_limit`(0 이면 댓글을 달지 않음) · `visits_extra_*`(한 실행에서 여는 글 수 = 오늘 남은 등록 수(`--comment-count` 가 더 작으면 그 수) + 여유) · `read_seconds_*` · `typing_ms_*` · `gap_seconds_*` | 다음 실행부터 |
| 예약 시각 | 글 `[run] post_schedule_time` · 댓글 `[run] comment_schedule_time` | 글은 `uv run blog schedule install`, 댓글은 `uv run blog schedule install --comment` 로 다시 등록한다(plist 를 보이고 y 를 받는다). 안 하면 `blog schedule status`(댓글은 `--comment`)가 「설정과 다릅니다」 — 댓글은 옛 시각에 떠 그 시각이 새 예약 시각 ~ 종료 시각 밖이면 시작하지 않는다 |
| 댓글 예약 종료 시각 | `[run] comment_end_time` | 다음 댓글 예약부터 — 다시 등록하지 않는다. 다른 실행(글 예약 등)이 끝나기를 이 시각까지 기다리고, 이 시각이 지나면 다음 대상(글)을 시작하지 않는다(시작한 대상은 마친다) |
| 계정 우선순위 | `local.toml` 의 `[agent] accounts` 순서 | 다음 실행부터 — 앞 계정부터 여유 기준 안인지 본다 |
| 계정 쉬게 하기 · 다시 쓰기 | `local.toml` 의 `[agent] accounts` 에서 빼기 · 넣기 | 다음 실행부터 — 토큰 파일은 남아 다시 넣으면 바로 쓴다 |
| 계정 추가 · 토큰 만료 | `docs/SETUP.md` 「Claude 장기 토큰 · 계정」 대로 토큰을 저장한 뒤 `local.toml` 의 `[agent] accounts` 에 넣기 | 다음 실행부터 |
| 계정 지우기 | 아래 「계정 지우기」 | 순서를 거꾸로 하면 `blog run` · `post` 가 시작을 거부한다 |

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
uv run blog schedule status    # 글 예약의 시각 · 등록 상태 · 마지막 종료 코드
uv run blog schedule status --comment   # 댓글 예약의 시각 · 등록 상태 · 마지막 종료 코드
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

말로 부탁하면 Claude 가 여기와 「사람이 하는 것」의 「글 · 댓글 실행」 · 「확인」에서 골라 돌린다.

### 글 쓰기 · 임시저장

```bash
uv run blog rewrite --post-dir runs/<실행 키>/<글 폴더>           # 그 글의 선정 · 리서치로 작성부터 다시 → 임시저장 (리서치 사용량을 아낌)
uv run blog rewrite --post-dir runs/<실행 키>/<글 폴더> --keep-draft   # 저장된 원고(한도로 멈춘 글은 마지막 원고)를 둔 채 검증 · 검토 재작성만 → 임시저장
uv run blog save --post-dir runs/<실행 키>/<글 폴더> --confirm    # post.json 을 고친 뒤 다시 임시저장 — 누르기 직전 y 를 받는다
```

### 점검

```bash
uv run blog doctor             # 환경 점검 — Claude 인증 · 격리는 짧은 실제 호출 1번
uv run blog notify test        # 텔레그램 시험 한 통 — 지금 무음인지도 보여 준다
uv run blog season --refresh   # 받을 때가 된 출처만 받고 잴 때가 된 일정의 검색수를 재 표를 보인다 — 뉴스 일정 · 연례 행사 · 재테크 · 정책 일정 · 처음 보는 일정의 검색어는 AI 비용 (예약 실행이 쉴 때)
```

### 사용 한도 · 계정

```bash
uv run blog usage                   # 지금 계정의 5시간 · 7일 사용률 · 다시 차는 시각 (짧은 호출 1번)
uv run blog account use <계정 이름>  # 지금 계정(doctor · usage)을 바꾸고 사용률을 잰다 — 실행은 [agent] accounts 순서로 고름
```

### 예약 실행

```bash
uv run blog schedule install   # 글 예약(blog post) — plist 를 보이고 y 를 받아야 등록, 시각은 설정 [run] post_schedule_time
uv run blog schedule remove    # 글 예약 해제 — bootout · disable · plist 삭제
uv run blog schedule install --comment  # 댓글 예약(blog comment) — 시각은 설정 [run] comment_schedule_time
uv run blog schedule remove --comment   # 댓글 예약 해제
uv run blog schedule install --scrape   # 뉴스 홈 스크래핑 측정 예약 — 시각은 설정 [scrape] schedule_time
uv run blog schedule status --scrape    # 그 예약의 등록 상태 · 마지막 종료 코드
uv run blog schedule remove --scrape    # 측정을 접을 때 — 코드 · 설정 키를 걷기 전에
```

### 가끔

```bash
uv run blog collect            # 수집만
uv run blog scrape             # 뉴스 홈 스크래핑 측정 1회 — 설정 [scrape] collect 면 이어서 수집도 (AI 비용)
uv run blog db backup          # DB 백업 — blog run · post 도 주 1회 한다
```

### 개발

```bash
scripts/check.sh               # 전체 검사 — 단계를 마칠 때 · 세션을 끝낼 때 통과해야 한다
uv run ruff format .           # 포맷 적용
uv sync                        # uv.lock 대로 의존성 맞추기 — 잠금 파일이 바뀐 뒤
```
