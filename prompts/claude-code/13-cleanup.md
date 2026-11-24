# 13 — 정리: 버그 · 데드코드 · 구조 · 주석 · 문서 경량화 (여러 세션)

이 파일 경로만 받아도 이어서 할 수 있게 쓴 인계 문서다. 모든 묶음이 끝나면 이 파일을 지운다(「마무리」).

## 이어 받는 법

1. 읽는다 — `CLAUDE.md`, 이 파일 전체, 고를 묶음이 가리키는 문서 절
2. `git status` · `git log --oneline -8` — 앞 세션의 변경이 커밋됐는지 본다. 커밋 안 된 변경이 있으면 무엇인지 사용자에게 먼저 묻는다(커밋은 사람이 한다)
3. 아래 「진행」 표에서 첫 ⬜ · 🟨 묶음을 고른다 — 한 세션에 한 묶음. 넘치면 묶음 안에서 끊고 「진행」 메모에 멈춘 자리를 적는다
4. 그 묶음의 계획을 대화로 내 승인받는다(CLAUDE.md 「계획 → 승인 → 구현 → 테스트 → 문서 갱신」) → 구현 → `scripts/check.sh` → 이 파일의 체크 · 「진행」 표를 고친다 → 커밋 메시지 후보를 낸다
5. 13-4 이후 항목의 셈 · 기준선은 13-3 을 마친 작업 트리(2026-11-24) 기준이다 — 「도구」로 다시 잰다. src 에는 주석이 없다(13-3 · 「주석 방침」), tests 는 13-3b 에서 걷어 낸다 — 고친 코드 · 새 테스트에도 달지 않는다

## 지킬 것

- **예약 실행이 매일 00:30 작업 트리의 코드로 돈다** (launchd 가 저장소의 `.venv/bin/blog` 를 부른다). 세션을 끝낼 때는 언제나 전체 검사가 통과한 상태로 둔다 — 반쯤 고친 채 두지 않는다
- 13-2 ~ 13-6 은 **동작을 바꾸지 않는 정리**다. 동작이 바뀌는 것은 13-1 의 항목뿐이다
- **데이터 변경은 실행 직전에 사용자 승인** — 스키마 v7(DB 칸 삭제), `runs/` 의 옛 모양 JSON 이관. 둘 다 백업을 먼저 뜬다. 스키마는 `connect()` 가 열 때 올리므로 예약 실행도 올린다 — 백업 → 승인 → 그 세션 안에서 검증까지
- 측정 원문(`poc/out/` · `runs/` · DB)은 건드리지 않는다. 문서에서 옮기는 수치는 옮겨 적기만 하고 고치지 않는다
- 테스트를 새로 쓸 때 — 주석 · docstring 없이 이름이 확인하는 계약을 말한다(「주석 방침」). 전역 `~/.claude/rules/python-tests.md` 의 Given-When-Then docstring 은 이 저장소에서 따르지 않는다(CLAUDE.md 「전역 규칙과 다르게 하는 것」)
- 전역 `~/.claude` 는 고치지 않는다(이 저장소 절대 규칙) — 전역 규칙은 「마무리」에서 사용자와 진행한다
- 범위 밖: 새 기능, BACKLOG 「남은 일」의 항목(유사도 · 개념 설명 · 검증 흔들림 · 때가 되면 알린다)

## 정한 것 (2026-11-24, 사용자)

1. 순서는 13-1 → 13-6 → 마무리(13-3 뒤에 13-3b). 묶음마다 계획 승인
2. 옛 글 패키지 호환 코드 — `runs/` 의 옛 모양 JSON 을 한 번 옮기고 `models.py` 의 호환 validator 3개를 지운다
3. 한도로 멈춘 글 — 키워드는 NEW 그대로(D88). 알림에 `→ blog rewrite --post-dir …` 줄을 더한다
4. 「저장」 뒤 글 수 +1 인데 목록 항목을 못 찾음 — 알림의 `→ blog save` 줄을 빼고 「저장됐을 수 있음 — 임시저장 목록 확인」으로
5. **문서는 운영 · 개선 단계에 맞춘다** — 구현 단계의 기록 문서는 지우고, 코드가 말하지 못하면서 잘 바뀌지 않는 것(외부 시스템 사실 · 안전 장치 · 그렇게 한 이유)만 남긴다. 이력은 git 에 둔다
   - **`docs/DECISIONS.md` 를 `docs/DESIGN.md` 에 합친다** — 「왜」는 그 장치 옆에 한 줄(「되돌리면 무엇이 깨지나」가 보이게), 결정의 출처는 D번호 대신 「(YYYY-MM-DD 확정)」. 어느 장치에도 붙지 않는 결정(주제 · 범위 · 수익 · 1인칭 경험 금지 · 블로그 개편 등)은 맨 앞 「범위 · 원칙」 절. 지금 유효한 결정만 옮긴다 — 폐기된 결정은 버리고, 기각한 까닭이 지금 결정을 지키는 데 필요하면 그 「왜」에 한 줄로. D번호는 저장소에서 없앤다. 2026-11-17 의 「폐기 줄을 지우지 않는다」(CLAUDE.md 「전역 규칙과 다르게 하는 것」의 DECISIONS 행)를 대신한다
   - `docs/POC.md` 지움 — 지금 설계를 지키는 데 필요한 수치만 그 장치의 「왜」에 짧게(`[실측]` 날짜와)
   - `docs/EDITOR_NOTES.md` — DESIGN 임시저장 절의 「네이버 에디터 사실」로 합치고 지움
   - `docs/ROADMAP.md` 지움 — 남은 일 · 때가 되면 알릴 것은 새 `docs/BACKLOG.md` 로. **BACKLOG 는 해결되면 지운다** — 해결한 항목, 알리고 처리가 끝난 「때가 되면 알릴 것」, 끝난 「지금 하는 일」 줄을 지운다. 쌓지 않는다(무엇을 했는지는 git). 여러 세션 작업은 지금처럼 `prompts/claude-code/NN-*.md` 이고 BACKLOG 「지금 하는 일」이 가리킨다. CLAUDE.md 의 D91 행(ROADMAP 상태 칸)을 대신한다
   - `docs/GLOBAL_INVENTORY.md` 지움
   - `docs/SETUP.md` 는 둔다(추천 — 프로그램 오류 문구 16곳이 고치는 법으로 이 문서를 가리키고, 계정 추가 · 토큰 만료(1년) · ECOS 키 만료(2년) · 새 PC 에 다시 쓴다). 구현 단계 흔적만 걷어 낸다. 사용자가 지우기로 바꾸면 오류 문구 16곳의 안내를 함께 고친다
6. **문서 색인은 CLAUDE.md 에 둔다** — 세션에 자동으로 실리는 문서는 CLAUDE.md 뿐이다. 「문서 · 담는 것 · 언제 연다」 표로 두고, 테스트(`tests/test_docs.py`)가 색인과 `docs/*.md` 가 서로 빠짐없이 맞는지 · 문서 안 참조가 살아 있는지 고정한다. README 는 소개만 두고 색인은 CLAUDE.md 를 가리킨다
7. 전역 규칙 — 「마무리」에서 진행한다. 주석은 전역 기본도 0 으로 하고 주석을 쓰는 저장소(팀 저장소 `ghg-apps` · `ghg-bats`)는 저장소 쪽에 규칙을 둔다 — 그 저장소 규칙을 «먼저» 만들고 전역을 바꾼다. 문안 · 순서는 이 파일 끝
8. 주석 — `src/` · `tests/` · `scripts/` 는 0 (2026-11-24, D146 — 테스트도 같이). 아래 「주석 방침」, CLAUDE.md 「전역 규칙과 다르게 하는 것」에 행으로 있다

