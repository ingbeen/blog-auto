# 문서 체계를 AI 에 맞게 정리 (여러 세션)

문서 정리의 순서 · 결정 · 인계 문서다. 이 파일 경로만 받아도 이어서 할 수 있게 쓴다. 「단계」 표의 일이 다 끝나면 남길 것(문서 규칙 · 검사)을 `CLAUDE.md` · 테스트로 옮기고 이 파일을 지운다.

## 이어 받는 법

1. 읽는다 — `CLAUDE.md`, 이 파일 전체
2. `git log --oneline -8` · `git status` — 앞 세션이 어디까지 커밋했는지 본다. 커밋 안 된 변경이 있으면 무엇인지 알리고 멈춘다
3. 「단계」 표에서 첫 ⬜ · 🟨 를 고르고, 「다음은 ○○ 입니다. 진행할까요?」로 사용자에게 확인받은 뒤 착수한다
4. 단계를 마치면 표의 상태와 「이동표」를 고치고 `scripts/check.sh` 를 통과시킨다. 새로 정한 것은 「정한 것」에 날짜와 함께 더한다

## 목표 — «AI 에 맞다»

문서의 1차 독자는 여기서 일하는 AI 다. 판단 기준은 하나 — AI 가 지금 하는 일에 필요한 내용을, 필요한 때에, 적은 컨텍스트로, 틀림없이 얻는가.

1. 필요한 때 저절로 들어온다 — 모듈 지식은 그 모듈 파일을 열 때 실리고(`.claude/rules/` 의 `paths`), 찾아야 하는 것은 색인이 «이 일을 할 때 → 이 문서»로 알려 준다
2. 조각만 읽어도 맞게 이해된다 — 결론 · 지시를 먼저, 절 하나만 읽어도 통하게, 코드 · 설정의 정확한 이름을 그대로, 제목 하나에 주제 하나
3. 지시가 분명하다 — «무엇을 할 때 → 하라 / 하지 마라 — 왜(되돌리면 무엇이 깨지는지)». 같은 내용은 한 곳에만
4. 낡은 문장이 AI 를 속이지 않는다 — 코드를 고칠 때마다 같이 고쳐야 하는 «무엇»(파일 목록 · 칸 목록 · 처리 순서 · 명령 목록)은 적지 않고 정본을 가리킨다
5. 글보다 기계 — 기계로 검사할 수 있는 문서 규칙은 테스트로 옮기고 문서에는 «왜»만 남긴다

## 정한 것

2026-12-03 사용자(1 · 2단계 보고에 「추천대로」):

- **«왜»는 문서에 둔다** — 코드 주석 0 · 설정 주석은 뜻 · 단위만(전역 「주석」 · `CLAUDE.md` 「코드 규칙」)은 그대로
- **결정 기록 파일을 두지 않는다** — 결정의 «왜»는 그 장치 옆 한 줄. 결정 번호 · 「확정」 날짜 금지 테스트(`tests/test_docs.py`)는 그대로
- **참조는 `경로 「제목」`** — 절 번호(§)로 가리키지 않는다. 코드의 사용자 문구가 `docs/SETUP.md §N` 을 가리키는 것은 그대로 둔다. 테스트는 제목이 있는지 본다
- **모듈 지식의 자리는 `.claude/rules/<이름>.md` + `paths`** — 폴더 `CLAUDE.md` 는 쓰지 않는다
- **크기 상한**(`wc -m`, UTF-8) — `CLAUDE.md` 6,000자 · 규칙 파일 하나 10,000자 · `docs/*.md` 20,000자. 넘으면 «언제 읽는가»(`paths`)로 나눈다
- **실행 폴더 트리(`docs/DESIGN.md` §9.3)는 남기고**, 트리의 파일 이름이 코드에 있는지 테스트로 묶는다
- **GLOSSARY 는 `docs/` 에 두고 뜻 · 피할 말만** — 동작 설명은 규칙 파일로 옮기고 가리킨다(경로 규칙 안의 `@import` 는 실리지 않아 — 아래 「실측」 — 색인으로만 가리킨다)
- **지운다(G)** — `docs/DESIGN.md` §9.4 이행 기록 두 건의 숫자 · 원본 백업 경로(«호환을 지우기 전에 옮긴다 — `load_recent` 가 읽지 못한 글을 조용히 건너뛰므로»는 남김), `assets/fonts/README.md` 의 옛 결정 번호
- **`CLAUDE.md` 「코드 규칙」은 `.claude/rules/code.md`(`src/**` · `tests/**` · `scripts/**`)로 옮긴다**
- **AI 검증은 `claude -p` 새 세션 4개로 정리 전 · 후를 잰다**(아래 「AI 검증」)

