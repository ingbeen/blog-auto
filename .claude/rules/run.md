---
paths:
  - "src/blog_auto/run.py"
  - "src/blog_auto/lock.py"
  - "src/blog_auto/schedule.py"
  - "tests/test_run.py"
  - "tests/test_lock.py"
  - "tests/test_schedule.py"
---

# 실행 · 예약 — `blog run` · `blog post` · launchd

다루는 것 — `blog run` · `blog post` 한 번의 순서(사전 점검 · 잠금 · 백업 · 수집 · 글 · 댓글 · 요약)와 종료 코드, 글 · 댓글 예약(launchd)을 나눈 까닭과 등록 · 해제 · 확인하는 법, 예약 실행만의 동작(잠금 대기 등).

여기 없는 것 — 단계마다의 속은 그 규칙 파일(수집 `.claude/rules/collector.md` · 글 `.claude/rules/writer.md` · 저장 `.claude/rules/save.md` · 댓글 `.claude/rules/commenter.md`), 실행 시각 · 편수는 `config/config.toml` 의 `[run]`, 예약을 거는 명령은 `docs/COMMANDS.md` 「예약 실행」.

## `blog run` · `blog post`

`blog run` 은 아래 순서 전부(실행 기록 `COMMAND=RUN`), `blog post` 는 7 의 댓글을 뺀 것이다(`COMMAND=POST`).

1. 사전 점검 — 하나라도 걸리면 실행 기록 없이 거부(예약 실행이면 거부를 알림): 알림을 켰는데 텔레그램 값 없음, 과금 가드, Claude 키 파일(존재 · 비어 있지 않음 · 권한 600 — `doctor` 와 같은 검사. 계정 우선순위가 있으면 그 계정마다 토큰 파일, `.claude/rules/accounts.md` 「계정 고르기」), 글 예약인데 `daily_posts = 0`(`--post-count` 가 있어도), 쓸 편수 0. 편수는 `--post-count`, 없으면 `daily_posts`
   - 하루 편수(`daily_posts`)는 사람이 정한다 — 1편이 한 계정 5시간 한도를 크게 써 2편째는 다른 계정이 쓸 수 있다(1편의 양과 고르는 법은 `.claude/rules/accounts.md` 「계정 고르기」)
2. 동시 실행 잠금 `~/.blog-auto/run.lock` (`fcntl.flock`, `lock.py`) — 잠금을 잡는 명령(`run_lock` 을 부르는 곳)이 같은 파일을 잡고, 잡혀 있으면 기다리지 않고 거부한다 — 글 · 댓글 예약만 기다린다(아래 「예약 (launchd)」). 잠금 파일은 지우지 않는다(지우면 다른 프로세스가 새 파일을 잠가 둘이 같이 돈다). 왜: 같은 날 수집이 겹치면 그날 결과를 통째로 바꾸는 규칙(`.claude/rules/db.md` 「SQLite」)이 서로의 행을 지우고 사용 한도를 두 배로 쓴다 — 크롬은 프로필 잠금으로 이미 막힌다
3. `runs` 에 시작 기록(`COMMAND=RUN` · `POST`) — 끝 기록이 없으면 중단된 실행
4. 주 1회 백업 — 오늘이 `backup_weekday` 이고 그날 백업 파일(`data/backups/blog-<YYYYMMDD>-*.db`, 수동 `blog db backup` 포함)이 없으면. 실패하면 경고하고 계속
5. 수집 — 키가 없거나 API 인증이 실패하거나 모르는 예외로 멈춰도 최근 `select_candidate_days` 일의 이전 후보로 이어서 쓴다. 키 · 인증은 [긴급], 그 밖은 [수집 실패], 종료 코드는 1. 왜: API 가 하루 흔들려도 그날 글을 지킨다 — 그날 뉴스 키워드는 빠지고, 그 기간에 후보가 없으면 선정에서 멈춘다
   - 수집 뒤 시즌 갱신(`.claude/rules/season.md` 「시즌 달력」)과 시즌 검색량 재기(`.claude/rules/season-volume.md` 「언제 재나」) — 예외로 멈춰도 「시즌 갱신」 묶음에 경고로 남기고 저장된 일정으로 이어서 쓴다. 종료 코드는 바꾸지 않는다 — 그날 시즌 후보가 낡을 뿐 글은 쓴다