## 문서 색인 — 13-4 에서 CLAUDE.md 머리말로 옮긴다 (13-6 까지는 DECISIONS · EDITOR_NOTES 가 남아 있다)

| 문서 | 담는 것 | 언제 연다 |
| --- | --- | --- |
| `docs/BACKLOG.md` | 지금 하는 일(진행 중인 단계 프롬프트) · 남은 일 · 때가 되면 사람에게 알릴 것 — 해결되면 지운다 | 세션을 시작할 때 |
| `prompts/claude-code/NN-*.md` | 여러 세션에 걸친 작업의 인계 — 끝나면 지운다 | BACKLOG 「지금 하는 일」이 가리킬 때 |
| `docs/DESIGN.md` | 범위 · 원칙, 모듈 사이 흐름, 외부 시스템 사실(네이버 에디터 · 크롬 · claude CLI · 외부 API), 안전 장치, 데이터 칸의 뜻 — 장치마다 「왜」 한 줄 | 그 모듈을 고치기 전, 동작 · 정책 · 기준값을 바꾸자고 할 때(같은 논의를 했는지), 외부 동작이 기대와 다를 때 |
| `docs/GLOSSARY.md` | 사람에게 보이는 말의 뜻 | 알림 · CLI 문구를 쓰거나 바꿀 때 |
| `docs/COMMANDS.md` | 반복 실행 명령 | 명령을 돌리거나 옵션을 바꿀 때 |
| `docs/SETUP.md` | 처음 한 번 준비 · 계정 추가 · 키 발급 | 새 PC · 새 계정 · 키가 만료됐을 때, 오류 문구가 가리킬 때 |

문서 밖의 주인: 설정 값 → `config/config.toml`(문서에는 키 이름만), 동작 → 코드 · 테스트, 이력 → git, 측정 원문 → `poc/out/` · `runs/` · DB(로컬).

## 주석 방침 (13-3 에서 확정 — D146)

- **src · tests · scripts 는 주석 · docstring 0** — 남기는 것은 도구 지시(`# pyright:` 등)와 프로그램이 읽는 docstring 뿐: typer 명령(`--help` 문구), pydantic 모델 중 `--json-schema` 의 `description` 이 되는 것(`models.py` 의 `PostDraft` · `NumberReview` · `Decision` · `FinalDraft` — 글자를 바꾸면 AI 입력이 바뀐다)
- 가드 → 지우면 실패하는 테스트, 계약 → 이름 · 타입 · 테스트, 외부 시스템 사실 · 「왜」 → `docs/DESIGN.md`(13-5 · 13-6)
- 테스트는 이름이 확인하는 계약을 말한다(본문은 그대로). 설정 파일은 뜻 · 단위만. `{# #}` 머리 변수 목록은 템플릿 계약이라 둔다
- 지운 주석은 git 에 있다 — src 는 커밋 `8866103`, tests 는 13-3b 를 시작한 커밋(「진행」 메모). 「도구」의 주석 뽑기

## 할 것

### 13-1 버그 · 데드코드 · 결정 반영 (동작이 바뀐다)

먼저 읽을 것: `docs/DESIGN.md` §5 · §6.1 · §7.4 · §7.8 · §8, `docs/DECISIONS.md` D88 · D104 · D125 · D127 · D137 · D138 · D141

- [x] **palette 를 설정에서 검사** — `config.py` `ImagesConfig.palette` 에 색 개수 하한이 없다. 모자라면 `images/render.py` `palette_roles` 가 제목 카드를 그릴 때 `ValueError` 를 던지고, `writer/post.py` `write_post` 는 `AgentStepError · _Quality · RenderError` 만 잡아 리서치 · 작성을 다 쓴 뒤 실행 전체가 죽는다. 설정 모델에서 5개 이상으로 거부하고 `palette_roles` 의 검사는 불변조건(`RuntimeError`)으로 → 검증: 4색 설정이 `load_settings` 에서 `ConfigError`
- [x] **ECOS 행 파싱** — `collector/ecos.py` `EcosClient.series` 는 `DATA_VALUE` 만 `try` 안이다. 행이 dict 가 아니거나 `TIME` 이 없으면 `KeyError` · `AttributeError` 가 `Collector._guard`(`CollectorError` 만 잡음)를 빠져나가 수집이 죽는다 → `CollectorError(OTHER)` 로. 검증: 그런 응답에서 경고 하나로 끝나는 테스트
- [x] **한도로 멈춘 글에 다시 쓰기 줄** — `notify/message.py` `_post_lines` 에서 `failure == limit` 이고 리서치가 남은 글이면 `→ blog rewrite --post-dir <글 폴더>`. 알림 문구 모듈은 값만 받아 글자를 만든다 — 「이어 쓸 수 있음」은 `writer/post.py` 가 `PostOutcome` 칸으로 넘긴다. 키워드 상태는 그대로(NEW). 검증: 알림 문구 테스트
- [x] **글 수 +1 · 목록 항목 없음** — `publisher/save.py` `ChromeDriver.save` 의 `_entry_near` 실패는 지금 `SaveStop(OTHER)` → 알림이 `→ blog save --post-dir` 를 준다(따르면 임시저장 글이 둘). 그 경우를 구별해 알림에서 다시 저장 줄을 빼고 「저장됐을 수 있음 — 임시저장 목록을 확인」. `posts` · `saves` 기록 방식은 계획에서 정한다. 검증: 가짜 드라이버 테스트 + 알림 문구
- [x] **불가능 값에서 멈춤** — `collector/pipeline.py` `_topic` 은 모르는 주제를 조용히 바꾼다 → `writer/select.py` `_topic` 처럼 `RuntimeError`(`cli.py` `_topic` 까지 config 옆 함수 하나로). `cli.py` `_topic` 의 `ValueError` → `RuntimeError`. `style/stickers.py` `_wait` 는 시간이 다 돼도 조용히 돌아간다 → 오류
- [x] **쓰지 않는 설정 삭제** — `[blog] rss_url`(읽는 곳 0 · `style/extract.py` 가 `RSS_URL` 로 직접 만듦), `[style] sticker_missing`(값 하나 · 읽는 곳 0), `[agent] system_prompt_mode` 와 `agent/invoke.py` `SYSTEM_PROMPT_FLAGS`(append 로 확정, D27). 설정 모델 · `config/config.toml` · `tests/fixtures/config.toml` · 테스트
- [x] **쓰지 않는 상수 · 칸** — `schedule.py` `NOT_LOADED_EXIT`(src 0곳 · 테스트만), `collector/naver_search.py` `NewsItem.pub_date`(읽는 곳 0), 스키마 v7 로 `runs.REQUESTED_COUNT` · `EFFECTIVE_COUNT` 삭제(값이 든 행 0 — 2026-11-24 조회). v7 은 `blog db backup` → 승인 → 적용 → `PRAGMA user_version` · 칸 확인
- [x] **옛 글 패키지 이관 → 호환 validator 삭제** — `runs/*/post-*/` 의 `post.json` · `draft*.json` 중 옛 모양 35개(post 13 · draft 22, 2026-11-24 셈): 문단에 `emphasis` 없음 · 인용구에 `style` 없음 · 패키지에 `thumbnail_lines` 없음
  - 순서: 다시 센다(읽기만) → 그 파일들을 `data/backups/` 에 tar 로 → 사용자 승인 → 빠진 칸만 기본값(`[]` · `"default"` · `[]`)으로 채움 → 모든 `post.json` 은 `PostPackage`, `draft*.json` 은 `PostDraft` 로 읽혀야 함 → `models.py` 의 `_paragraph_before_emphasis` · `_quote_before_style` · `_package_before_thumbnail` 와 그 테스트(`tests/test_models.py` 등) 삭제
  - 이관 스크립트는 일회성 — 저장소에 남기지 않는다. `poc/out/` 의 `post.json` 4개는 옮기지 않는다(끝난 PoC — 이제 읽히지 않는다고 사용자에게 알림)
  - 까닭: `writer/recent.py` `load_recent` 가 최근 90일 글을 유사도 대조에 읽는데, 읽지 못한 글은 조용히 건너뛴다 — 이관 없이 지우면 그 글들이 대조에서 빠진다