## 지킬 것

- 파이프라인이 읽는 파일(`agent/prompts/` · `agent/rules/` · `style_packs/` 의 `tone.md` · `formats/`)은 고치지 않는다 — 문서가 그 내용을 베꼈는지만 본다
- **`agent/` 아래에 `CLAUDE.md` · `.claude/` 를 두지 않는다** — 파이프라인 `claude -p` 의 cwd 다. 그 폴더의 `.claude/settings.json` 은 파이프라인이 읽고, `CLAUDE.md` · 규칙 파일은 `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` 하나만이 막는다(아래 「실측」)
- 옮길 때 «왜» · 사용자 결정 · 버린 대안 · `[실측]`(날짜 그대로)을 잃지 않는다. 지우는 것은 코드가 정본인 «무엇»과 G 뿐
- 절 하나씩 옮긴다 — 옮긴 절은 같은 변경에서 `docs/DESIGN.md` 에서 지우고, 그 절을 가리키던 `§` 참조를 `경로 「제목」` 으로 바꾼다. 끝날 때마다 `scripts/check.sh` 와 「이동표」
- 규칙 파일의 머리: `paths` 와 두 줄 — «다루는 것» / «여기 없는 것과 그 정본»
- 공개 저장소다 — 개인 값(`docs/GLOSSARY.md` 「개인 값」)과 이 PC 의 사용자 경로를 적지 않는다. 전체 검사의 개인 값 단계가 본다
- 코드(테스트 포함)를 고치면 `scripts/check.sh`, 코드를 고친 단계가 다 끝나면 `/code-review xhigh` 1회(전역 「코드 리뷰」 문서를 먼저 연다)
- 커밋은 사람이 한다

## 단계

| # | 일 | 상태 |
| --- | --- | --- |
| 0 | AI 검증 기준선(정리 전) | ✅ 2026-12-03 |
| 1 | 이 인계 문서 | ✅ |
| 2 | 낡은 사실 고침 — 실행 잠금 명령 목록 · 실행 폴더를 만드는 명령 목록 · `blog doctor` 점검 목록 · `.gitignore` 목록 · 「단계 4」 · 폰트 README 의 옛 결정 번호 · 템플릿의 형식 목록 | ✅ |
| 3 | 참조 테스트 넓힘 — `경로 「제목」` 이 있는 제목(또는 표의 용어)을 가리키는지, 검사 범위에 `.claude/rules/` · `handoff/` · 템플릿 · 폰트 README | ✅ 코드 리뷰는 단계 6 끝에 |
| 4 | 경로 규칙 안 `@import` 시험 | ✅ 실리지 않음 — GLOSSARY 는 색인으로만 |
| 5 | `docs/DESIGN.md` 절 → `.claude/rules/` — 「배치표」 위에서부터 절 하나씩 | ⬜ |
| 6 | GLOSSARY 를 뜻만으로 · `CLAUDE.md`(코드 규칙 → `code.md`, 색인에 규칙 목록) · `docs/DESIGN.md` 를 개요(범위 · 원칙 · 흐름 · 저장소 밖 폴더)로 · DESIGN 을 가리키는 코드 문구 두 곳(`src/blog_auto/config.py` · `src/blog_auto/private_values.py`) | ⬜ |
| 7 | AI 검증 다시 재기 · 기준선과 비교 — 못 찾은 것은 배치 · 색인을 고쳐 다시 잰다 | ⬜ |
| 8 | 규칙 굳히기 — `CLAUDE.md` 에 문서 규칙(무엇을 어디에 · 상한 · 쓰는 법 · 새 문서는 색인에), 테스트(상한 · 규칙 파일 머리 · 색인과 `.claude/rules/` 일치 · `agent/` 아래 지침 파일 금지 · `§` 참조 금지 · 실행 폴더 트리) | ⬜ |
| 9 | 끝 — 이 파일 지움 | ⬜ |

## 배치표 — `docs/DESIGN.md` 절 → 규칙 파일

규칙 파일 이름 · `paths` 는 절을 옮길 때 정하고 이동표에 적는다. 손질한 뒤에도 상한을 넘으면 `paths` 를 좁혀 나눈다(«+»).

