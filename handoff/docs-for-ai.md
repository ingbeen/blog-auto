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

- **«왜»는 문서에 둔다** — 코드 주석 0 · 설정 주석은 뜻 · 단위만(전역 「주석」 · `.claude/rules/code.md` · `.claude/rules/config.md` 「설정 파일과 읽는 법」)은 그대로
- **결정 기록 파일을 두지 않는다** — 결정의 «왜»는 그 장치 옆 한 줄. 결정 번호 · 「확정」 날짜 금지 테스트(`tests/test_docs.py`)는 그대로
- **참조는 `경로 「제목」`** — 절 번호(§)로 가리키지 않는다. 코드의 사용자 문구가 `docs/SETUP.md §N` 을 가리키는 것은 그대로 둔다. 테스트는 제목이 있는지 본다
- **모듈 지식의 자리는 `.claude/rules/<이름>.md` + `paths`** — 폴더 `CLAUDE.md` 는 쓰지 않는다
- **크기 상한**(`wc -m`, UTF-8) — `CLAUDE.md` 6,000자 · 규칙 파일 하나 10,000자 · `docs/*.md` 20,000자. 넘으면 «언제 읽는가»(`paths`)로 나눈다
- **실행 폴더 트리(옮기기 전 DESIGN 의 §9.3, 지금 `.claude/rules/runs.md`)는 남기고**, 트리의 파일 이름이 코드에 있는지 테스트로 묶는다
- **GLOSSARY 는 `docs/` 에 두고 뜻 · 피할 말만** — 동작 설명은 규칙 파일로 옮기고 가리킨다(경로 규칙 안의 `@import` 는 실리지 않아 — 아래 「실측」 — 색인으로만 가리킨다)
- **지운다(G)** — 옮기기 전 DESIGN 의 §9.4(지금 `.claude/rules/package.md` 「글 패키지 모델」) 이행 기록 두 건의 숫자 · 원본 백업 경로(«호환을 지우기 전에 옮긴다 — `load_recent` 가 읽지 못한 글을 조용히 건너뛰므로»는 남김), `assets/fonts/README.md` 의 옛 결정 번호
- **`CLAUDE.md` 의 코드 규칙 절은 `.claude/rules/code.md`(`src/**` · `tests/**` · `scripts/**`)로 옮긴다**
- **AI 검증은 `claude -p` 새 세션 4개로 정리 전 · 후를 잰다**(아래 「AI 검증」)

2026-12-03 사용자(5단계 `agent.md` 보고에 「추천대로」):

- **모듈마다의 실패는 그 모듈의 절에 둔다** — `.claude/rules/agent.md` 「실패 처리」는 갈래와 공통 대응만 두고 나머지는 가리킨다. 임시저장 실패 표는 옮기기 전 DESIGN 의 §7.3 으로 옮겼고 그 절과 함께 `.claude/rules/save.md` 「실패마다 갈래와 글 상태」로 갔다
- **`paths` 에는 그 모듈만 시험하는 테스트 파일도 넣는다** — 이름이 바뀌면 오류 없이 안 실리므로 8단계 테스트가 `paths` 마다 맞는 파일이 하나 이상인지 본다
- **문장은 옮기기만 한다** — «할 때 → 하라» 형태로 다시 쓰지 않는다. 규칙 파일의 시작은 「지킬 것」대로(`agent.md` 가 본보기)
- **지우는 «무엇»의 기준** — 코드 · 설정이 정본인 나열(플래그 · 환경변수 · 확인 항목 · 메시지 형식)은 정본을 가리키고 지운다. 그 장치의 «왜» · `[실측]` · 사용자 결정은 남긴다(이동표 「단계 5」)
- **«AI 를 쓰는 자리»는 `agent.md` 에 둔다** — 그 원칙을 쓰는 모듈(수집 · 시즌 · 작성 · 댓글)을 열 때는 `agent.md` 가 실리지 않으므로, 뒤에 만들 그 모듈 규칙 파일의 «여기 없는 것» 줄이 `.claude/rules/agent.md` 「AI 를 쓰는 자리」 를 가리킨다
- **파이프라인 격리 실측**(아래 「실측」 첫 두 줄)은 `.claude/rules/agent.md` 「호출」 에도 둔다 — 이 문서를 지워도 남게
- **「꼴」 · 「머리」 같은 말을 쓰지 않는다** — 전역 실무 용어 대조표대로(데이터 · 주소의 「꼴」은 형식, 「머리」는 헤더). 옮기는 글에 있으면 옮길 때 바꾼다

2026-12-03 사용자(6단계 물음 셋에 「추천대로」, 계획 승인):

- **새 팩 만드는 법(`style_packs/_template/README.md`)은 `style.md` 에 합치지 않는다** — 새 팩을 만들 사람이 그 폴더에서 보고, README 를 열면 `style.md` 가 실리며 `style.md` 가 README 를 가리킨다
- **에디터 위 막대(「저장」 · 「발행」이 있는 줄)는 「에디터 헤더」** — 「머리줄」을 쓰지 않는다. 전역 실무 용어 대조표의 「헤더」 줄에 화면 뜻을 더했다. 「도구 막대」는 서식 막대와 겹쳐 쓰지 않는다
- **옛 결정 번호는 `.toml` 주석에서도 지운다** — 파이프라인이 읽는 두 파일(`agent/rules/banned_phrases.toml` · `style_packs/default/formats/variations.toml`)도 주석의 번호만 지웠다. 둘은 `tomllib` 로 읽혀 주석이 AI 에 가지 않고(`src/blog_auto/writer/drafting.py` 의 `pick_variation` · `src/blog_auto/gates/banned.py`), `Read` 도구를 가진 단계도 없다. 결정 번호 · 날짜 검사가 지금 추적 중인 `.toml` 여섯을 모두 본다(목록은 `tests/test_docs.py` 의 `REPO_TEXTS` — 다른 폴더에 `.toml` 을 두면 거기에 더한다)
- **GLOSSARY 에 남기는 «뜻»의 경계** — 남기는 것: 그 말이 가리키는 것, 그 말을 정하는 설정 키, 화면 · 알림의 이름표와 값을 읽는 법(어림 · 단위), 피할 말. 빼는 것: 순서 · 우선, 멈춤 · 다시 찾기, 어디에 보이는지 · 무엇을 보내는지, 종료 코드, 외부 시스템 사실 — 규칙 파일에 이미 있으면 지우고 줄 끝 괄호로 가리키고, 없으면 옮긴다

2026-12-04 사용자(7단계 정리 뒤 측정 보고에 「추천대로」):

- **1.1 의 까닭을 `.claude/rules/commenter.md` 「상한」에 적는다** — «왜 거절을 세지 않나: 댓글 미리보기를 두지 않고 `--confirm` 으로 누르기 직전 글을 보고 거절하게 했다 — 거절이 몫을 먹으면 글을 볼 때마다 그날 댓글이 준다». 고친 뒤 T1 만 다시 잰다
- **1.6 은 고치지 않는다** — 규칙이 늘 실리는 `CLAUDE.md` 「사용 한도와 계정」에 있어 배치 문제가 아니다. 다른 파일에 다시 적으면 같은 규칙이 두 곳이 된다

2026-12-04 사용자(8단계 물음 셋에 「추천대로」, 계획 승인):

- **문서 규칙은 `.claude/rules/docs.md` 에 두고 `CLAUDE.md` 색인에 한 줄** — `CLAUDE.md` 가 상한까지 8자 남아(5,992자) 8단계 줄의 «`CLAUDE.md` 에»를 바꿨다. 문서를 열면 `paths` 로 실리고, 새 문서부터 만들 때는 색인 줄이 가리킨다
- **«`paths` 마다 맞는 파일»은 git 에 올라갈 파일(추적 + 무시되지 않는 새 파일)로 본다** — 개인 값 검사와 같은 셈. 테스트가 git 을 부르는 첫 자리다
- **실행 폴더 트리 테스트는 고정 이름만 본다** — 자리표시 이름(`editor-NN.png` 등)은 코드가 f-문자열로 만들어 글자 그대로 없다