- [x] **테스트의 `type: ignore` 3곳** — `tests/test_notify_message.py` `_post` · `_report` · `_call` 의 `X(**values)  # type: ignore[arg-type]` → 기본 인스턴스 + `dataclasses.replace(기본, **fields)`. `config.py` `load_settings` 의 `# pyright: ignore[reportCallIssue]`(pydantic-settings 의 `_env_file`)는 둔다 — 대안이 더 복잡하다
- [x] 문서 — DESIGN §5 · §6.1(runs 칸) · §7.8(알림) · §8(PostPackage 호환 문장). DECISIONS 는 13-6 에서 DESIGN 에 합치므로 여기서는 새 결정을 DECISIONS 에 줄로 더한다(다음 번호부터: 옛 패키지 이관 · 호환 코드 제거 / 멈춘 글 알림 / 저장 확인 실패 알림 / 쓰지 않는 설정 · 칸 삭제). GLOSSARY 에 새 말이 생기면

### 13-2 구조 (동작 그대로)

먼저 읽을 것: `docs/DESIGN.md` §3 · §4 · §7

- [x] **패키지 순환 4쌍 끊기** — 지금은 모듈 단위로 돌지 않아 동작하지만, 하나만 더 생기면 함수 안 import 로 피하게 되는 자리다
  - agent ↔ config: `config.py` 가 `agent/accounts.py` `ACCOUNT_NAME` 을 가져온다 → 정규식을 config 쪽으로
  - gates ↔ publisher: `gates/structure.py` 가 `publisher/plan.py` `order_problems` 를 가져온다 → 블록 순서 규칙(`order_problems` · `_order_problems` · `_left_paragraph` · `_picture`)을 gates 쪽으로 옮기고 plan 이 가져다 쓴다. `check_block_order`(한 줄 포장)는 지운다
  - publisher ↔ writer, style ↔ writer: `writer/drafting.py` 의 스티커 매핑(`StickerChoice` · `StickerMap` · `load_sticker_map` · `STICKER_ITEM`)을 style 쪽 모듈로
  - writer → collector: `writer/select.py` 가 `collector/ai.py` `compact` 를 쓴다 → 공용 자리로
  - 검증: 아래 「도구」의 그래프 스크립트로 순환 0
- [x] **같은 뜻의 중복을 한 곳으로**
  - JSON 쓰기 헬퍼 3벌 — `writer/post.py` `_write_json` · `writer/command.py` `_save_json` · `publisher/save.py` `_write_json` → `fileio`
  - 공백 정리 5벌 — `models.py` `_lines` · `publisher/plan.py` `_lines` · `gates/readability.py` `_cell_lines` · `writer/emphasis.py` `normalized` · `publisher/editor.py` `_normalize` (+ `" ".join(x.split())` 12곳)
  - `TITLE_CARD_KEY` — `writer/assemble.py` · `publisher/plan.py` (글 패키지 계약)
  - 데이터랩 그룹 수 5 — `collector/pipeline.py` `DATALAB_GROUPS_PER_REQUEST` · `collector/datalab.py` `MAX_GROUPS_PER_REQUEST`
  - 형식 목록 — `cli.py` `TOPICS` → `get_args(Topic)`
  - 키 파일 검사 2벌 — `doctor.py` `check_key_file` · `agent/accounts.py` `account_token` (권한 600 상수도 `doctor` · `accounts` · `lock` 에 각각)
  - `"MANUAL"` · `"SCHEDULE"` 문자열 src 12곳 → `run.Trigger`
  - `SYSTEM_PATH_DIRS` — `agent/invoke.py` · `schedule.py`. `OTHER_RETRY_WAIT_SECONDS` — 검색 · 데이터랩 · ECOS 클라이언트(선택)
  - `publisher/editor.py` `LAYER_TAGS_JS` 안에 다시 박힌 「카테고리 목록 버튼」 → `CATEGORY_BUTTON` 을 인자로
  - Protocol — `EventLog` 3곳(`collector/pipeline.py` · `agent/pool.py` · `writer/caller.py`), `writer/caller.py` `StepCaller` ≈ `agent/pool.py` `RatedCaller`
  - 같은 몸통 — `ChromeDriver._pause` · `ChromePanel._pause`, `cli.py` `_confirm` · `_ask_in_terminal`, `publisher/editor.py` `_appears` · `_wait`
  - `db/schema.py` 의 똑같은 `_migrate_to_vN` → 문 묶음의 튜플 하나로(이미 만든 DB 의 동작은 그대로)
  - `agent/isolation.py` `_json_lines` 와 `agent/invoke.py` 의 줄 단위 JSON 읽기
- [x] **긴 인자 목록** — `writer/drafting.py` `write_variables`(kwargs 22) · `writer/post.py` `_PostFlow._write` 의 `variables()`(writer 설정 11칸을 다시 나열) → `WriterConfig` 를 넘김. 한 곳에서만 불리는 `writer/command.py` `_write`(위치 인자 12) · `collector/command.py` `_collect`(9)는 부르는 쪽에 합침
- [x] **`writer/review.py` `Review`** — 칸 8개에 같은 지적이 두 모양의 문자열로 있다(`should_fix` · `revisions`, `checks` ⊂ `failures`). 원본(지적 · 기계 사유 · 숫자 결과)만 두고 문자열은 쓸 때 만든다. `gate.json` 의 모양을 바꿔도 되는지(읽는 코드 없음 — 사람이 보는 기록)는 계획에서 사용자에게 묻는다
- [x] **`cli.py`** — 「설정 읽기 + except + Exit」 반복 12곳 → 헬퍼 하나
- [x] 문서 — DESIGN 의 모듈 · 함수 이름이 바뀐 곳(§3 트리 · §4.2 · §4.6 · §7.6 표)

### 13-3 주석 · docstring 의 근거 표기 (동작 그대로)

시작 전: 13-2 가 커밋됐는지 본다 — 아래 AST 대조는 `HEAD` 와 비교해, 13-2 변경이 남아 있으면 그것까지 「다름」으로 나온다

기준은 위 「주석 방침」. 범위: `src/`, `tests/`(D · P번호 · `[실측]` 날짜만), `config/config.toml`, `tests/fixtures/config.toml`, `scripts/`, `agent/prompts/*.md` 의 머리 주석, `templates/`