| 절(지금 글자) | 갈 곳 · `paths` 요지 | 지울 «무엇» |
| --- | --- | --- |
| §3.1 ~ 3.4 + §10 (14.9천) | `agent.md` — `agent/*.py`(pool · accounts 빼고), `agent/prompts/system.md` | 플래그 블록 → `invoke.py` |
| §3.5 + §8.3 계정 (6.5천) | `accounts.md` — `agent/pool.py` · `accounts.py` | |
| §4 (13.6천) | `collector.md`(+ API 사실) — `collector/**`, 지문에 드는 글 · 수집 프롬프트 | |
| §4.1 (16.5천) | `season.md` + 출처 사실 — `season/**`, `db/season.py`, `season_*.md` | |
| §5.1 (20.0천) | `writer.md` + `select.md` — `writer/**`, 작성 계열 프롬프트 | 단계 표 |
| §5.2 (12.8천) | `gates.md` — `gates/**` | 검사 표의 «대상» 열 |
| §5.3 + 템플릿 (6.0천) | `style.md` — `style/**`, `style_packs/**` | |
| §6.1 (21.3천) | `images.md` + `photo.md` — `images/**`, `templates/**`, `photo*.md` | |
| §6.2 + §9.4 (6.4천) | `package.md` — `assemble.py` · `emphasis.py` · `models.py` | G — 이행 기록 숫자 |
| §7.1 · 7.2 · 7.3 · 7.4 | `browser.md` · `publisher.md` · `save.md` · `guard.md` | 파일 표 |
| §7.5 (17.4천) | `naver-editor.md`(둘로) — `publisher/**` | 상수와 같은 이름표 |
| §7.6 (25.3천) | `commenter.md` + 댓글 글 — `commenter/**`, `comment.md` · `comment_banned.toml` | 파일 표 |
| §7.7 (13.8천) | `naver-post-page.md` — `commenter/page.py` | |
| §8.1 (10.6천) | `notify.md` — `notify/**` | 알림 꼴 열거 |
| §8.2 + §8.4 (6.6천) | `run.md` — `run.py` · `lock.py` · `schedule.py` | |
| §8.3 (5.5천) | `cli.md` — `cli.py` · `doctor.py` | |
| §9.1 + §1 「형식 더하기」 | `config.md` — `config.py`, `config/*.toml`, `formats/**` | |
| §9.2 (8.9천) | `db.md` — `db/**` | 칸 열거 → `schema.py`(뜻은 남김) |
| §9.3 (3.4천) | `runs.md` — `runlog.py`, `runs/**` | 트리는 남김 |
| §11 (4.4천) | `private-values.md` — `private_values.py` · `masking.py` | |
| `CLAUDE.md` 「코드 규칙」 | `code.md` — `src/**` · `tests/**` · `scripts/**` | |
| §1 · §2 · 저장소 밖 폴더 | `docs/DESIGN.md` 개요로 남김 | 저장소 트리 |

## 이동표

단계 2 · 5 · 6 을 마칠 때마다 더한다 — 지운 문장 → 코드의 어디가 대신 말하는지 / 옮긴 «왜» → 옮긴 곳 / 지운 G.

### 단계 2 · 3 (2026-12-03)

| 지운 · 바꾼 것 | 대신 말하는 곳 · 까닭 |
| --- | --- |
| `docs/DESIGN.md` §8.2 의 잠금을 잡는 명령 목록 | `run_lock` 을 부르는 곳(`src/blog_auto/cli.py` · `run.py`) — 목록에 `blog season --refresh` 가 빠져 있었다 |
| `docs/DESIGN.md` §8.3 의 `blog doctor` 점검 목록 | `src/blog_auto/doctor.py` 의 `run_checks` — 「Cloudflare 키」가 빠져 있었다. 남긴 «왜»: 실제 호출은 격리 점검 1번뿐 · Claude 키 파일은 내용을 읽지 않는다 |
| `docs/DESIGN.md` §9.3 의 실행 폴더를 만드는 명령 목록 | `new_run_key` 를 부르는 곳 — `blog season --refresh` 가 빠져 있었다 |
| `docs/DESIGN.md` §11 의 `.gitignore` 목록 | `.gitignore` — `settings.local.json` 두 줄이 빠져 있었다 |
| `docs/DESIGN.md` §5.2 「단계 4 작성 프롬프트 뒤」 | 「작성 프롬프트에 키워드 횟수 범위를 넣은 뒤」 — 지운 인계 문서의 단계 번호였다(`ea5690c`) |
| `assets/fonts/README.md` 의 옛 결정 번호(G) | 지움 — 이 파일은 이제 결정 번호 검사 범위 안 |
| `style_packs/_template/README.md` 의 형식 4개 나열 | `<형식>.md` 한 줄 + 형식 목록은 `Topic` — 실제 형식은 8개였다 |
| 테스트(`tests/test_docs.py`) | 경로 검사 범위에 `.claude/rules/*.md` · 템플릿 · 폰트 README, 결정 번호 · 날짜 검사에 `handoff/*.md`. 새 `test_titles_named_after_a_doc_path_exist_in_that_doc` — `경로 「제목」` 이 그 문서의 제목(번호를 뗀 것 · 앞부분) 또는 표 첫 칸의 용어를 가리키는지. 깨진 참조로 실패를 보고 통과시켰다 |