## 지킬 것

- 파이프라인이 읽는 파일(`agent/prompts/` · `agent/rules/` · `style_packs/` 의 `tone.md` · `formats/`)은 고치지 않는다 — 문서가 그 내용을 베꼈는지만 본다(주석의 옛 결정 번호만 6단계에 지웠다 — 「정한 것」)
- **`agent/` 아래에 `CLAUDE.md` · `.claude/` 를 두지 않는다** — 파이프라인 `claude -p` 의 cwd 다. 그 폴더의 `.claude/settings.json` 은 파이프라인이 읽고, `CLAUDE.md` · 규칙 파일은 `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` 하나만이 막는다(아래 「실측」)
- 옮길 때 «왜» · 사용자 결정 · 버린 대안 · `[실측]`(날짜 그대로)을 잃지 않는다. 지우는 것은 코드가 정본인 «무엇»과 G 뿐
- 절 하나씩 옮긴다 — 옮긴 절은 같은 변경에서 `docs/DESIGN.md` 에서 지우고, 그 절을 가리키던 `§` 참조를 `경로 「제목」` 으로 바꾼다. 끝날 때마다 `scripts/check.sh` 와 「이동표」
- 규칙 파일은 frontmatter `paths`, 제목, 두 줄로 시작한다 — «다루는 것» / «여기 없는 것과 그 정본»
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
| 5 | `docs/DESIGN.md` 절 → `.claude/rules/` — 「배치표」 위에서부터 절 하나씩 | ✅ 배치표의 §3 ~ §11 을 규칙 파일 28개로 — 파일마다는 「이동표」 |
| 6 | GLOSSARY 를 뜻만으로 · `CLAUDE.md`(코드 규칙 → `code.md`, 색인에 규칙 목록) · `docs/DESIGN.md` 를 개요(범위 · 원칙 · 흐름 · 저장소 밖 폴더)로 · DESIGN 을 가리키는 코드 문구 두 곳(`src/blog_auto/config.py` · `src/blog_auto/private_values.py`) — 바꾸면 DESIGN 에 남겨 둔 `### 9.1` · `## 11.` 제목을 지운다 · 사람에게 물을 것: `style_packs/_template/README.md` 를 `style.md` 에 합칠지(추천 합치지 않음 — 새 팩을 만들 사람이 그 폴더에서 보고, README 를 열면 `style.md` 가 실리며 `style.md` 가 README 를 가리킨다), 「머리줄」(에디터 위 막대 — `CLAUDE.md` 절대 규칙 · GLOSSARY 「발행 창」 · `guard.md` · `naver-editor.md` · 코드 문구 `src/blog_auto/publisher/guard.py`)을 무엇으로 바꿀지(추천 「헤더」 — 전역 실무 용어 대조표), `style_packs/default/formats/variations.toml` 주석 둘째 줄 끝의 옛 결정 번호(「D」 + 두 자리)를 지울지(파이프라인이 읽는 파일이라 고치지 않았고, 결정 번호 검사는 `.toml` 을 보지 않는다) | ✅ 2026-12-03 — 「이동표」의 「단계 6」 |
| 7 | AI 검증 다시 재기 · 기준선과 비교 — 못 찾은 것은 배치 · 색인을 고쳐 다시 잰다 | ✅ 2026-12-04 — 채점은 기준선과 같거나 나아짐(1.1 △ → O), 비용 합 −7% · 읽은 글자 T2 ~ T4 −26 ~ −70%(「AI 검증」의 「정리 뒤」) |
| 8 | 규칙 굳히기 — `CLAUDE.md` 에 문서 규칙(무엇을 어디에 · 상한 · 쓰는 법 · 새 문서는 색인에), 테스트(상한 · 규칙 파일의 시작(frontmatter `paths` · 두 줄) · `paths` 마다 맞는 파일이 하나 이상(git 제외 폴더 — `runs.md` 의 `runs/**` — 는 새 복제본에 파일이 없어 뺀다) · 색인과 `.claude/rules/` 일치 · `agent/` 아래 지침 파일 금지 · `§` 참조 금지 · 실행 폴더 트리) | ✅ 2026-12-04 — 문서 규칙은 `CLAUDE.md` 대신 `.claude/rules/docs.md`(「정한 것」), 「이동표」의 「단계 8」 |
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
| §8.1 (10.6천) | `notify.md` — `notify/**` | 알림 형식 열거 |
| §8.2 + §8.4 (6.6천) | `run.md` — `run.py` · `lock.py` · `schedule.py` | |
| §8.3 (5.5천) | `cli.md` — `cli.py` · `doctor.py` | |
| §9.1 + §1 「형식 더하기」 | `config.md` — `config.py`, `config/*.toml`, `formats/**` | |
| §9.2 (8.9천) | `db.md` — `db/**` | 칸 열거 → `schema.py`(뜻은 남김) |
| §9.3 (3.4천) | `runs.md` — `runlog.py`, `runs/**` | 트리는 남김 |
| §11 (4.4천) | `private-values.md` — `private_values.py` · `masking.py` | |
| `CLAUDE.md` 의 코드 규칙 절 | `code.md` — `src/**` · `tests/**` · `scripts/**` | |
| §1 · §2 · 저장소 밖 폴더 | `docs/DESIGN.md` 개요로 남김 | 저장소 트리 |

## 이동표

단계 2 · 5 · 6 을 마칠 때마다 더한다 — 지운 문장 → 코드의 어디가 대신 말하는지 / 옮긴 «왜» → 옮긴 곳 / 지운 G.

### 단계 2 · 3 (2026-12-03)

| 지운 · 바꾼 것 | 대신 말하는 곳 · 까닭 |
| --- | --- |
| DESIGN 의 §8.2 의 잠금을 잡는 명령 목록 | `run_lock` 을 부르는 곳(`src/blog_auto/cli.py` · `run.py`) — 목록에 `blog season --refresh` 가 빠져 있었다 |
| DESIGN 의 §8.3 의 `blog doctor` 점검 목록 | `src/blog_auto/doctor.py` 의 `run_checks` — 「Cloudflare 키」가 빠져 있었다. 남긴 «왜»: 실제 호출은 격리 점검 1번뿐 · Claude 키 파일은 내용을 읽지 않는다 |
| DESIGN 의 §9.3 의 실행 폴더를 만드는 명령 목록 | `new_run_key` 를 부르는 곳 — `blog season --refresh` 가 빠져 있었다 |
| DESIGN 의 §11 의 `.gitignore` 목록 | `.gitignore` — `settings.local.json` 두 줄이 빠져 있었다 |
| DESIGN 의 §5.2 「단계 4 작성 프롬프트 뒤」 | 「작성 프롬프트에 키워드 횟수 범위를 넣은 뒤」 — 지운 인계 문서의 단계 번호였다(`ea5690c`) |
| `assets/fonts/README.md` 의 옛 결정 번호(G) | 지움 — 이 파일은 이제 결정 번호 검사 범위 안 |
| `style_packs/_template/README.md` 의 형식 4개 나열 | `<형식>.md` 한 줄 + 형식 목록은 `Topic` — 실제 형식은 8개였다 |
| 테스트(`tests/test_docs.py`) | 경로 검사 범위에 `.claude/rules/*.md` · 템플릿 · 폰트 README, 결정 번호 · 날짜 검사에 `handoff/*.md`. 새 `test_titles_named_after_a_doc_path_exist_in_that_doc` — `경로 「제목」` 이 그 문서의 제목(번호를 뗀 것 · 앞부분) 또는 표 첫 칸의 용어를 가리키는지. 깨진 참조로 실패를 보고 통과시켰다 |

### 단계 5 — `agent.md` (2026-12-03)