- [x] src 주석 · docstring — 「주석 방침」대로 모두 지움(스크립트 · AST 대조). 남은 docstring 25개 = typer 명령 21 · 스키마 모델 4
- [x] tests docstring · 주석의 근거 표기 — D · P · `[실측]` · 문서 참조 0. 설명 문장은 둠
- [x] 단계 번호 · 「~ 전의」 · 설계 요약 docstring · 외부 시스템 사실 — src 주석을 모두 지워 해당 없음. 외부 사실은 13-5 · 13-6 이 DESIGN 으로
- [x] `config/config.toml` · `tests/fixtures/config.toml` 주석 — 뜻 · 단위만. 콘솔 한도 수치를 지워 `docs/SETUP.md` 의 「한도는 그 주석에 있다」 줄을 고침
- [x] 사람에게 보이는 문구의 D번호 — `cli.py` help 2 · `blog usage` docstring(`--help`) 1, `publisher/editor.py` 2(+ `tests/test_publisher_editor.py` 기대값 4), `style/analyze.py` 1, `style_packs/smy375/profile.json` 의 같은 줄은 손으로
- [x] 머리 주석 — `scripts/` 는 shebang 만(사용법은 SETUP §3), `templates/title_card.html` 은 변수 목록 · `data-fit` 계약만, `agent/prompts/write.md` 는 D136 만 뺌. 「블록 하나는 2 ~ 4줄」은 모델에 가는 글이라 그대로
- [x] 검증: 전체 검사 892 통과 · AST 대조 같음 125 / 다름 6(위 문구 · CSS · 테스트 가짜 페이지의 JS 주석) · pydantic 스키마 53개 HEAD 와 같음 · TOML 두 벌 값 같음 · 템플릿 · `write.md` jinja 컴파일 같음 · 근거 표기 src D 3(스키마 설명 — 13-6) · 나머지 0

### 13-3b 테스트 주석 0 (동작 그대로)

시작 전: 13-3 이 커밋됐는지 본다(AST 대조가 `HEAD` 와 비교한다). 시작한 커밋 해시를 「진행」 메모에 적는다 — 지운 테스트 docstring 의 출처가 된다

- [ ] 이름만으로 무엇을 확인하는지 알 수 없는 테스트를 먼저 고친다 — 지우기 «전에» docstring 을 읽고 고정하는 계약을 이름으로 옮긴다. 22자 미만 3개(`test_plain_tags_pass` · `test_classify_entry` · `test_ending_classes`)는 반드시. 「왜」(외부 시스템 사실 · 정책 까닭)는 이름에 넣지 않는다 — 13-5 · 13-6 이 DESIGN 으로
- [ ] `tests/` 의 docstring(700개 · 3,896줄) · 주석(98줄)을 지운다 — 「도구」의 주석 지우기. 도구 지시(`# pyright:` · `# noqa` · `# type:`)는 둔다. 문자열 안(가짜 페이지)의 HTML · JS 주석도 — `grep -n "//\|<!--\|/\*" tests/*.py` 로 찾아 손으로. `tests/fixtures/config.toml` 은 설정 파일이라 뜻 · 단위 주석을 둔다
- [ ] 검증: 전체 검사(테스트 수 892 그대로) · AST 대조(「다름」은 이름을 바꾼 테스트 · 문자열 안 주석을 지운 파일만 — 따로 적는다) · tests 의 주석 · docstring 0(도구 지시 제외)

### 13-4 문서 A — 색인 · 규칙 · 안내 문서

- [ ] `CLAUDE.md`
  - 머리말을 「문서 색인」 표로(13-6 전까지는 DECISIONS · EDITOR_NOTES 행을 「13-6 에서 DESIGN 에 합침」으로 둔다)
  - 「세션 시작할 때」 → `docs/BACKLOG.md` → (있으면) 진행 중인 단계 프롬프트 → DESIGN 의 해당 절
  - 「전역 규칙과 다르게 하는 것」 — DECISIONS 행(폐기 줄 유지)을 지우고, 진행 상태 행(D91 · ROADMAP)은 「BACKLOG(해결되면 지운다) · 단계 프롬프트」로, 「근거는 GLOBAL_INVENTORY 의 결정 칸」은 지운다(근거는 13-6 에서 DESIGN 「범위 · 원칙」으로)
  - 「사용 한도와 계정」 — 규칙(AI 가 잰다 · 사람에게 묻지 않는다 · 계정을 스스로 고른다)만 남기고 동작 설명은 DESIGN §4.6 을 가리킨다
  - 「단계를 마칠 때」 — ROADMAP · POC · DECISIONS 줄을 「BACKLOG 에서 해결한 항목 지우기 · DESIGN 의 그 장치와 「왜」 고치기」로
  - 주석 방침 — 13-3 에서 「전역 규칙과 다르게 하는 것」에 행으로 넣었다(D146). 이 묶음에서는 손대지 않는다(D번호는 13-6)
- [ ] `docs/BACKLOG.md` 새로 — 머리말에 「해결되면 지운다 — 쌓지 않는다」. ROADMAP 의 「운영 중 남은 일」(때가 되면 알릴 것 포함)과 「지금 하는 일: `prompts/claude-code/13-cleanup.md`」. 「08 이후 시험 임시저장 글 지우기」가 끝났는지 사용자에게 묻고, 남았으면 남은 일로. 설정 값(계정 순서 등)은 키 이름으로. P · D번호 근거는 13-6 에서 정리하므로 이 단계에서는 그대로 옮긴다
- [ ] `docs/ROADMAP.md` 지움 · `docs/GLOBAL_INVENTORY.md` 지움 — 지우기 전에 남길 근거가 있는지 본다(GLOBAL_INVENTORY 의 결정 근거는 13-6 「범위 · 원칙」 후보로 이 파일 「대응표」 아래에 메모). 두 문서를 가리키는 곳을 모두 고친다(README · DESIGN §4.4 · DECISIONS)
- [ ] `README.md` — 소개 몇 줄 + 「문서 목록은 `CLAUDE.md` 의 문서 색인」. 문서 표는 지운다
- [ ] `docs/SETUP.md` — 「필요 단계」 열 · §6 ego lite · 「10 단계 이후」 같은 단계 문장, D번호. 오류 문구가 가리키는 절 번호(§2 · §3 · §7 ~ 9 · §10 · 「설정 파일과 .env」)는 바꾸지 않는다 — 바꾸면 src 의 오류 문구 16곳을 함께 고친다
- [ ] `docs/GLOSSARY.md` — 설정 값(「운영 3」 · 「지금은 smy375」), D · P번호
- [ ] **`tests/test_docs.py` 새로** — ① CLAUDE.md 색인의 `docs/*.md` 와 실제 `docs/*.md` 가 서로 빠짐없이 같다 ② 색인 · 문서가 가리키는 저장소 경로가 있다 ③ src 오류 문구가 가리키는 `docs/SETUP.md §N` 이 있다. 13-6 에서 ④ D · P번호가 저장소에 없다 · DESIGN § 참조가 살아 있다를 더한다
- [ ] 검증: 전체 검사(새 테스트 포함) + 지운 문서 이름이 남은 곳 0

### 13-5 문서 B — 설계 통합 ① (DESIGN 골격 + DECISIONS 앞 절)