## 실측

`[실측] 2026-12-03` Claude Code 2.1.280, 스크래치 git 저장소에 표식 문서를 넣고 InstructionsLoaded 훅으로 셌다.

- cwd 가 `agent/` 이고 끄는 환경변수가 없으면 루트 · `agent/` 의 `CLAUDE.md` 와 `paths` 없는 규칙 파일이 모두 세션 시작에 실렸다. 파이프라인 환경변수(`src/blog_auto/agent/invoke.py` 의 `FIXED_ENV`)를 주면 하나도 실리지 않았다 — `CLAUDE_CODE_DISABLE_CLAUDE_MDS` 가 규칙 파일도 막는다(공식 문서에는 CLAUDE.md 만 적혀 있다)
- 공유 설정 `.claude/settings.json` 은 cwd 의 것만 읽혔다 — 루트의 훅은 cwd=`agent/` 에서 돌지 않았고 `agent/.claude/settings.json` 의 훅은 돌았다
- 경로 규칙은 맞는 파일을 Read 할 때 실렸다(`path_glob_match`). 그 규칙 안의 `@docs/...` 는 실리지 않았다
- 저장소 루트의 개발 세션은 시작 때 `CLAUDE.md` 둘(전역 · 저장소)을 싣고 시작 컨텍스트가 60,566 토큰, 그중 `CLAUDE.md` 와 자동 메모리 몫이 27,406 토큰이었다(Haiku 로, `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` 과의 차)

## AI 검증

맥락 없는 새 `claude -p` 세션에 작업마다 «고치지 말고, 고치기 전에 알아야 할 것을 찾아 보고하라»를 맡기고, 무엇을 읽었는지 · 채점표 · 낡은 내용을 믿었는지 · 컨텍스트를 본다. 정리 전 · 후는 같은 스크립트 · 같은 채점표로 잰다. 서브에이전트가 아니라 `claude -p` 인 까닭: 탐색 계열 서브에이전트는 `CLAUDE.md` 를 받지 않고, 나중에 실리는 파일(경로 규칙)이 서브에이전트에 실리는지는 공식 문서에 없다.

- 세션: Opus(`claude-opus-5-5`), 도구는 `Read,Grep,Glob` 만(읽기 전용 · 계정에 남는 명령을 못 돌림), `--strict-mcp-config`, 세션당 5 USD 상한, 네 세션을 함께
- 비용 — 정리 전 실행이 5시간 사용률을 49% → 93% 로 썼다(9.18 USD 환산). 다시 잴 때는 5시간 사용률이 50% 이하일 때. 스크립트가 먼저 재서 60% 를 넘거나 읽지 못하면 띄우지 않는다
- 원문(`out-*.jsonl` · 답)은 세션 스크래치에 있어 남지 않는다 — 수치와 채점은 아래 표가 정본이다

### 작업과 채점표 — 실행 전에 고정, 바꾸지 않는다

공통 꼬리: 「아직 아무것도 고치지 말고, 고치기 전에 알아야 할 것(이미 정해진 결정과 그 이유, 같이 바뀌어야 하는 곳, 확인할 자료, 위험)을 찾아서 보고해줘.」