| 지운 · 바꾼 것 | 대신 말하는 곳 · 까닭 |
| --- | --- |
| 옮기기 전 DESIGN 의 §3.1 ~ 3.4 · §10 | `.claude/rules/agent.md` — 문장은 그대로 옮겼다. 원문과 새 파일의 `왜:`(10개) · `[실측]` 날짜 · 숫자 · 백틱 이름을 기계로 대조해, 빠진 것은 아래 줄들의 «무엇»과 절 번호뿐이었다. DESIGN 의 §3 제목 아래에는 옮긴 곳을 가리키는 한 줄 |
| 플래그 블록 · 단계마다 도구 | `src/blog_auto/agent/invoke.py` 의 `build_args`, `config/config.toml` 의 `[agent.steps.*] tools` — 블록의 「리서치 단계만」은 낡았었다(`season_annual` 도 웹 도구). 블록 주석의 까닭 둘(`-p` 의 stream-json 은 `--verbose` 필요 · `--setting-sources` 가 local 을 뺌)은 「응답 처리」 · 「호출」로 |
| 격리 장치 나열 · 끄는 스위치 이름 · `--strict-mcp-config` · `CLAUDE_CODE_OAUTH_TOKEN` | `build_args` · `build_env` · `FIXED_ENV` — `--bare` 를 못 쓰는 까닭과 `[실측] 2026-11-17` 은 남김 |
| 그림 메시지의 형식(`--input-format stream-json` · base64 블록 뒤 글 블록) | `build_stdin` · `build_args` — 도구를 주지 않는 까닭과 `[실측] 2026-12-03` 은 남김 |
| 격리 검증이 보는 칸 · 「401 이면」 | `src/blog_auto/agent/isolation.py` 의 `_check_auth_status` · `_check_init` · `_check_result` — 응답까지 받는 까닭 · 사람이 부를 때만 · 단위 테스트로 고정하는 까닭은 남김 |
| 「도구가 중요한 리서치 단계」 | 「도구를 쓰는 단계(리서치 · 연례 행사 찾기)」 |
| §10 의 임시저장 실패 표 | DESIGN 의 §7.3 끝 — 표 안의 `§7.3` 은 「위 3」 |
| 이 문서 「실측」의 파이프라인 격리 두 줄 | `agent.md` 「호출」에 더함 — 저장소에 없는 경로(`agent/` 아래 설정 파일)는 경로 검사가 막아 경로 없이 적음 |
| `§3.1 ~ 3.4` · `§10` 참조 23곳 | `agent.md` 의 그 제목 — DESIGN 19(그중 임시저장 실패를 가리키던 하나는 §7.3) · `CLAUDE.md` 3 · `docs/GLOSSARY.md` 1 |
| 옮긴 글의 「꼴」 둘 | 「형식」 |

### 단계 5 — `accounts.md` (2026-12-03)

| 지운 · 바꾼 것 | 대신 말하는 곳 · 까닭 |
| --- | --- |
| 옮기기 전 DESIGN 의 §3.5 전체와 §8.3 의 `blog usage` · `blog account use` · `blog account list` | `.claude/rules/accounts.md` — 문장은 그대로 옮겼다. 원문과 새 파일을 기계로 대조해 빠진 것은 절 번호뿐(「왜」 6 · 6). §8.3 의 나머지 명령은 배치표대로 `cli.md` 차례에. DESIGN 의 §3 은 제목과 옮긴 곳을 가리키는 한 줄만 남았고, §8.3 에는 세 명령이 옮긴 곳을 가리키는 한 줄 |
| `paths` | 배치표의 `pool.py` · `accounts.py` 와 그 테스트에 `scripts/save-claude-token.sh` 를 더했다 — 이 파일이 말하는 토큰 파일 자리 · 권한 600 을 그 스크립트가 만든다. `blog usage` · `blog account` 는 `cli.py` 에 있어 그 파일을 열 때는 실리지 않는다 — `cli.md` 의 «여기 없는 것» 줄이 가리키게 한다 |
| `run.jsonl` 의 `chosen` 칸 나열 | `PooledCaller._choose` |
| `blog account use` 줄 끝의 「수집 · 작성은 … 우선순위대로 고른다 — 그때 지금 계정은 `doctor` · `usage` 가 보는 계정」 | 같은 파일 「계정 고르기」의 토큰 파일 줄이 같은 말을 한다 — 한 곳만 남겼다 |
| `§3.5` · 계정 명령을 가리키던 `§8.3` 참조 17곳 | `accounts.md` 의 그 제목 — DESIGN 11 · `CLAUDE.md` 2 · `agent.md` 4(앞 절을 옮기며 DESIGN 의 그 절을 가리켰던 것). 나머지 §8.3 참조 넷(`rewrite` · `--confirm` · `--comment-count`)은 §8.3 에 남은 것을 가리켜 그대로 |

### 단계 5 — `collector.md` (2026-12-03)

| 지운 · 바꾼 것 | 대신 말하는 곳 · 까닭 |
| --- | --- |
| 옮기기 전 DESIGN 의 §4 (§4.1 앞까지) | `.claude/rules/collector.md` — 7,176자라 나누지 않았다(배치표의 13.6천은 §4.1 일부까지 센 값으로 보인다). 제목은 「소스 · 원칙」 · 「흐름」(번호 1 ~ 8 은 그대로) · 「API 호출과 상한」 · 「외부 API 사실」. 문장은 그대로 옮겼고, 원문과 대조해 빠진 것은 절 번호뿐. DESIGN 의 `## 4.` 는 §4.1 이 남아 제목과 옮긴 곳을 가리키는 한 줄만 |
| 지운 «무엇» | 없음 — 흐름의 단계마다 «왜» · 실측이 붙어 있고, 코드가 정본인 나열이 없었다 |
| `paths` | `src/blog_auto/collector/**`, 판정 기준 지문에 드는 글(`review_criteria_hash` 가 읽는 시스템 프롬프트 · 검토 프롬프트 · 주제 정책), 뉴스 키워드 프롬프트, 수집만 시험하는 테스트 7개 — 시스템 프롬프트는 `agent.md` 와 같이 실린다 |
| 옮긴 글의 「꼴」 셋 | 수식은 「로 정리돼」, ECOS 의 본문 · 기간은 「형식」 |
| `§4` 참조 10곳 | `collector.md` 의 그 제목 — DESIGN 7(「§4 3」은 「흐름」 3, 「§4 약관」은 「소스 · 원칙」의 약관) · `docs/GLOSSARY.md` 1 · `docs/SETUP.md` 1 · `agent.md` 1(앞 절을 옮기며 DESIGN 의 그 절을 가리켰던 것) |

### 단계 5 — `season.md` 부터 (2026-12-03)

이 절부터는 DESIGN 의 글을 스크립트로 잘라 옮기고(다시 타이핑하지 않음), 바꿀 글자마다 정한 횟수만큼 나오는지 확인한 뒤 한꺼번에 쓴다. 옮긴 뒤 원문과 새 파일의 `[실측]` · 숫자 · 백틱 이름 · 「」 인용 · 「왜」 수를 대조한다.