- [ ] 시작할 때 `docs/DECISIONS.md` 의 줄 ID 를 모두 뽑아 이 파일 「대응표」에 붙인다(「도구」의 대응표 점검)
- [ ] `docs/DESIGN.md` 새 골격 — ① 범위 · 원칙 ② 전체 흐름 ③ 에이전트 실행과 격리 · 계정 고르기 ④ 수집 ⑤ 작성 · 검사 ⑥ 이미지 · 조립 ⑦ 임시저장(네이버 에디터 사실 포함) ⑧ 알림 · 실행 · 예약 ⑨ 데이터 ⑩ 실패 처리 ⑪ 안전 · 보안. 장치마다 «어떻게» 요점 + 「왜」 한 줄
  - 남길 것: 모듈 사이 흐름 · 외부 시스템 사실 · 안전 장치 · 데이터 칸의 뜻 · 코드만 봐서는 모르는 계약(지금 §8 의 모양)
  - 값은 키 이름만(「(운영 3)」 · 「(운영 2)」 등)
  - 코드에서 나오는 것은 가리키기만: 저장소 트리는 최상위 폴더의 역할만, 환경변수 표 → `src/blog_auto/agent/invoke.py` `FIXED_ENV` · `build_env`, 실패 패턴 문자열 → `src/blog_auto/agent/failures.py`, CLI 표 → `--help` · COMMANDS
  - 낡은 문장: §2 그림의 「실패 시 1회 재작성」, §7.8 「모니터링 경고 — 11」 · §7.9 5번 「실효 편수는 11」, §3 · §4.4 의 `agent/.claude/` · 저장소 `.claude/`(둘 다 없음 — §4.4 는 통째로), §11 「PoC 로 정할 것」과 머리말의 `(PoC)` 규칙, 「07 에서 더함」 · 「10b 수동 실행의 저장 화면으로 본다」 같은 단계 문장
  - `agent/pool.py` 처럼 쓴 경로는 저장소의 `agent/` 폴더(프롬프트)와 헷갈린다 — `src/blog_auto/agent/…` 로
  - 외부 시스템 사실(claude CLI · 크롬 · 외부 API 응답 모양)은 13-3 이 src 주석에서 지웠다 — 「도구」의 주석 뽑기로 `8866103` 의 src 주석과 13-3b 시작 커밋의 tests docstring 을 보고 그 절에 한 줄씩(이미 있으면 건너뜀). 네이버 에디터 사실은 13-6 ⑦
  - 그 사실마다 그 동작을 고정하는 테스트가 있는지 본다 — 주석이 없어진 «이상해 보이는 코드»를 다음 사람이 「단순화」해 깨뜨리지 않게 막는 것은 이제 테스트뿐이다. 없는 것은 목록으로 사용자에게 보이고, 테스트를 더할지 묻는다. 13-3 표본 6개 중 없음 2: `browser/chrome.py` 가 자동화 옵션(`--enable-automation`)을 붙이지 않음, `publisher/editor.py` 가 스티커를 넣은 뒤 2초 쉼
- [ ] ① ~ ⑥ 절에 DECISIONS 의 해당 결정을 흡수하고 「대응표」에 자리를 적는다 — 「목적과 범위」 · 「기술 스택과 환경」 · 「에이전트」 · 「글 품질」 · 「이미지」 · 「말투」 · 「트렌드」 묶음
  - 지금 유효한 결정만. 지금과 맞지 않는 줄을 그대로 옮기지 않는다: D36(should_fix 를 알림 · 미리보기에 — 지금은 사람에게 가지 않음) · D38(넘긴 숫자가 미리보기 · 알림에 — 지금 `gate.json` 에만) · D56(미리보기) · D84(D85 언급) · D34 「07 단계에서」 · D37 「07 · 08 에서 정한다」 · D41 「08 에서 구현한다」
  - 「왜」는 「되돌리면 무엇이 깨지나」가 보이게 한 줄 — 지금 설계를 지키는 데 필요한 수치 하나는 `[실측]` 날짜와. 출처는 「(YYYY-MM-DD 확정)」. D · P번호는 쓰지 않는다
  - 스택처럼 CLAUDE.md 에 이미 있는 것은 CLAUDE.md 하나로
- [ ] 검증: 전체 검사 + 「대응표」의 ① ~ ⑥ 묶음 칸이 다 찼다

### 13-6 문서 C — 설계 통합 ② (나머지 절 · EDITOR_NOTES) · 옛 문서 지움

- [ ] ⑦ ~ ⑪ 절에 DECISIONS 의 「임시저장」 · 「운영」 · 「개발 방식」 묶음을 흡수하고 「대응표」에 자리를 적는다 — 개발 방식(D90 ~ D94 · D98 · D106 · D123 등) 중 지금도 유효한 것은 CLAUDE.md 로, 끝난 단계에 관한 것은 버린다
- [ ] `docs/EDITOR_NOTES.md` → ⑦ 임시저장 절의 「네이버 에디터 사실」로
  - 옮길 것: 지금도 참인 이름표 · 셀렉터 · 입력 방식 · 동작 특이점(§3 ~ §7 의 사실)
  - 버릴 것: PoC 경위(머리말의 `poc/` 문장 · §7 의 05 E2E 세부 · §8 PoC 대기 값 표 · §9 PoC 확인 절차), 운영과 다른 문장(§9-3 「불러와 다시 대조」 — 운영은 하지 않음, §1 「이동 1회 재시도를 검토」 — 이미 함), 끝난 미확인(§10 의 태그 · 인용구 모양)
  - DESIGN §7.6 과 겹치는 사실은 하나로
  - `8866103` 의 `publisher/` · `style/` 주석에 있던 에디터 사실도 함께(「도구」의 주석 뽑기) — 고정하는 테스트가 있는지도 13-5 와 같이 본다
- [ ] `docs/POC.md` — DESIGN 의 「왜」 · BACKLOG 가 기대던 수치 중 지금도 필요한 것을 옮겼는지 본다
- [ ] 「대응표」가 다 찼는지 확인 → 사용자에게 「지움」으로 적은 결정 목록을 보이고 확인 → `docs/DECISIONS.md` · `docs/POC.md` · `docs/EDITOR_NOTES.md` 지움
- [ ] 남은 D · P번호를 걷어 낸다 — CLAUDE.md · GLOSSARY · BACKLOG · SETUP · COMMANDS · README · `agent/` · `style_packs/`
  - `src/blog_auto/models.py` 스키마 설명 docstring 의 D23 · D136(`PostDraft` · `Decision` · `FinalDraft`)은 `--json-schema` 로 AI 에게 간다 — 지우면 AI 입력이 바뀌므로 사용자에게 묻는다
- [ ] CLAUDE.md 색인에서 DECISIONS · EDITOR_NOTES 행을 지운다, `tests/test_docs.py` 에 ④ 를 더한다
- [ ] 검증: 전체 검사 + 「도구」의 참조 점검 0

### 마무리