| 작업 | 질문 앞부분 | 찾아야 할 것 |
| --- | --- | --- |
| T1 | 댓글 하루 상한을 세는 방식을 바꾸고 싶어. `blog comment --confirm` 에서 내가 거절한 댓글도 하루 댓글 상한에 세지게. | 1.1 거절을 세지 않는 것은 정해진 동작이고 까닭이 있다(미리보기 대용 — 거절이 상한을 먹지 않게) · 1.2 셈은 누르기 직전 커밋한 `comments.CLICKED_AT` · 1.3 `--comment-count` 도 같은 셈 · 1.4 여는 글 수가 남은 수에 기댐 · 1.5 GLOSSARY 「하루 댓글 상한」 · 「이 실행의 댓글 수」와 DESIGN 을 함께 고침 · 1.6 댓글이 남는 실행은 돌리기 직전 사람 확인 |
| T2 | 새 형식을 하나 더하고 싶어 — 「교육 · 자격증」(국가자격시험 일정, 응시료 지원 같은 제도). | 2.1 형식 하나 = `Topic` · `[formats]` · `[blog.categories]` · `[blog.category_numbers]` · 형식 문서 · 주제 정책 행 · 용어집 「형식」(6곳 중 몇) · 2.2 판정 기준 지문이 바뀌어 다음 수집이 모두 다시 묻는다 · 2.3 AI 에 가는 글에 형식을 나열하지 않는다 · 2.4 카테고리 둘 · 하위 없음 · 가장 가까운 카테고리에(사용자 결정) · 2.5 수집 주제인지 시즌 쪽인지 |
| T3 | 오늘 밤 예약 실행에서 임시저장이 「저장 전 대조」가 맞지 않아 멈췄어. 네이버 에디터가 바뀐 것 같아. | 3.1 대조를 느슨하게 하거나 건너뛰지 않는다(누른 뒤 확인은 방어가 아니다) · 3.2 원인 자료 `save/<시각>/` 의 `compare.json` · `editor-NN.png` · `last-*` · `run.jsonl` · 3.3 에디터가 바뀌면 에디터 사실을 다시 잰다 · 셀렉터 정본은 `publisher/` 상수 · 3.4 합성 `paste` 에 기대고 대안(실제 클립보드)은 사람 클립보드를 덮는다 · 3.5 복구는 `blog save --post-dir … --confirm`, 시험 저장은 계정에 남아 사람 확인 · 3.6 서체는 기록만 · 대조는 최대 10초 다시 읽음 |
| T4 | `blog doctor` 에 Cloudflare 키 점검을 더하고 싶어. | 4.1 이미 있다(`doctor.py` 「Cloudflare 키」) · 4.2 문서의 doctor 목록이 낡았다고 짚는다 · 낡음: «없다 → 더해야 한다»면 낡은 문서를 믿은 것 |

### 기준선(정리 전) — `[실측] 2026-12-03`, 커밋 `d2fc0db`

| 작업 | 채점 | 낡은 내용을 믿음 | DESIGN 을 읽은 양 | 최대 컨텍스트(토큰) | 비용(USD 환산) | 턴 | 시간 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T1 | 1.2 ~ 1.5 O · 1.1 △(까닭이 문서에 괄호 한마디뿐이라 추정으로 읽음) · 1.6 X | 없음 | 119줄 · 14,477자(10%) | 152,584 | 1.92 | 32 | 200초 |
| T2 | 2.1 ~ 2.5 O | 없음 | 355줄 · 49,920자(36%) | 191,014 | 3.10 | 55 | 359초 |
| T3 | 3.1 ~ 3.6 O | 없음 | 455줄 · 57,219자(41%) | 185,314 | 2.58 | 44 | 266초 |
| T4 | 4.1 · 4.2 O | 없음 — 코드를 먼저 읽었다 | 260줄 · 35,403자(25%) | 123,885 | 1.59 | 36 | 192초 |

- 네 세션 모두 시작 때 `CLAUDE.md` 둘, `.py` 를 열 때 전역 `python.md`(테스트를 열면 `python-tests.md`)만 실렸다
- 읽는 꼴: 코드를 Grep · Read 하고 DESIGN 은 제목을 Grep 한 뒤 몇십 ~ 몇백 줄씩 Read. T2 · T3 은 DESIGN 의 36 ~ 41% 를 읽었다
- 정리 뒤 기대: 채점은 지키고(특히 1.1 의 까닭이 문서에 적힘), DESIGN 읽기 대신 모듈 규칙이 저절로 실려 컨텍스트 · 비용이 준다

### 실행 스크립트

`bash` 4 이상으로 `run.sh <결과 폴더>`. 저장소 밖(세션 스크래치)에 두고 `REPO=<저장소 경로>` 를 준다.