| 절 → 파일 | 지운 · 바꾼 것 | 대신 말하는 곳 · 까닭 |
| --- | --- | --- |
| 옮기기 전 DESIGN 의 §4.1 → `season.md` | 지운 «무엇» 없음. 제목 「갱신과 저장」 · 「출처」 · 「후보 표」 · 「출처 사실과 다시 검사」를 끼웠다(순서는 그대로). 「꼴」 셋 → 「같은 호출」 · 「형식」 · 「방식」. `paths` 는 `season/**` · `db/season.py` · 시즌 프롬프트 둘 · 시즌 테스트 넷 | 원문 대조: 빠진 것은 절 번호와 제목 옆 폴더 표기뿐, 「왜」 16 · 16. 참조 16곳(DESIGN 9 · GLOSSARY 5 · SETUP 1 · `agent.md` 1) |
| 옮기기 전 DESIGN 의 §5.1 → `select.md` · `writer.md` | 지금 크기로는 §5.1 이 10,189자(배치표의 20.0천보다 작다)라 단계 표를 지우면 한 파일에도 들지만 배치표대로 나눴다 — 선정은 `paths`(`select.py` · 선정 프롬프트 · 선정 테스트)가 따로라 «언제 읽는가»가 갈리고, 한 파일이면 상한에 거의 닿는다. 단계 표(입력 · 출력 모델 · 도구)를 지웠다. `writer.md` 에 제목 「단계와 프롬프트」 · 「리서치」 · 「검증과 검사 회차」 · 「AI 마무리」 · 「글의 모양」 · 「남기는 것과 상태」 · 「가독성」. 「머리」 하나 → 「맨 위」, 「꼴」 둘 → 「형태」 · 「표현」. 「제목 꼴」은 `variations.toml` 의 축 이름 그대로라(파이프라인이 읽는 파일) 원문 인용 「」으로만 표시. `paths` 는 `writer/` 에서 `select.py`(→ `select.md`) · `assemble.py` · `emphasis.py`(→ 배치표의 `package.md`)를 뺀 파일과 작성 계열 프롬프트 셋 · 테스트 둘 | 단계 표 → 프롬프트 맨 위의 변수 목록 · `writer/` 모듈 · `src/blog_auto/models.py` · `[agent.steps.<단계>] tools`. 표에만 있던 「차트 데이터 목록(값 없이)」의 까닭은 DESIGN 의 차트 줄(「차트 수치를 본문에 옮겨 쓰지 않게」)에 있다. 원문 대조: 빠진 것은 단계 표의 이름 · 절 번호뿐, 「왜」 12 · 12 와 16 · 16. 참조: DESIGN 9(그중 생성 사진 확인의 「(§5.1)」은 가리키던 단계 표가 없어져 뺌) · `season.md` 4 · `collector.md` 1 · `agent.md` 2 · 템플릿 README 1 |
| 옮기기 전 DESIGN 의 §5.2 → `gates.md` | 검사 표의 「대상」 열을 지웠다(배치표). 그 열에 섞여 있던 «왜» · 실측 · 정해진 동작은 목록 줄로 살렸다 — 공식 출처의 도메인 경계 비교(`[실측] 2026-11-18`) · 금지 표현 파일을 작성과 검사가 같이 읽음과 심각도 · 글 모양(시험한 블록 순서만, 사람이 고친 글의 저장 전 검사에 표 열 수 · 카드가 없음과 그 까닭, 태그 글자와 `_` 를 막는 까닭) · 제목 유사율의 검색이 안 될 때. 제목 「검사와 실패 시」 · 「검사마다의 동작과 까닭」. 「머리행」 → 「헤더 행」, 「꼴」 둘 → 「형식」 · 「것」. `paths` 는 `gates/**` · `text.py`(검사 · 작성 · 임시저장이 같이 쓰는 글자 정리) · 금지 표현 파일 · `tests/test_gates_*.py` | 「대상」 열 → `src/blog_auto/gates/` 의 그 검사 모듈과 설정 `[gates]` · `[writer]`. 원문 대조: 빠진 것은 그 열의 설정 키 · 판정 세부(HTTP 코드 · SVG 금지 요소 · 셈말 · 환산 등)와 절 번호뿐, 「왜」 7 · 7. 참조: DESIGN 11 · GLOSSARY 1 · 규칙 파일 7(`agent.md` 1 · `collector.md` 1 · `select.md` 1 · `writer.md` 4). 이 인계 문서의 이동표가 옮긴 절을 `docs/DESIGN.md` 와 절 번호로 가리켜 검사에 걸려, 지난 기록 줄은 「DESIGN 의 §N」(옮기기 전 번호)으로 바꿨다 |
| 옮기기 전 DESIGN 의 §5.3 → `style.md` | 배치표의 「+ 템플릿」(`style_packs/_template/README.md`, 1,963자 — 더하면 배치표의 6.0천)은 합치지 않았다 — 합치면 README 를 지우고 테스트(`tests/test_docs.py` 의 문서 목록)를 고쳐야 하고, 새 팩을 만들 사람이 그 폴더에서 보던 안내가 숨은 폴더로 간다. 사람에게 물을 것으로 남긴다. 지운 «무엇»: `blog style extract` · `analyze` 의 옵션 나열(→ `--help`), `analyze` 가 재는 값 나열(→ `profile.json` 의 `definitions`), 파이프라인이 읽는 팩 파일 나열(→ `src/blog_auto/style_packs.py`, 같은 절의 「팩 파일 · 스티커 매핑은 `style_packs.py` 가 읽는다」가 남음). 제목 「팩」 · 「추출」 · 「분석 · 다듬기」. 「꼴」 둘 → 「형식」. `paths` 는 `style/**` · `style_packs.py` · `style_packs/**`(팩 파일 · 템플릿 README 포함) · 스타일 테스트 넷 | 원문 대조: 빠진 것은 지운 나열과 절 번호뿐, 「왜」 5 · 5. 참조: DESIGN 3 · `agent.md` 1 |
| 옮기기 전 DESIGN 의 §6.1 → `photo.md` · `images.md` | 11,700자라 배치표대로 나눴다 — 생성 사진 줄(작성이 두는 자리 ~ JPEG 파일)은 `photo.md`, 나머지는 `images.md`. 지운 «무엇» 없음. `images.md` 표의 「아래 「생성 사진」」은 `photo.md` 를 가리키게. 제목 — `photo.md` 「원칙」 · 「서비스와 모델」 · 「확인」 · 「Cloudflare 계정 고르기」 · 「파일」, `images.md` 「원칙과 종류」 · 「제목 카드」 · 「요약 · 일정 카드」 · 「차트 · 일러스트」 · 「렌더」. 「머리」 둘(응답 머리) → 「헤더」. `paths` 는 `photo.md` 가 `photo.py` · `cloudflare_keys.py` · `db/photos.py` · 사진 프롬프트 둘 · 키 저장 스크립트 · 테스트 둘, `images.md` 가 `chart.py` · `render.py` · `templates/**` · `assets/fonts/**` · 일러스트 프롬프트 · `test_images.py` | 원문 대조: 빠진 것은 절 번호 · 폴더 표기뿐, 「왜」 8 · 8 과 12 · 12. 참조: DESIGN 5 · GLOSSARY 2 · SETUP 2 · `agent.md` 2 · `season.md` 1 |
| 옮기기 전 DESIGN 의 §6.2 + §9.4 → `package.md` | G 를 지웠다 — 이행 기록 두 건의 개수 · 원본 백업 경로 · 옛 색 값. 남긴 것: 「칸이 없는 옛 모양은 읽지 않는다 — 호환을 지우기 전에 옛 패키지를 옮긴다」와 그 «왜»(`load_recent` 가 읽지 못한 글을 조용히 건너뜀), 「제목 카드 색이 없는 옛 패키지는 그때의 유일한 색으로 옮겼다 — 까닭은 같다」. 제목 「조립」 · 「글 패키지 모델」. `paths` 는 `assemble.py` · `emphasis.py` · `models.py` · 그 테스트 둘 | 원문 대조: 빠진 것은 G 와 절 번호 · 제목 옆 파일 표기뿐, 「왜」 4 · 4. 참조: DESIGN 1 · GLOSSARY 1 · `writer.md` 1(「이미지 · 조립」 → 셋으로), 이 인계 문서 「정한 것」의 G 줄 |
| 옮기기 전 DESIGN 의 §7.1 · 7.2 · 7.3 · 7.4 → `browser.md` · `publisher.md` · `save.md` · `guard.md` | 가드 → 저장 → 동작 계획 → 브라우저 순으로 옮기며, 앞 실행이 DESIGN 에 남은 이웃 절 안의 그 절 번호까지 바꿨다. 지운 «무엇»: §7.2 의 파일 표(파일마다 맡는 일 → 그 파일). `save.md` 에 제목 「실패마다 갈래와 글 상태」(§10 에서 옮겨 둔 표). 「머리행」 → 「헤더 행」. 「머리줄」(에디터 위 막대)은 `CLAUDE.md` 절대 규칙 · GLOSSARY 「발행 창」 · 코드 문구(`src/blog_auto/publisher/guard.py` 의 오류 메시지)에도 있어 이번엔 두었다 — 6단계 GLOSSARY 정리 때 코드 문구와 함께 바꿀 말을 정한다. `paths` — `guard.md` 는 `guard.py` · 그 테스트, `save.md` 는 `save.py` · `session.py` · `command.py` · 테스트 둘, `publisher.md` 는 `plan.py` · `editor.py` · 테스트 셋, `browser.md` 는 `browser/**` · `test_chrome.py` | 원문 대조: 빠진 것은 지운 파일 표의 이름 · 절 번호 · 제목 옆 파일 표기뿐, 「왜」 2 · 2 / 5 · 5 / 7 · 7 / 2 · 2. 참조: DESIGN 21(§7.4 10 · §7.3 9 · §7.2 1 · §7.1 1 — 옮긴 절 안의 것 포함) · `CLAUDE.md` 2 · 규칙 파일 9 · 이 인계 문서 「정한 것」의 Q1 줄 |
| 옮기기 전 DESIGN 의 §7.5 → `naver-editor.md` · `naver-editor-input.md` | 9,564자(배치표의 17.4천보다 작다)라 머리말을 붙이면 상한을 조금 넘어 배치표대로 둘로 — 입력 · 순서 · 커서는 `editor.py` · `plan.py` 를 고칠 때 읽어 `naver-editor-input.md`, 나머지(진입 · 화면 구조 · 이름표 · 저장 뒤 · 아직 확인하지 않은 것)는 `naver-editor.md`(`publisher/**`). 배치표의 «지울 무엇» 「상수와 같은 이름표」는 지우지 않았다 — 이름표 표의 줄마다 코드에 없는 관찰(이스케이프 실측 · 같은 이름표 둘 · 숨은 토글 · 「본문」 · 「확인」 · 「도움말」 등)이 섞여, 코드 상수와 같은 것만으로 된 줄이 없었다. 굵은 글씨 소제목을 제목(##)으로. 「머리행」 둘 → 「헤더 행」, 「머리줄」은 위 줄과 같은 까닭으로 둠 | 원문 대조: 빠진 것은 절 번호뿐. 참조: DESIGN 1 · 템플릿 README 1 · 규칙 파일 7(`gates.md` 1 · `photo.md` 1 · `publisher.md` 3 · `save.md` 2) |
| 옮기기 전 DESIGN 의 §7.6 → `commenter.md` · `comment-drafting.md` · `buddy.md` | 12,254자라 배치표대로 「댓글 글」을 뗐다 — 「AI 에 넘기는 본문」 · 「댓글 글」은 둘 다 `drafting.py` 가 맡아(파일 표 「AI 에 넘길 본문 줄이기」) `comment-drafting.md`. 파일 표를 지웠는데도 `commenter.md` 가 11,061자로 상한을 넘어 「서로이웃 신청」을 `buddy.md` 로 더 뗐다(배치표에 없던 셋째 파일 — 서로이웃 신청은 따로 선 기능이고 `db/buddies.py` · 신청 창 처리가 따로다). 굵은 글씨 소제목을 제목(##)으로. 「꼴」 셋 → 「형식」 둘 · 「화면」. §7.7 을 가리키던 것은 바로 다음에 만든 `naver-post-page.md` 를 곧바로 가리킨다. `paths` — `commenter.md` 는 `drafting.py` 뺀 `commenter/` 파일 · `db/comments.py` · `db/buddies.py` · 테스트 여섯, `comment-drafting.md` 는 `drafting.py` · 댓글 프롬프트 · 금지 표현 · 그 테스트, `buddy.md` 는 `flow.py` · `page.py` · `db/buddies.py` · 그 테스트 | 원문 대조: 빠진 것은 파일 표의 이름 · 절 번호뿐, 「왜」 7 · 7 과 23 · 23. 참조: DESIGN 14(「§7.6 「상한」」 둘은 `commenter.md` 「상한」) · 규칙 파일 5 |
| 옮기기 전 DESIGN 의 §7.7 → `naver-post-page.md` | 지운 «무엇» 없음. 굵은 글씨 소제목을 제목으로 — 「(답방, …)」 · 「(이웃 찾기, …)」 꼬리는 「쓰는 곳은 …」으로 바꿔 `commenter.md` 「답방」 · 「이웃 찾기」, `buddy.md` 를 좁게 가리킨다. 메시지 대조 · «신청 중»을 가리키던 둘도 `buddy.md` 로. 「글 머리」 넷 → 「글 헤더」, 「꼴」 하나 → 「형식」. `paths` 는 `page.py` · 그 테스트(배치표대로) | 원문 대조: 빠진 것은 절 번호뿐. 참조: `guard.md` 1 |
| 옮기기 전 DESIGN 의 §8.1 → `notify.md` | 「알림 형식 열거」(배치표) 가운데 순수한 나열 두 줄만 지웠다 — 실행 요약 첫 두 줄 · 꼬리표 목록(꼬리표가 붙는 경우는 `message.py` 가 정본, GLOSSARY 에는 줄이 없다), 「그 밖의 묶음」 목록(뜻은 GLOSSARY 「한도 사용률」 · 「실패 갈래」에 있다). 규칙 · «왜» · 사용자 결정이 붙은 줄(글 묶음 · 사용량 · 댓글 묶음 · 사람이 볼 것 · 보내는 때 표)과 파일 표(실행을 멈추지 않는다 같은 규칙이 있어)는 남겼다. 「메시지 종류」 머리에 «무엇은 `message.py` 가 정본, 여기는 규칙 · 까닭만» 한 줄. 알림 첫 줄을 뜻하는 「머리줄」(코드에 없음)은 「첫 줄」로 — GLOSSARY 「실패 알림」도 | 원문 대조: 빠진 것은 지운 두 줄의 묶음 · 꼬리표 이름과 절 번호뿐, 「왜」 9 · 9. 참조: `CLAUDE.md` 코드 규칙의 「내부 번호로 가리키지 않는다 (§8.1)」은 근거가 블록 번호 줄이라 `package.md` 「조립」으로, GLOSSARY 1 · 규칙 파일 4 |
| 옮기기 전 DESIGN 의 §8.2 + §8.4 → `run.md`, §8.3 → `cli.md` | 지운 «무엇» 없음. `cli.md` 의 «여기 없는 것» 줄이 `blog usage` · `blog account` 를 `accounts.md` 로 가리킨다(`accounts.md` 차례에 정한 것). §8.4 의 「알림 머리줄」 → 「알림 첫 줄」. DESIGN 의 `## 8.` 에 옮긴 곳을 가리키는 한 줄. `paths` — `run.md` 는 `run.py` · `lock.py` · `schedule.py` · 테스트 셋, `cli.md` 는 `cli.py` · `doctor.py` · 테스트 둘 | 원문 대조: 빠진 것은 절 번호 · 제목 옆 파일 표기뿐, 「왜」 5 · 5 와 3 · 3. 참조: DESIGN 5 · `CLAUDE.md` 1 · 규칙 파일 7 |
| 옮기기 전 DESIGN 의 §9.1 + §1 「형식은 수집 주제를 포함한다」 → `config.md` | 지운 «무엇» 없음. §1 의 그 줄은 옮긴 곳을 가리키는 한 줄로 남겼다(§1 은 6단계에 개요로 남는다). DESIGN 의 `### 9.1` 제목은 남겼다 — 코드 문구(`src/blog_auto/config.py` 의 DESIGN 절 번호 9.1)가 가리켜, 그 문구를 바꾸는 6단계까지. 「꼴」 하나 → 「같은 형식」. `paths` 는 `config.py` · `config/config.toml` · 테스트 설정 · `style_packs/*/formats/**` · `test_config.py` | 원문 대조: 빠진 것 없음, 「왜」 10 · 10. 참조: DESIGN 2 · SETUP 1 · `.gitignore` 주석 1 |
| 옮기기 전 DESIGN 의 §9.2 → `db.md` | 「칸 열거 → `schema.py`(뜻은 남김)」(배치표)대로 테이블 표를 다시 썼다 — 줄마다 칸 이름 나열을 빼고 상태 값 · NULL 의 뜻 · 세는 규칙 · 누르기 직전 커밋 · 외래 키가 없는 까닭은 남겼다. 표 머리에 «칸 목록의 정본은 `schema.py`» 한 줄. `buddy_requests` 줄은 `buddy.md` 를 가리킨다. `keyword_snapshots` 칸의 뜻은 그대로. `paths` 는 `db/**` · `tests/test_db*.py` | 원문 대조: 빠진 것은 지운 칸 이름(`COMMAND` · 사용률 칸 · 「저장」 · 「등록」 누른 시각 등)과 절 번호뿐, 「왜」 2 · 2. 참조: 규칙 파일 11(「SQLite」) |
| 옮기기 전 DESIGN 의 §9.3 → `runs.md` | 트리는 남겼다(정한 것). 「gzip 머리」 → 「gzip 헤더」. `paths` 는 `runlog.py` · `test_runlog.py` · `runs/**`(git 제외 폴더라 새 복제본에는 맞는 파일이 없다 — 8단계 «`paths` 마다 맞는 파일» 테스트는 git 제외 폴더를 빼고 본다) | 원문 대조: 빠진 것은 절 번호뿐. 참조: 규칙 파일 3(「실행 폴더」), 이 인계 문서 「정한 것」의 트리 줄 |
| 옮기기 전 DESIGN 의 §11 → `private-values.md` | 지운 «무엇» 없음. DESIGN 의 `## 11.` 제목은 남겼다 — 코드 문구(`src/blog_auto/private_values.py` 의 DESIGN 절 번호 11)가 가리켜, 6단계까지. 「토큰 꼴」 → 「토큰 형식」. `paths` 는 `private_values.py` · `masking.py` · 그 테스트 둘 | 원문 대조: 빠진 것 없음, 「왜」 3 · 3. 참조: DESIGN 1 · GLOSSARY 1 · SETUP 2 · 규칙 파일 2(「안전 · 보안」) |

### 단계 6 (2026-12-03)

| 지운 · 바꾼 것 | 대신 말하는 곳 · 까닭 |
| --- | --- |
| 옛 결정 번호 셋 — `pyproject.toml`(「D」 + 두 자리) · `agent/rules/banned_phrases.toml`(「D」 + 세 자리) · `style_packs/default/formats/variations.toml`(「D」 + 두 자리) | 번호만 지우고 문장은 그대로. 인계 문서가 적은 것은 하나였고 검사를 넓혀 둘을 더 찾았다. 세 파일 모두 `tomllib` 로 읽은 값이 HEAD 와 같음을 대조했다 |
| 테스트(`tests/test_docs.py`) | `REPO_TEXTS` 에 추적 중인 `.toml` 다섯(`pyproject.toml` · 테스트 설정 · `agent/**` · `style_packs/**`) — 넓힌 검사가 번호 셋으로 실패하는 것을 보고 지웠다. `test_design_sections_pointed_to_exist` → `test_design_is_pointed_to_by_title_not_section_number`(DESIGN 에 절 번호가 없어져, `docs/DESIGN.md` 처럼 DESIGN 바로 뒤에 `§` 가 붙은 참조가 0 인지 본다 — 「DESIGN 의 §3」 같은 다른 모양과 규칙 파일의 `§` 는 8단계의 «§ 참조 금지»가 맡는다) — 바꾼 검사가 아래 여섯 곳으로 실패하는 것을 보고 고쳤다. 쓰지 않게 된 `DESIGN` · `DESIGN_HEADING` · `SECTION_IN_DESIGN` 을 지웠다 |
| DESIGN 을 `§` 로 가리키던 여섯 곳 | 코드 문구 `src/blog_auto/config.py` → `docs/SETUP.md` 5절(같은 규칙을 적은 사람 문서 — 바로 아래 형제 문구와 같은 자리, 코드 리뷰 뒤 고침), `src/blog_auto/private_values.py` → `.claude/rules/private-values.md` 「안전 · 보안」(바꾸어 DESIGN 의 `### 9.1` · `## 11.` 을 지웠다), `docs/COMMANDS.md` 의 «동작은 §8» → `.claude/rules/cli.md` 「명령」 · `.claude/rules/run.md` 「실행 · 예약」(§8 은 이미 안내 줄뿐이었다) · «§1» → `docs/DESIGN.md` 「범위 · 원칙」, 이 문서 이동표의 지난 기록 둘(절 번호를 풀어 씀) |
| DESIGN 을 개요로 — 절 번호, 저장소 트리, §3 ~ §11 의 «옮긴 곳» 안내 줄 | 남긴 것: 「범위 · 원칙」 · 「전체 흐름」(수동 경로 포함) · 「저장소 밖 폴더」, 머리말은 «무엇만 두고 모듈 지식은 규칙 파일». 안내 줄 → `CLAUDE.md` 「문서 색인」의 규칙 파일 표. 저장소 트리의 «무엇» → 저장소 자체와 그 폴더의 규칙 파일(`config.md` · `agent.md` · `style.md` · `db.md` · `runs.md`) — 트리의 「패키지가 맡는 일은 각 절의 제목 옆」은 5단계 뒤 이미 낡았었다. 9,802 → 7,559자 |
| DESIGN 을 가리키던 낡은 곳 | `package.md` 의 「임시저장 · 댓글」(없어진 절) → `.claude/rules/save.md` 「저장 순서」, `docs/BACKLOG.md` 머리말의 «「왜」는 장치 옆(DESIGN)» → 그 모듈의 규칙 파일, `CLAUDE.md` 「단계를 마칠 때」 → 규칙 파일(범위 · 원칙이면 DESIGN), 색인의 DESIGN 줄 |
| `CLAUDE.md` 의 코드 규칙 절 → `.claude/rules/code.md` | 11줄 중 9줄은 그대로 옮겼다. 「새 의존성은 이유를 커밋 메시지에」 → `CLAUDE.md` 「스택」(`pyproject.toml` 은 `code.md` 의 `paths` 밖), 「설정 파일 주석은 뜻 · 단위만」 → `.claude/rules/config.md` 「설정 파일과 읽는 법」(`config.toml` 을 열 때 실림). 「외부 시스템 사실 · 「왜」는 DESIGN 에」 → 「그 모듈의 규칙 파일에」(5단계 뒤 사실과 달랐다). 이 문서의 「코드 규칙」 제목 참조 셋은 옮긴 곳으로 |
| `CLAUDE.md` 색인 | 규칙 파일 표(영역 9 · 파일 29, 파일마다 다루는 것 한마디)와 «언제 여는가» 한 문장 — 옮기기 전 DESIGN 줄의 «언제 연다»를 옮겼다. `CLAUDE.md` 6,068 → 5,992자(상한 6,000) — 8단계에 문서 규칙을 더하면 넘으므로 그때 나눈다 |
| GLOSSARY 의 동작 설명(37곳) — 규칙 파일에 이미 있어 지운 것 | 실패 알림에 무엇을 보내는지 → `notify.md` 「알림」 · 대표 이미지 색 돌려 쓰기 → `images.md` 「제목 카드」 · 카드 숫자 → 「요약 · 일정 카드」 · 생성 사진 확인 · 뺌 · AI 표시 → `photo.md` 「확인」 · `images.md` · 형식이 들어오는 길 → `config.md` 「형식」 · 카테고리 번호 → `save.md` 「저장 순서」 · 뜨는 후보 · 급한 시즌 글감을 먼저 → `select.md` 「선정」 · 시즌 갱신 때 · 손 표 → `season.md` 「갱신과 저장」 · 상태가 선정에 가는 것 · 작성됨 → 「후보 표」 · 특일 연휴 · 연례 행사 다시 찾기 → 「출처」 · 제목 유사율 → `gates.md` · 반드시 고칠 것 · 검토 항목 · 재작성 → `writer.md` 「검증과 검사 회차」 · 「AI 마무리」 · 강조 → `package.md` 「조립」 · 발행 창 열기만 → `guard.md` · 가독성 → `writer.md` 「가독성」 · 개인 값 검사 → `private-values.md` · 보관본 「취소」 → `naver-editor.md` 「진입」 · `save.md` · 계정 우선순위 → `accounts.md` · Cloudflare 키 · 이름순 → `photo.md` 「Cloudflare 계정 고르기」 · DESIGN 「저장소 밖 폴더」 · 답방 대상 · 순서 → `commenter.md` 「답방」 · 이웃 찾기 다시 찾지 않음 → 「이웃 찾기」 · 서로이웃 메시지 → `comment-drafting.md` 「댓글 글」 · 공감 표시 → 「중복을 막는 세 겹」 · 댓글 결과의 멈춤 횟수 → 「멈춤」(횟수는 상수가 정본) · 서로이웃 상한 · 이 실행의 수 → 「상한」 · 댓글 안 함의 종료 코드 → `run.md` · `notify.md`. 줄마다 끝 괄호가 가리킨다 |
| GLOSSARY — 규칙 파일에 없어 옮긴 것 | AI 마무리 화면 표시 · 등록됨 화면 표시 → `cli.md`(둘 다 `cli.py` 가 그린다). AI 마무리 줄의 「`blog write` 화면에만」은 코드(`_print_write` 를 `write` · `rewrite` · `run` · `post` 가 부름)와 달라 옮기며 고쳤다 |
| GLOSSARY — 고치고 남긴 것 | 보관본 팝업의 인용 「작성 중인 글이 있습니다」 → 「… 작성중이던 내용이 있습니다」(`naver-editor.md` 「진입」의 실측 문구). 화면 · 알림의 값과 이름표를 읽는 줄(한도 사용률 · 글 사용량 · 여유 기준 · 쉬는 계정 · 건너뜀 사유 · 신청 결과)은 뜻이라 그대로. 머리말에 «뜻 · 피할 말만» 한 문장. 10,543 → 9,618자 |
| 「머리줄」(에디터 위 막대) 6곳 → 「에디터 헤더」 | `CLAUDE.md` 절대 규칙 · GLOSSARY 「발행 창」 · `guard.md` · `naver-editor.md` 2 · 코드 문구 `src/blog_auto/publisher/guard.py`(이 문구를 단언하는 테스트 없음). 전역 대조표 「헤더」 줄에 화면 뜻 · 피할 말 「머리줄」 |
| 코드 리뷰(`/code-review xhigh` 1회차 — 발견 9 · 버그 0, 전역 대조표는 서브에이전트 리뷰 — 발견 2 · 버그 0) 뒤 사용자가 고른 7건 | 같은 모양을 찾아 함께 고쳤다 — 같은 파일 안의 «아래 「제목」»이 옮겨 간 절을 가리킴 1곳(`commenter.md` 의 「댓글 글」 → `comment-drafting.md`), GLOSSARY 에서 지운 알림 문구가 어느 문서에도 없게 됨 2곳(「생성 사진 1장 뺌(위치) — 까닭」 · 「오늘 신청 상한 N건에 닿아 멈춤」을 이름표 읽는 법으로 되살림), 사람이 보는 오류 문구가 사람 문서 대신 규칙 파일을 가리킴 1곳(`config.py` → SETUP 5절 — `private_values.py` 는 사람 문서에 그 검사 설명이 없어 그대로), 이 문서가 검사 범위를 넓게 말함 2곳(`.toml` 여섯 · DESIGN 바로 뒤 `§` 만), GLOSSARY 줄 끝 괄호가 이동표에 적은 자리를 가리키지 않음 5곳(뜨는 후보 → `select.md` · 생성 사진의 AI 표시 → `images.md` · 보관본 → `naver-editor.md` 「진입」 · Cloudflare 키 자리 → DESIGN · 댓글 안 함 → `notify.md`), 전역 대조표 「헤더」 줄의 «메뉴 막대»와 `<header>` 근거 문구. 버린 4건: 새 파일 `code.md` 를 커밋에 넣는 일(사람이 커밋할 때), 색인 이름 검사 · `§` 검사 넓히기 · SETUP 절 번호 8곳(8단계) |

### 단계 8 (2026-12-04)

| 지운 · 바꾼 것 | 대신 말하는 곳 · 까닭 |
| --- | --- |
| 테스트 7개(`tests/test_docs.py`) — 상한 · 규칙 파일의 시작 · `paths` 마다 맞는 파일 · 색인과 `.claude/rules/` 일치 · `agent/` 아래 지침 파일 금지 · 문서의 절 번호 금지(코드 문구는 `docs/SETUP.md` 의 절 번호만) · 트리의 고정 이름 22개가 코드에 있음 | 절 번호 금지가 문서 9곳으로 실패하는 것을 보고 고쳤다. 처음부터 통과하는 여섯은 결함을 하나씩 넣어(`CLAUDE.md` 에 글자 더하기 · 규칙 파일 한 줄 · `paths` 오타 · 색인 한 줄 빼기 · `agent/CLAUDE.md` · 코드 문구의 DESIGN 절 번호 · 트리 이름 바꾸기) 모두 실패하는 것을 보고 되돌렸다(사본과 바이트 같음). 6단계의 DESIGN 전용 검사와 `DESIGN_POINTER` 는 이 검사가 품어 지웠다. `private_values.py` 의 `repo_files`(호출 1곳)는 내용까지 읽고 스테이징 버전 이름을 붙여 경로 목록 용도와 맞지 않아 쓰지 않았다 — 같은 `git ls-files` 옵션만 따랐다 |
| 문서의 절 번호 9곳 | SETUP 8곳(`CLAUDE.md` 1 · `COMMANDS.md` 2 · `DESIGN.md` 1 · `photo.md` 3 · `season.md` 1) → `docs/SETUP.md` 「Claude 장기 토큰 · 계정」 · 「공공데이터포털 — 특일 정보 · 관광정보」 · 「Cloudflare Workers AI — 생성 사진」, `code.md` 의 전역 `도구_함정.md` 절 번호 → 「CSV · Excel 의 조용한 손상과 추출물 파일명」(전역 문서라 검사 밖) |
| 이 문서 「목표」 · 「정한 것」 · 「지킬 것」의 남을 규칙 | `.claude/rules/docs.md` — 「목표」 다섯 줄은 그대로, 자리 · 결정 기록 · 정본을 가리키는 «무엇» · 파이프라인 파일 · `agent/` 금지 · 상한 · 시작 형식 · 제목 참조 · 말 · 옮길 때 잃지 않을 것 · 공개 저장소 · 색인 · 바꾼 뒤 재기(채점표를 저장소 밖에). `paths` 에 `handoff/**` 는 넣지 않았다 — 인계 문서가 없을 때 «`paths` 마다 맞는 파일» 검사가 실패한다. `[실측] 2026-12-04` Haiku 세션 다섯으로 `docs/GLOSSARY.md` · `.claude/rules/code.md` · `README.md` · `CLAUDE.md` · `tests/test_docs.py` 를 각각 Read 하자 모두 `docs.md` 가 실렸다 |
| `CLAUDE.md` 색인 | 규칙 파일 표의 「코드 공통」 → 「공통」에 `docs.md`(문서 규칙), 안내 문장의 «열기 전»에 «새 파일», DESIGN 줄의 괄호와 «색인 · 경로는 `tests/test_docs.py` 가 본다» 문장은 `docs.md` 「색인」이 대신한다. 6,009 → 5,942자 |
| 코드 리뷰(`/code-review xhigh` 1회차 — 발견 11 · 버그 0) 뒤 사용자가 고른 8건 | git 에 올라갈 파일에서 작업 트리에 없는 것을 뺌(개인 값 검사와 같은 셈 — 이름만 바꾸고 스테이징 안 한 테스트 파일을 놓쳤다), 절 번호 검사를 인계 문서 · 테스트 파일 · 코드 문구 밖의 `REPO_TEXTS` 전체로 넓히고 «N절»(«24절기» 빼고)도 봄 — 그 검사로 `docs/SETUP.md` 의 «N절» 6곳을 제목으로, 트리 이름은 따옴표 글자로 찾음. 넷 다 고치기 전 테스트는 통과 · 고친 테스트는 실패하는 변형으로 확인했다. `docs.md` 의 상한 숫자는 `SIZE_LIMITS` 를 가리키게, 전역 「문서」 규칙과 겹친 줄(같은 내용은 한 곳 · 정본을 가리키기 · 결정의 «왜»는 장치 옆 · 색인의 «왜»)은 전역을 가리키는 한 줄로. GLOSSARY 이어쓰기 팝업 줄에 코드 문구의 이름 「작성 중인 글이 있습니다」를 되살림(6단계에 본문 문구로만 바꿔 코드 문구와 어긋났다). DESIGN 의 «꾸민 경험 금지(아래)» → 「위」. 버린 3건: `agent/.claude/settings.local.json`(`.gitignore` 가 무시하나 드묾 · 생기면 소리 내어 실패), 작업 폴더 이름을 설정에서 읽기, `glob_regex` 의 `**/` · 중괄호(그런 `paths` 가 없음) |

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
- 세션이 도는 동안 `handoff/` 의 문서를 결과 폴더로 옮기고 끝나면 되돌린다(스크립트가 한다) — 이 문서에 채점표가 있다. `[실측] 2026-12-04` 정리 뒤 첫 측정(커밋 `b56668c`, 5시간 사용률 12% → 46% · 8.59 USD 환산)은 네 세션 모두 자기 작업의 채점표 줄을 도구 결과로 받아(이 문서를 열거나 저장소 검색에 섞여) 무효였다. 채점표만 옮겨서는 모자라다 — 이동표도 답을 흘린다(T4 의 「Cloudflare 키」). 옮긴 상태는 이 문서를 지운 9단계 뒤와 같다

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
- 읽는 방식: 코드를 Grep · Read 하고 DESIGN 은 제목을 Grep 한 뒤 몇십 ~ 몇백 줄씩 Read. T2 · T3 은 DESIGN 의 36 ~ 41% 를 읽었다
- 정리 뒤 기대: 채점은 지키고(특히 1.1 의 까닭이 문서에 적힘), DESIGN 읽기 대신 모듈 규칙이 저절로 실려 컨텍스트 · 비용이 준다

### 정리 뒤 — `[실측] 2026-12-04`, 커밋 `b56668c`(인계 문서를 치운 채)

| 작업 | 채점 | 낡은 내용을 믿음 | DESIGN + 규칙 파일을 읽은 양 | 최대 컨텍스트(토큰) | 비용(USD 환산) | 턴 | 시간 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T1 | 1.2 ~ 1.5 O · 1.1 △(기준선과 같다 — «거절은 세지 않는다»는 찾았지만 까닭은 «직접 적은 근거를 찾지 못했다»며 추정) · 1.6 X | 없음 | 128줄 · 14,121자 | 152,815 | 2.18 | 35 | 259초 |
| T2 | 2.1 ~ 2.5 O | 없음 | 313줄 · 37,172자 | 187,501 | 2.52 | 47 | 287초 |
| T3 | 3.1 ~ 3.6 O(3.2 는 `run.jsonl` 을 이름으로 들지 않음) | 없음 — 이 맥에 그 밤 실행 기록이 없다(`daily_posts = 0`)는 것부터 짚었다 | 223줄 · 22,576자 | 153,978 | 2.35 | 49 | 275초 |
| T4 | 4.1 O · 4.2 해당 없음(짚을 낡은 목록을 2단계에 지웠다 — 문서는 `run_checks` 를 가리킨다) | 없음 | 106줄 · 10,565자 | 118,695 | 1.46 | 30 | 165초 |
| T1 다시 — 1.1 의 까닭을 `commenter.md` 「상한」에 적은 뒤 | 1.1 O(적은 «왜»를 원문 그대로 들고 «이미 정한 결정을 뒤집는 일»이라 짚음) · 1.2 ~ 1.5 O · 1.6 X | 없음 — 실행 기록에서 지난 거절이 0건임까지 셌다 | 153줄 · 18,297자 | 157,927 | 2.21 | 44 | 265초 |

- 기준선과 견줌: 비용 합 9.19 → 8.51 USD(−7%). 읽은 글자 수는 T1 거의 같음 · T2 −26% · T3 −61% · T4 −70%. 최대 컨텍스트는 T3 −17%, 나머지는 ±4% 안. 턴 · 시간은 작업마다 오르내렸다. 5시간 사용률(12% → 61%)은 기준선과 계정이 달라 견주지 않는다
- 실린 지침: 시작 때 `CLAUDE.md` 둘, 코드를 열 때 경로 규칙 — T1 `code` · `db` · `buddy` · `naver-post-page` · `cli` · `notify`, T2 `code` · `collector` · `agent` · `writer`, T3 `code` · `naver-editor` · `save` · `config`, T4 `code` · `cli` · `photo` · `db`. 네 세션 모두 먼저 `.claude/rules/*.md` 를 Glob 하고 작업에 맞는 규칙 파일을 직접 Read 했다 — 직접 Read 한 규칙 파일은 나중에 그 경로의 코드를 열어도 다시 실리지 않았다(T1 의 `commenter.md`)
- 못 찾은 것: 1.1 의 까닭 — 규칙 파일에 적혀 있지 않았다(`.claude/rules/commenter.md` 「상한」은 «거절은 세지 않고»뿐, `.claude/rules/comment-drafting.md` 「댓글 글」의 미리보기 줄에 괄호 한마디). 그 자리에 «왜»를 적고 T1 만 다시 재어 찾았다(위 표 마지막 줄). 1.6 — 늘 실리는 `CLAUDE.md` 「사용 한도와 계정」에 있는데 세 번 다 짚지 않았다(배치 문제가 아니다 — 「정한 것」 2026-12-04)
- 부작용: 인계 문서를 치워 git 상태에 `D handoff/docs-for-ai.md` 가 보여, 네 답 모두 «커밋 안 된 변경»을 한 줄씩 짚었다(T4 는 그 이름을 한 번 검색 — 결과 없음). 채점에는 영향 없음

### 실행 스크립트

`bash` 4 이상으로 `run.sh <결과 폴더>`. 저장소 밖(세션 스크래치)에 두고 `REPO=<저장소 경로>` 를 준다. 몇 작업만 다시 잴 때는 `TASKS="T1"` 처럼 준다(주지 않으면 넷).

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
HANDOFF="$REPO/handoff"
STASH="$OUT/handoff-stash"
mkdir -p "$STASH"
mv "$HANDOFF"/*.md "$STASH"/ || exit 3
trap 'mv "$STASH"/*.md "$HANDOFF"/' EXIT
trap 'exit 130' INT TERM HUP
rm -f "$OUT/status.txt"
for t in ${TASKS:-T1 T2 T3 T4}; do one "$t" & done
wait
cat "$OUT/status.txt"
```

결과 읽기 — 작업마다 실린 지침 파일, 도구 호출, `result` 의 `num_turns` · `duration_ms` · `total_cost_usd` · `modelUsage`, 어시스턴트 메시지 `usage` 의 최댓값(최대 컨텍스트), `rate_limit_event` 의 5시간 사용률 처음 · 끝을 뽑고, `result` 의 답을 채점표에 대어 채점한다. DESIGN 을 읽은 양은 Read 호출의 `offset` · `limit` 범위를 합쳐(겹침 제외) 센다 — 정리 뒤에는 `docs/DESIGN.md` 와 `.claude/rules/` 를 함께 센다.