- [ ] 13-1 의 새 결정이 DESIGN 의 그 장치 옆 「왜」로 들어갔는지 본다
- [ ] **주석 규칙 — 저장소 쪽 먼저, 전역은 그 뒤** — 순서가 반대면 그 사이 팀 저장소에 쓴 코드만 주석 없이 들어간다. 문안은 이 파일 끝 ① ~ ④ — 사용자에게 보이고 확정한 뒤 반영한다. 전역 · 다른 저장소는 이 저장소 절대 규칙 때문에 이 세션에서 고치지 않는다 — 사용자가 직접 하거나 그 저장소 세션에서
  1. `ghg-docs/_스킬/ghg-team-plan/SKILL.md` 에 「주석」 절(①) — 두 저장소가 `.claude/skills/` 링크로 같은 스킬을 쓴다. 「3. 구현」의 티켓번호 줄은 그 절로 옮긴다
  2. `ghg-apps` · `ghg-bats` 의 `CLAUDE.local.md` 에 한 줄(②) — 세션마다 실리는 것은 팀 `CLAUDE.md` 가 아니라 이 파일이다(`claudeMdExcludes`). 스킬은 부를 때만 실려, 이 줄이 「이 저장소는 주석을 쓴다」를 세션 시작부터 알린다. `ghg-apps` 「엔드포인트를 정의하는 파일은 「계약」을 적는다」의 전역 절 참조도 고친다
  3. 전역 `~/.claude/CLAUDE.md` 주석 절(③) · `~/.claude/rules/python-tests.md`(④). `~/.claude/rules/java.md` 「javadoc 은 HTML 로 렌더된다」는 주석을 쓰는 저장소용이라 그대로
  4. 확인 — `ghg-apps` 에서 새 세션을 열어 ② 의 줄이 실리는지, 스킬을 열면 「주석」 절이 있는지. 전역 절 이름(「주석은 코드가 못 하는 말만」)을 가리키는 곳 0 — `ghg-docs/.claude/plan/` 의 지난 계획서 3개는 그때의 기록이라 뺀다. 이 저장소 CLAUDE.md 「전역 규칙과 다르게 하는 것」의 주석 행은 전역과 같아진 부분을 걷어 이 저장소만의 것(스키마 설명 모델 · 설정 파일)만 남긴다
- [ ] **전역 문서 규칙** — 이 파일 끝 ⑤ 를 사용자에게 보이고 확정한다
- [ ] `docs/BACKLOG.md` 「지금 하는 일」 줄을 지운다
- [ ] **이 파일을 지운다** — 남길 근거는 그 전에 영구 문서로 옮겼는지 본다(「이 파일을 지금 지워도 잃는 것이 없는가」)
- [ ] 전체 검사 · 커밋 메시지 후보

## 진행

상태: ⬜ 대기 · 🟨 진행 중 · ✅ 완료

| 묶음 | 상태 | 날짜 | 메모 (멈춘 자리 · 커밋 여부) |
| --- | --- | --- | --- |
| 13-1 버그 · 데드코드 · 결정 반영 | ✅ | 2026-11-24 | 커밋 `ad03209`. 결정 D142 ~ D145. 데이터: 스키마 v7 적용(백업 `data/backups/blog-20261124-173021.db`), `runs/` 35개 이관(원본 `data/backups/runs-old-packages-20261124.tar.gz`) — 70 / 70 읽힘. 알림 줄은 원고가 남으면 `--keep-draft`, 「저장됐을 수 있음」은 글 수 +1 을 본 뒤의 실패 모두, 기록은 그대로(FAILED · SAVE_FAILED). `style/stickers.py` `_wait` 는 테스트하려고 `wait_for_panel` 로 공개. 발견(목록 밖 · 손대지 않음): `collector/naver_search.py` `NewsItem.raw` 도 읽는 곳 0 |
| 13-2 구조 | ✅ | 2026-11-24 | 세션 끝에 커밋 전(staged) — 다음 세션은 커밋됐는지 먼저 본다(「이어 받는 법」 2). 순환 0(점검 스크립트), 테스트 단언 변경 0줄, `gate.json` 은 C 전후 64개 같음(`variation` 제외 — 시드 없는 테스트). 계획과 달라진 곳: 스티커 매핑은 `style/packs.py` 가 publisher ↔ style 순환을 새로 만들어 최상위 `style_packs.py` 로, `writer/command.py` `_write` 는 합치면 안의 `return` 이 「다 쓴 뒤 임시저장」을 건너뛰어 인자를 keyword-only 로만. 정한 것(사용자 추천대로): `gate.json` 모양 그대로 · JSON 쓰기는 3벌만 · 키 파일 검사는 상수만 · `OTHER_RETRY_WAIT_SECONDS` 그대로. 발견(손대지 않음): `publisher/editor.py` `_normalize` 가 `str(값)` 이라 페이지 값이 null 이면 「None」과 대조됨(대조가 달라 멈추는 안전한 쪽) |
| 13-3 주석 · docstring 근거 표기 | ✅ | 2026-11-24 | 커밋 전 — 다음 세션은 커밋됐는지 먼저 본다. CLAUDE.md 「전역 규칙과 다르게 하는 것」에 주석 행 · DECISIONS D146 · SETUP 109줄(콘솔 한도) · ROADMAP 13 줄도 고침. 계획과 달라진 곳: 근거 표기만이 아니라 src 주석 · docstring 을 모두 지움(사용자 결정, D146). 정한 것(추천대로): tests 의 문서 참조도 지움 · `profile.json` 한 줄 손으로 · `write.md` 「2 ~ 4줄」 그대로. 발견: pydantic 모델 docstring 이 `--json-schema` 의 `description` 이 되어 AI 에게 간다 — 그 4개는 글자를 그대로 둠(13-6 에서 D번호를 물음) |
| 13-3b 테스트 주석 0 | ⬜ | | |
| 13-4 문서 A — 색인 · 규칙 · 안내 | ⬜ | | |
| 13-5 문서 B — 설계 통합 ① | ⬜ | | |
| 13-6 문서 C — 설계 통합 ② · 옛 문서 지움 | ⬜ | | |
| 마무리 | ⬜ | | |

## 대응표 (13-5 · 13-6 이 채운다)

DECISIONS 의 결정 하나하나가 어디로 갔는지 — 「DESIGN ⑤ 작성 · 검사」 · 「CLAUDE.md 스택」 · 「지움: 까닭」. 13-5 시작 때 줄 ID 를 모두 붙인다. 다 차기 전에는 DECISIONS 를 지우지 않는다.

| ID | 결정 (한 줄) | 간 자리 |
| --- | --- | --- |

## 도구 (읽기만 — 결과를 그대로 보고에 붙인다)

패키지 순환 (13-2 검증 — 출력이 비어야 한다):

```bash
cd src && python3 - <<'EOF'
import ast, pathlib, collections
edges = collections.defaultdict(set)
for path in pathlib.Path("blog_auto").rglob("*.py"):
    src = path.with_suffix("").parts[1]
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("blog_auto."):
            dst = node.module.split(".")[1]
            if dst != src: edges[src].add(dst)
for a in sorted(edges):
    for b in sorted(edges[a]):
        if a < b and a in edges.get(b, ()): print("package cycle:", a, "<->", b)
EOF
```

주석 · docstring 안 근거 표기 셈 (13-3 전후 — 묶음 이름을 바꿔 `tests` 도 센다):

```bash
python3 - <<'EOF'
import io, re, tokenize, pathlib, collections
pat = {"[실측]": r"\[실측\]", "P번호": r"\bP\d{1,2}\b", "D번호": r"\bD\d{2,3}\b", "사용자 결정": r"사용자 (결정|승인|요청)", "문서 참조": r"DESIGN §|docs/"}
for root in ("src/blog_auto", "tests"):
    counts = collections.Counter()
    for f in pathlib.Path(root).rglob("*.py"):
        texts, prev = [], None
        for t in tokenize.generate_tokens(io.StringIO(f.read_text()).readline):
            if t.type == tokenize.COMMENT: texts.append(t.string)
            if t.type == tokenize.STRING and prev in (tokenize.INDENT, tokenize.NEWLINE, tokenize.NL, tokenize.DEDENT, None) and t.string.startswith('"""'): texts.append(t.string)
            if t.type not in (tokenize.NL, tokenize.COMMENT): prev = t.type
        for k, p in pat.items(): counts[k] += len(re.findall(p, "\n".join(texts)))
    print(root, dict(counts))
EOF
```