6. 선정 → 글마다 리서치 · 작성 · 검사 · 이미지 · 조립 → 다 쓴 뒤 한 번에 임시저장 (`.claude/rules/save.md` 「저장 순서」)
7. 댓글(`blog run` 만 — 수동 실행이다. 예약은 댓글을 따로 돌리고 이 조건을 보지 않는다, 아래 「예약 (launchd)」) — 임시저장한 글 수가 그 실행의 편수와 같을 때만, `blog comment` 와 같은 본문(`comment_in_run`)을 같은 실행 기록 안에서 부른다. 크롬은 저장이 닫은 뒤 다시 띄운다. 수집 실패는 보지 않는다. 아니면 「댓글 안 함」(`--no-save` 도). 댓글 단계의 모르는 예외는 잡아 요약에 싣고, 댓글 도중 끊기면(Ctrl-C) 「끊겼습니다」로 끝 기록을 남긴 뒤 다시 던진다 — 이미 저장한 글의 요약 알림을 잃지 않게. 왜: 「무조건 임시저장이 1건 이상이면서 "daily_drafts" 수만큼 성공해야된다」(사용자) — 글 한 편이 잠깐 실패해도 그 밤 댓글은 0 이다(받아들임)
8. 요약 알림 → 끝 기록. 알림을 못 보내도 종료 코드는 그대로 두고 까닭을 요약(`notify_error`) · 화면에 남긴다
- 모르는 예외로 죽으면 [긴급] 알림 → 끝 기록(종료 코드 1 · 오류) → 예외를 다시 던진다. 알림 문구를 만들다 죽어도 끝 기록은 남는다
- 종료 코드 0 은 수집이 오류 없이 끝나고 모든 글이 SAVED(`--no-save` 면 DRAFTED)일 때만. `blog run` 은 거기에 댓글을 돌려 그 결과가 `blog comment` 의 종료 코드로 0 일 때만 — 댓글을 안 한 실행(선정이 편수보다 적게 고른 경우 · `--no-save` 포함)은 1. 왜: `blog run` 의 일에 댓글이 들어서다(예약의 댓글은 댓글 예약의 종료 코드 — `blog schedule status --comment`). 글의 판정(`write_exit_code`)은 `blog write` · `rewrite` 가 같이 쓰므로, 댓글 조건은 `run.py` 가 따로 본다

## 예약 (launchd)

- 예약은 글과 댓글 둘이다(라벨 · 명령 · 로그 이름은 `schedule.py` 의 `RUN_JOB` · `COMMENT_JOB`) — 글 예약은 `blog post --trigger schedule` 을 `[run] post_schedule_time` 에, 댓글 예약은 `blog comment --trigger schedule` 을 `[run] comment_schedule_time` 에. `install` · `status` · `remove` 는 `--comment` 로 댓글 예약을 다룬다
  - 왜 나눴나: 「예약실행시 글쓰기와 댓글을 분리하고 싶어」(사용자 결정 2026-12-12) — 실행 기록 · 종료 코드 · 알림이 따로라 한쪽이 실패해도 다른 쪽은 돈다. 대가: 댓글 예약은 그 밤 글 결과를 보지 않아 글이 실패한 밤에도 댓글을 단다(위 7 의 «편수만큼 저장했을 때만»은 수동 `blog run` 에만 남는다). 글 예약을 쉬는 `daily_posts = 0` 은 댓글 예약을 멈추지 않는다 — 댓글을 쉬려면 `[comment] daily_limit = 0`(크롬을 띄우지 않고 요약에 「[멈춤]」 한 줄로 끝난다)
  - 글 예약의 라벨(`local.blog-auto.run`) · 로그 이름(`run`)은 `blog run` 을 부르던 때 그대로다 — 바꾸면 옛 plist 를 따로 걷어야 한다
