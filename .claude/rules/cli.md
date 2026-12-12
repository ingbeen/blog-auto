---
paths:
  - "src/blog_auto/cli.py"
  - "src/blog_auto/doctor.py"
  - "tests/test_cli.py"
  - "tests/test_doctor.py"
---

# 명령 — `--help` 밖의 계약

다루는 것 — CLI 명령마다 `--help` 에 없는 계약(종료 코드 · 사람 확인 · 거부하는 경우)과 그 까닭, 화면 문구를 넘기는 법.

여기 없는 것 — 명령 · 옵션은 `uv run blog <명령> --help`, 반복 실행 명령은 `docs/COMMANDS.md`, `blog run` · `blog post` 의 순서는 `.claude/rules/run.md`, `blog usage` · `blog account` 는 `.claude/rules/accounts.md` — 코드는 `cli.py` 에 있지만 이 파일을 열 때 그 규칙은 실리지 않으니 고치기 전에 연다.

명령 · 옵션은 `uv run blog <명령> --help`, 반복 실행 명령은 `docs/COMMANDS.md`. 여기에는 `--help` 에 없는 계약만 둔다.

- `blog run` — 글 + 댓글(수동). 글만은 `blog post`, 댓글만은 `blog comment` — launchd 는 이 둘을 숨은 옵션 `--trigger schedule` 로 따로 부른다(`--help` 에 보이지 않음 — 사람이 칠 일이 없다. 예약일 때만의 동작은 `.claude/rules/run.md` 「예약 (launchd)」). 글 수는 `--post-count`(없으면 `daily_posts`), 댓글 수는 `--comment-count`(이 실행에서 누를 최대 수 — 없으면 하루 상한 `daily_limit` 까지, 뜻은 `.claude/rules/commenter.md` 「상한」). `blog post` 는 앞의 것, `blog comment` 는 뒤의 것을 같은 이름으로 받는다. 왜: 「추후 "blog run"에서 글 갯수와 댓글 갯수를 파라미터로 받을수 있게 하자. 파라미터 네이밍은 글과 댓글을 구분할수 있게 해주고. 파라미터가 없는것은 config를 기본값으로」(사용자) — 댓글 확인 실행에서 「글 1 · 댓글 5」를 하려고 설정 `daily_limit` 을 그동안만 낮춰야 했다
- `blog write` — 다 쓴 뒤 DRAFTED 글을 한 번에 임시저장(`.claude/rules/save.md` 「저장 순서」). 결과 · 재작성에 넘긴 검토 수 · 단계별 사용량(비용 · 시간 · 사용률) · 저장 결과를 보여 준다. 종료 코드 0 은 모든 글이 SAVED(또는 `--no-save` 로 DRAFTED)일 때만
- `blog rewrite` — 글 폴더에 남은 선정 · 리서치로 작성부터 다시 하고(`writer/rewrite.py`), `--keep-draft` 면 작성도 저장된 원고로 두고 검증 · 검토 재작성만(`.claude/rules/writer.md` 「검증과 검사 회차」) — 선정 · 리서치는 호출하지 않아 사용량을 아낀다
  - 원래 글은 최근 글 대조(유사도 · 피할 제목)에서 뺀다. 원래 글 행은 그대로 두고 결과는 새 실행 폴더
  - `research.json` 이 없는 글 폴더는 거부한다. 조립 전에 멈춘 글(한도 · 검사 실패 — `post.json` 없음)은 그 실행의 `select.json` 에서 글 폴더 이름(`post-NN-k<ID>`)의 번호째 선정을 읽고(키워드 ID 가 다르면 거부), `--keep-draft` 는 흐름이 남긴 마지막 원고(`draft-final-N` > `draft-rewrite-N` > `draft.json`)에서 출발한다 — 원고가 없으면 거부. 왜: 「리서치로 소모한 토큰이 아까운데 재사용하고 싶어」 — `[실측] 2026-11-24` 예약 실행 2편째가 리서치 2.29 · 작성 0.51 USD 를 쓰고 검증에서 한도로 멈췄다
- `blog save` — `runs/` 밖의 패키지도 저장한다(posts 는 건드리지 않음). 이미 SAVED 면 목록에 하나 더 생긴다고 알린다. `--confirm` 이면 누르기 직전 대조 요약 · 화면 폴더를 보이고 터미널에서 `y` 를 받아야 누른다. 그 밖의 입력 · 입력 없음은 누르지 않는다. 왜: 사람이 고른 순간에만 계정에 남는 동작을 하게 — 사람이 `post.json` 을 고쳐 다시 저장할 때
- `blog db backup` · `blog db export` — 마이그레이션 없이 열고(`.claude/rules/db.md` 「SQLite」), 없는 DB 는 만들지 않는다
- `blog usage` · `blog account use` · `blog account list` — `.claude/rules/accounts.md` 「사용률 재기」 · 「토큰 파일과 계정 전환」
- `blog doctor` — 점검 항목은 `src/blog_auto/doctor.py` 의 `run_checks`. 실제 호출은 Claude 인증 · 격리(`.claude/rules/agent.md` 「격리 검증」 — 짧은 실제 호출 1번)뿐이고, Claude 키 파일은 내용을 읽지 않는다. 하나라도 정상이 아니면 종료 코드 1. `doctor.py` 는 결과만 만들고 표는 `cli.py` 가 그린다
- `blog scrape` — launchd 는 `--trigger schedule` 로 부른다(`--help` 에 보이지 않음). `[scrape] last_day` 가 지났으면 실행 기록 없이 종료 코드 0. 종료 코드 0 은 스크래핑 오류가 없고 (`[scrape] collect` 면) 수집도 0 일 때만. 스크래핑이 실패하거나 예외로 끝나도 수집은 돌고, 예외는 그 뒤에 다시 던진다(왜는 `.claude/rules/scrape.md` 「범위」). 예약이면 잠금 거부도 알린다
- `blog schedule status` — 상태에 문제가 있으면 종료 코드 1. `install` · `status` · `remove` 는 `--comment` 면 댓글 예약, `--scrape` 면 스크래핑 예약을 다룬다 — 둘을 함께 주면 종료 코드 2
- AI 마무리 — 글 결과 화면(`blog write` · `rewrite` · `run` · `post`)에만 「AI 마무리 — 고친 지적 N건 · 그대로 둔 검토 M건」, 판정 전문은 `gate.json` 의 `finalize` — 알림에는 넣지 않는다
- 등록됨 · 등록 확인 못 함 — 화면(`blog comment` · `blog run`)에는 둘 다 댓글 전문을 함께 보이고, 알림 「댓글」 묶음에는 수만 싣는다
- 화면 문구는 rich `Text` 로 넘긴다 — 문자열을 그대로 넘기면 `[browser]` 같은 대괄호가 rich 마크업으로 읽혀 사라진다