에이전트 셸은 `VIRTUAL_ENV` 가 다른 프로젝트를 가리킬 수 있다 — `uv run` · `scripts/check.sh` 는 `env -u VIRTUAL_ENV` 로 부른다.

주석 뽑기 (13-5 · 13-6 — 지운 주석 · docstring 을 그 커밋에서 파일마다 줄 번호와 함께. src 는 `REV=8866103 ROOT=src/`, tests 는 `REV=<13-3b 시작 커밋> ROOT=tests/`):

```bash
REV=8866103 ROOT=src/ python3 - <<'EOF'
import io, os, subprocess, tokenize
rev, root = os.environ["REV"], os.environ["ROOT"]
for path in subprocess.run(["git", "ls-tree", "-r", "--name-only", rev, root], capture_output=True, text=True).stdout.split():
    if not path.endswith(".py"): continue
    source, prev, out = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True, text=True).stdout, None, []
    for t in tokenize.generate_tokens(io.StringIO(source).readline):
        if t.type == tokenize.COMMENT: out.append(f"{t.start[0]}: {t.string}")
        if t.type == tokenize.STRING and prev in (tokenize.INDENT, tokenize.NEWLINE, tokenize.NL, tokenize.DEDENT, None) and t.string.startswith('"""'): out.append(f"{t.start[0]}: {t.string}")
        if t.type not in (tokenize.NL, tokenize.COMMENT): prev = t.type
    if out: print(f"=== {path}", *out, sep="\n")
EOF
```

주석 지우기 (13-3b — 인자로 받은 `.py` 의 주석 · docstring 을 지운다. 도구 지시만 남기고, 몸통이 docstring 뿐이면 `pass`. 뒤에 `env -u VIRTUAL_ENV uv run ruff format tests && env -u VIRTUAL_ENV uv run ruff check --fix tests` — import 뒤 빈 줄):

```bash
python3 - $(git ls-files 'tests/*.py') <<'EOF'
import ast, io, re, sys, tokenize, pathlib
DIRECTIVE = re.compile(r"^#\s*(pyright:|noqa|type:|fmt:)")
for name in sys.argv[1:]:
    path = pathlib.Path(name); source = path.read_text(); lines = source.splitlines(keepends=True)
    drop, replace = set(), {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                start, end = first.lineno - 1, first.end_lineno - 1
                if len(node.body) == 1:
                    replace[start] = lines[start][: len(lines[start]) - len(lines[start].lstrip())] + "pass\n"
                    drop.update(range(start + 1, end + 1))
                else:
                    drop.update(range(start, end + 1))
                    if end + 1 < len(lines) and not lines[end + 1].strip(): drop.add(end + 1)
    for t in tokenize.generate_tokens(io.StringIO(source).readline):
        row = t.start[0] - 1
        if t.type != tokenize.COMMENT or DIRECTIVE.match(t.string) or row in drop: continue
        before = replace.get(row, lines[row])[: t.start[1]]
        if before.strip(): replace[row] = before.rstrip() + "\n"
        else: drop.add(row)
    path.write_text("".join(replace.get(i, l) for i, l in enumerate(lines) if i not in drop))
EOF
```

AST 대조 (13-3 — 바뀐 `.py` 가 docstring 말고 같은지. 「다름」으로 나온 파일은 사람에게 보이는 문구를 고친 곳인지 하나씩 본다):

```bash
python3 - <<'EOF'
import ast, subprocess
def body(source):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                node.body = node.body[1:] or [ast.Pass()]
    return ast.dump(tree)
for path in subprocess.run(["git", "diff", "--name-only", "--", "*.py"], capture_output=True, text=True).stdout.split():
    before = subprocess.run(["git", "show", f"HEAD:{path}"], capture_output=True, text=True).stdout
    print("같음" if body(before) == body(open(path).read()) else "다름", path)
EOF
```

대응표 점검 (13-5 · 13-6 — DECISIONS 의 ID 중 이 파일 「대응표」에 없거나 「간 자리」가 빈 것):

```bash
python3 - <<'EOF'
import re, pathlib
ids = re.findall(r"^\| (D\d+) ", pathlib.Path("docs/DECISIONS.md").read_text(), re.M)
table = pathlib.Path("prompts/claude-code/13-cleanup.md").read_text().split("## 대응표", 1)[1].split("\n## ", 1)[0]
rows = {m[0]: m[1].strip() for m in re.findall(r"^\| (D\d+) \|[^|]*\|([^|]*)\|", table, re.M)}
missing = [i for i in ids if i not in rows]
empty = [i for i in ids if i in rows and not rows[i]]
print("DECISIONS 줄", len(ids), "· 대응표에 없음", missing, "· 자리 빔", empty)
EOF
```

문서 참조 점검 (13-4 ~ 13-6 — 없는 경로 · D번호 · DESIGN § 참조, POC 를 지운 뒤에는 P번호도 문제로 센다. 2026-11-24 기준선: D · P · § 는 0, 경로 8건은 `~/.claude` · `src/blog_auto/` 기준의 짧은 표기라 오탐 — 13-5 에서 `src/blog_auto/…` 로 고치면 줄어든다. DECISIONS 를 지운 뒤에는 남은 D번호가 모두 문제로 나온다):

```bash
python3 - <<'EOF'
import re, pathlib
files = [*pathlib.Path(".").glob("*.md"), *pathlib.Path("docs").glob("*.md"), *pathlib.Path("src").rglob("*.py"), *pathlib.Path("agent").rglob("*.md"), *pathlib.Path("style_packs").rglob("*.md"), pathlib.Path("config/config.toml")]
dec, poc = pathlib.Path("docs/DECISIONS.md"), pathlib.Path("docs/POC.md")
decisions = set(re.findall(r"^\| (D\d+) ", dec.read_text(), re.M)) if dec.exists() else set()
pocs = set(re.findall(r"^## (P\d+)\.", poc.read_text(), re.M)) if poc.exists() else set()
sections = set(re.findall(r"^#{2,3} (\d+(?:\.\d+)?)\.? ", pathlib.Path("docs/DESIGN.md").read_text(), re.M))
for f in files:
    t = f.read_text()
    for p in sorted(set(re.findall(r"(?<![\w/~.])(?:docs|src|agent|config|scripts|style_packs|templates|tests)/[\w./-]*\w\.(?:md|py|toml|sh|json|html)", t))):
        if not pathlib.Path(p).exists(): print(f, "없는 경로", p)
    for d in sorted(set(re.findall(r"\bD\d{2,3}\b", t)) - decisions): print(f, "없는 결정", d)
    for p in sorted(set(re.findall(r"\bP\d{1,2}\b", t)) - pocs): print(f, "없는 PoC", p)
    for s in sorted(set(re.findall(r"DESIGN(?:\.md)?`?\s*§\s*(\d+(?:\.\d+)?)", t)) - sections): print(f, "없는 DESIGN 절", s)