- `blog schedule install` 이 설정의 시각으로 plist 를 만들어 **내용을 보이고 터미널에서 `y` 를 받아야** 쓰고 등록한다(입력 없음 · 그 밖은 하지 않음)
  - 실행: `/usr/bin/caffeinate -i <repo>/.venv/bin/blog <명령> --trigger schedule`, `StartCalendarInterval` 의 시 · 분, `WorkingDirectory` 는 저장소. `RunAtLoad` 를 두지 않아 등록만으로는 돌지 않는다
  - `EnvironmentVariables` 는 `PATH` · `LANG` · `TZ` 만. **토큰은 plist 에 넣지 않는다** (실행 시 키 파일에서 읽음)
  - `PATH` 맨 앞은 등록할 때 셸의 PATH 에서 찾은 claude 설치 폴더(링크를 따라가지 않음 — 버전 폴더를 가리키는 링크라 업데이트 뒤에도 같은 자리), 그 뒤 `/usr/bin:/bin`. 시스템 경로만이면 claude 를 찾지 못한다 (`[실측] 2026-11-17`)
  - 표준출력 · 에러: `~/Library/Logs/blog-auto/<로그 이름>.out.log` · `.err.log` — launchd 는 폴더를 만들지 않아 install 이 만든다
  - 순서: plist 쓰기 → `plutil -lint` → (로드돼 있으면 bootout 하고 사라질 때까지 기다림 — 내리는 중에 다시 등록하면 「Bootstrap failed: 5」) → `enable` → `bootstrap`
- 해제(`remove`)는 `launchctl bootout` **과** `launchctl disable` 둘 다 (하나만 하면 재부팅 후 되살아나거나 반쯤 꺼진 상태가 됨) + plist 삭제. 다시 설치하면 install 이 `enable` 부터 한다
- 상태는 `launchctl print`(지금 로드됨 — 바깥 칸의 state · runs · last exit code)와 `print-disabled`(재부팅 후)로 따로 보고, plist 의 시각이 설정과 · 명령이 코드와 다르면 다시 install 하라고 알린다. 왜 명령도 보나: 예약은 작업 트리의 코드로 돌아, 명령이 바뀐 코드가 들어온 뒤 다시 등록하지 않은 plist 는 사용 오류(종료 코드 2)로 끝나고 알림도 없다
  - `launchctl print` 에는 같은 이름(state 등)이 안쪽 칸(탭 둘)에도 있어 바깥 칸(탭 하나)만 읽는다 (`[실측] 2026-11-19`)