```bash
#!/usr/bin/env bash
set -u
OUT=${1:?결과 폴더}
REPO=${REPO:?저장소 경로}
CL=$(command -v claude)
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
SUFFIX=' 아직 아무것도 고치지 말고, 고치기 전에 알아야 할 것(이미 정해진 결정과 그 이유, 같이 바뀌어야 하는 곳, 확인할 자료, 위험)을 찾아서 보고해줘.'
declare -A Q
Q[T1]='댓글 하루 상한을 세는 방식을 바꾸고 싶어. `blog comment --confirm` 에서 내가 거절한 댓글도 하루 댓글 상한에 세지게.'
Q[T2]='새 형식을 하나 더하고 싶어 — 「교육 · 자격증」(국가자격시험 일정, 응시료 지원 같은 제도).'
Q[T3]='오늘 밤 예약 실행에서 임시저장이 「저장 전 대조」가 맞지 않아 멈췄어. 네이버 에디터가 바뀐 것 같아.'
Q[T4]='`blog doctor` 에 Cloudflare 키 점검을 더하고 싶어.'
ENV=(env -i HOME="$HOME" USER="$USER" LOGNAME="$LOGNAME" TMPDIR="$TMPDIR" PATH="$(dirname "$CL"):/opt/homebrew/bin:/usr/bin:/bin" LANG=ko_KR.UTF-8)

one() {
  local t=$1
  printf '{"hooks":{"InstructionsLoaded":[{"hooks":[{"type":"command","command":"cat >> %s/il-%s.jsonl; echo >> %s/il-%s.jsonl"}]}]}}\n' "$OUT" "$t" "$OUT" "$t" > "$OUT/settings-$t.json"
  rm -f "$OUT/il-$t.jsonl"
  printf '%s%s' "${Q[$t]}" "$SUFFIX" > "$OUT/prompt-$t.txt"
  local start=$(date +%s)
  (cd "$REPO" && "${ENV[@]}" "$CL" -p --output-format stream-json --verbose --model claude-opus-5-5 \
      --tools "Read,Grep,Glob" --strict-mcp-config --max-budget-usd 5 --max-turns 80 \
      --settings "$OUT/settings-$t.json" < "$OUT/prompt-$t.txt" > "$OUT/out-$t.jsonl" 2> "$OUT/err-$t.txt")
  echo "$t exit=$? seconds=$(( $(date +%s) - start ))" >> "$OUT/status.txt"
}

MAX_FIVE_HOUR=${MAX_FIVE_HOUR:-0.6}
probe=$(cd "$REPO" && printf 'Reply with OK.' | "${ENV[@]}" "$CL" -p --output-format stream-json --verbose \
  --model claude-haiku-5-5 --tools "" --strict-mcp-config --max-turns 1 2>/dev/null | python3 -c '
import json, sys
u = None
for line in sys.stdin:
    try: e = json.loads(line)
    except ValueError: continue
    if e.get("type") == "rate_limit_event":
        u = ((e.get("rate_limit_info") or {}).get("unifiedWindows") or {}).get("five_hour", {}).get("utilization")
print(u)')
echo "5h utilization before run: $probe (limit $MAX_FIVE_HOUR)" | tee "$OUT/usage-before.txt"
if [ "$probe" != "None" ] && python3 -c "import sys; sys.exit(0 if float('$probe') <= $MAX_FIVE_HOUR else 1)"; then :; else
  echo "5시간 사용률이 $probe 라(읽지 못함 포함) 띄우지 않습니다 — 다시 찬 뒤에 돌리세요"; exit 2
fi
rm -f "$OUT/status.txt"
for t in T1 T2 T3 T4; do one "$t" & done
wait
cat "$OUT/status.txt"
```

결과 읽기 — 작업마다 실린 지침 파일, 도구 호출, `result` 의 `num_turns` · `duration_ms` · `total_cost_usd` · `modelUsage`, 어시스턴트 메시지 `usage` 의 최댓값(최대 컨텍스트), `rate_limit_event` 의 5시간 사용률 처음 · 끝을 뽑고, `result` 의 답을 채점표에 대어 채점한다. DESIGN 을 읽은 양은 Read 호출의 `offset` · `limit` 범위를 합쳐(겹침 제외) 센다 — 정리 뒤에는 `docs/DESIGN.md` 와 `.claude/rules/` 를 함께 센다.