EOF
```

## 주석 · 문서 규칙 문안 (「마무리」에서 확정 · 반영 — 순서는 「마무리」)

ghg 두 저장소에서 세션을 열면 실리는 것(2026-11-24 조사): 전역 `CLAUDE.md`, 그 저장소 `CLAUDE.local.md`(팀 `CLAUDE.md` 는 `claudeMdExcludes` 로 빠짐), SessionStart 훅이 넣는 `ghg-docs` 의 `_세션시작` · `_접근정책` · `_접근정책_DB` · `_문서규율` · `_축적지식` · `_축적지식_연계운영`, 부를 때 실리는 스킬(`ghg-docs/_스킬/` 링크), `.java` 를 열 때 `~/.claude/rules/java.md`. 팀이 쓴 규칙(`docs/_작업가이드.md`)에는 주석 규칙이 없고, 주석 관례는 코드(Javadoc 이 든 파일 `ghg-apps` 931 / 2,140 · `ghg-bats` 568 / 933, 줄 주석 5,677 · 2,043)와 사용자의 개인 규칙(`ghg-apps` `CLAUDE.local.md` 「엔드포인트를 정의하는 파일은 「계약」을 적는다」 · `ghg-team-plan` 「3. 구현」의 티켓번호)에 있다. 커밋되는 주석에 넣지 않을 낱말은 `_문서규율.md` 「팀 코드 작업 문서」와 `ghg-team-hygiene` 훅.

① `ghg-docs/_스킬/ghg-team-plan/SKILL.md` 에 새 절 — 지금 전역 주석 절의 내용을 팀 저장소용으로 옮긴다:

> ## 주석 — 팀 저장소는 주석을 쓴다
>
> 전역 기본(주석 0)과 다르다 — 팀은 설계 문서 없이 코드와 PR 로 읽고 검토한다. 기존 코드도 그렇다(Javadoc 이 든 파일 `ghg-apps` 931 / 2,140 · `ghg-bats` 568 / 933 `[실측] 2026-11-24`).
> - **남긴다** — 호출자가 지킬 계약(엔드포인트는 그 저장소 `CLAUDE.local.md` 「엔드포인트를 정의하는 파일은 「계약」을 적는다」), 코드로 드러나지 않는 외부 연계의 사실, 지우면 안 되는 가드가 무엇을 막는지
> - **쓰는 법** — 간결체(명사 · 「~함」 · 「~됨」), 한 주석에 하나 1 ~ 2줄, 줄 주석은 `//`. Javadoc 은 HTML 로 렌더된다(`~/.claude/rules/java.md`)
> - **쓰지 않는다** — 코드를 말로 옮긴 것 · 실제보다 그럴듯한 요약 · 넣은 계기와 경위 · 지금 값 풀이 · 변경 이력 · 삭제한 코드 · 결정 ID 와 문서 절 번호. 주석이 길어지면 코드를 고칠 신호다
> - **티켓번호** — 지금 「3. 구현」의 티켓번호 줄을 여기로 옮기고 「전역 「주석은 코드가 못 하는 말만 한다」가 남기는 주석」을 「위 「남긴다」의 주석」으로
> - 커밋되는 주석에 넣지 않을 낱말은 `_문서규율.md` 「팀 코드 작업 문서」

② `ghg-apps` · `ghg-bats` 의 `CLAUDE.local.md` 「소스 변경은 팀 코드 작업이다」에 한 줄 — 그리고 `ghg-apps` 「엔드포인트를 정의하는 파일은 「계약」을 적는다」 첫 문장의 「전역 「주석은 코드가 못 하는 말만 한다」의 예외가 아니라 정확히 그 원칙이 요구하는 자리다」를 「`ghg-team-plan` 「주석」이 남기라는 계약이 가장 많이 모이는 자리다」로:

> - **이 저장소 코드는 주석을 쓴다** — 전역 기본(주석 0)과 다르다. 규칙은 `ghg-team-plan` 「주석」

③ 전역 `~/.claude/CLAUDE.md` — 「주석은 코드가 못 하는 말만 한다」 절 전체를 대신한다(저장소 이름은 넣지 않는다 — 전역은 어느 프로젝트에도 해당하는 것만):

> ## 주석 — 코드에는 두지 않는다 (테스트 코드도)
>
> 주석은 낡아도 아무것도 실패하지 않는다 `[실측] 2026-11-24` 한 저장소의 주석 179곳이 결정 ID 를 달았고 그중 넷이 폐기 · 다른 결정을 가리켰다. 쓰고 싶어지면 먼저 이름 · 구조를 고친다 — 주석이 필요해 보이는 것은 대개 그 코드를 정확히 이해하지 못했다는 신호다.
> - 이유 · 경위 → 커밋 메시지 · 계획서, 가드 · 계약 → 이름 · 타입 · 테스트, 외부 시스템 사실 → 설계 문서
> - **저장소 규칙이 앞선다** — 주석을 쓰는 저장소는 그 규칙을 저장소에 적어 둔다. 적힌 규칙이 없으면 0 이다
> - **주석이 아닌 것은 둔다** — 도구 지시 · 라이선스 헤더 · 프로그램이 읽는 docstring(CLI 의 `--help`, 스키마 생성기의 모델 설명 — pydantic 은 JSON 스키마 `description` 에 넣어 LLM 에 넘기는 스키마면 프롬프트다) `[실측] 2026-11-24` 결정 ID 를 걷어 내다 AI 에게 가는 스키마 설명 둘이 바뀌었다
> - 기존 주석은 두되, 고친 코드가 거짓으로 만든 주석은 함께 고치거나 지운다

④ `~/.claude/rules/python-tests.md` — 「Given-When-Then」 줄을 대신한다:

> - **이름이 계약을 말한다** — 테스트 이름은 확인하는 불변조건 · 계약을 문장으로 쓰고, 본문은 준비 · 실행 · 확인 세 덩어리로 빈 줄을 두어 나눈다. docstring · 주석은 쓰지 않는다(저장소 규칙이 정하면 그쪽). 확인은 되도록 한 계약만 고정하고, 복잡하면 assert 를 늘리기보다 테스트를 쪼갠다

⑤ 전역 「문서 — 리팩토링을 견디게 쓰고, 수명이 긴 쪽을 가리킨다」에:

> - **문서끼리도 한 사실은 한 곳에 둔다** — 둘째 문서는 그 자리를 가리킨다. 「왜」는 결정 목록을 따로 두지 않고 그 장치 옆에 한 줄로 둔다 `[실측] 2026-11-24` blog-auto 의 AI 마무리 흐름 하나가 설계 · 결정 문서 · 설정 주석 · 독스트링 다섯 곳에 있었다
> - **저장소 문서는 세션에 저절로 실리는 문서의 색인에 「언제 연다」와 함께 올린다** — 저절로 실리는 것은 `CLAUDE.md`(개인판이 있으면 `CLAUDE.local.md`)와 SessionStart 훅이 넣는 문서뿐이라, 거기서 가리키지 않는 문서는 있어도 열리지 않는다. 색인과 문서 폴더가 맞는지는 테스트로 고정한다
> - **구현 단계의 기록 문서(PoC 결과 · 단계 진행표 · 1회성 조사)는 단계가 끝나면 지운다** — 남길 결론과 근거 수치는 설계 문서의 그 장치 옆 「왜」로 옮기고, 이력은 git 에 둔다. 남은 일 목록은 해결되면 지운다 — 쌓지 않는다