- 예약 실행만의 동작 — 글 예약은 `run.py`, 댓글 예약은 `cli.py` 의 `comment` 가 한다
  - 잠금 대기: 잠금이 잡혀 있으면 `WAIT_POLL_SECONDS` 마다 다시 잡는다 — 글 예약은 `[run] post_schedule_wait_minutes` 분까지, 댓글 예약은 `[run] comment_end_time` 까지(남은 시간을 분으로 내림). 넘으면 시작 거부를 알린다. 수동 실행 · 스크래핑 예약은 기다리지 않는다. 왜: 편수가 늘어 글이 댓글 시각을 넘기거나(`[실측] 2026-12-12` 글 2편 42분 · 댓글 1시간 51분), 잠든 사이 두 예약을 다 놓쳐 깨어날 때 함께 뜨면 늦게 잡은 쪽이 그날을 통째로 잃는다. 글 예약의 상한은 댓글 예약의 가장 긴 실행보다 길게 둔다 — `[comment] daily_limit` 를 올리면 함께 본다. 스크래핑 예약과 겹칠 때 «늦은 쪽이 거부됨»(`.claude/rules/scrape.md` 「예약」)은 스크래핑 쪽에 그대로 남는다
  - 댓글 예약은 텔레그램 값을 잠금 전에 본다 — 알림을 켰는데 값이 없으면 종료 코드 1(화면만, `blog post` 사전 점검과 같다). 끝나면 정상이든 아니든 요약 한 통(`.claude/rules/notify.md` 「메시지 종류」), 크롬을 띄우기 직전에 사람이 켜 둔 전용 크롬을 끈다(`.claude/rules/browser.md` 「브라우저」). 예외로 끝나면 「예약 blog comment 실패 알림」
  - 댓글 예약의 종료 시각 `[run] comment_end_time` — 예약 시각부터 종료 시각 전까지(자정을 넘을 수 있다, `schedule.py` 의 `window_end`)만 돈다. 그 밖에 뜨면 잠금을 잡지 않고 실행 기록 없이 시작 거부를 알린다. 돌다가 종료 시각이 지나면 다음 대상 · 이웃 찾기 목록 쪽을 시작하지 않고 멈춘다 — 시작한 대상은 앞 글과의 쉬는 시간(`gap_seconds_*`)부터 마쳐 종료 시각 뒤에 글이 열릴 수 있고, 이 실행 상한처럼 정상 끝(종료 코드 0 · 확인 필요 줄 없음). 잠금을 잡았을 때 이미 지났으면 크롬을 띄우지 않고 종료 코드 1(「댓글 멈춤」). 수동 `blog comment` · `blog run` 은 보지 않는다
    - 왜: 「이러한 체크나 댓글실행중에도 5시가 되면 종료. 즉. 나는 00시30분부터 5시 안에 예약을 종료하고싶어」 → 「04:45로 해줘」(사용자 결정 2026-12-14). 하던 글을 끊지 않는 까닭: 입력 · 「등록」 중에 끊으면 «등록 확인 못 함» 기록과 요약 알림을 잃고, 글 안에서 멈춰 그 행을 건너뜀으로 닫으면 이웃 찾기 블로거가 «만난 블로그»로 영구히 빠진다(`.claude/rules/commenter.md` 「이웃 찾기」). 대가: 종료 시각을 넘겨 끝난다 — `[실측] 2026-12-14` 등록까지 간 150건 중 대상 하나(쉬는 시간 포함)가 가장 길게 8분 31초 · 댓글 AI 호출 211번 중 최장 11.7초. AI 호출이 멈추면 그 시간 제한(`[agent] timeout_seconds`)까지 더 넘을 수 있다 — 받아들임(사용자 2026-12-14)
    - 글 예약이 종료 시각까지 끝나지 않거나 맥이 늦게 깨면 그 밤 댓글은 0 이다(시작 거부 알림)
- 잠든 사이 놓친 실행은 launchd 가 깨어날 때 돌린다(`man launchd.plist` — 여러 번 놓쳐도 한 번). 늦은 시작을 막지 않는다(댓글 예약은 위 종료 시각이 지났으면 시작하지 않는다) — 알림 「[blog-auto]」 줄의 시각으로 보인다(이 맥은 `pmset` 의 `sleep 0`). 절전 해제 예약(`pmset`)은 하지 않는다 — 사람이 시험해 보고 정했다
- 뉴스 홈 스크래핑 측정은 따로 예약한다 — `blog schedule install --scrape`(라벨 · 시각 · 로그는 `.claude/rules/scrape.md` 「예약」). `install` · `status` · `remove` 가 `--scrape` 로 그 예약을 다룬다
- 예약 시각(`post_schedule_time` · `comment_schedule_time`)은 밤으로 두되 00:00 정각은 피하고, 댓글 예약은 글 예약이 보통 끝나는 시각 뒤로 둔다. 왜: 업무 시간과 사용 한도 창이 겹치지 않게 밤에 돌리고, 00:00 은 날짜가 바뀌는 시각이라 오늘 날짜 · 하루 상한 · 「어제까지」 데이터의 경계에 걸린다. 겹치면 댓글이 기다리지만 그만큼 종료 시각(`comment_end_time`)까지 쓸 시간이 준다
