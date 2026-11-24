# 13 — 정리: 버그 · 데드코드 · 구조 · 주석 · 문서 경량화 (여러 세션)

이 파일 경로만 받아도 이어서 할 수 있게 쓴 인계 문서다. 모든 묶음이 끝나면 이 파일을 지운다(「마무리」).

## 이어 받는 법

1. 읽는다 — `CLAUDE.md`, 이 파일 전체, 고를 묶음이 가리키는 문서 절
2. `git status` · `git log --oneline -8` — 앞 세션의 변경이 커밋됐는지 본다. 커밋 안 된 변경이 있으면 무엇인지 사용자에게 먼저 묻는다(커밋은 사람이 한다)
3. 아래 「진행」 표에서 첫 ⬜ · 🟨 묶음을 고른다 — 한 세션에 한 묶음. 넘치면 묶음 안에서 끊고 「진행」 메모에 멈춘 자리를 적는다
4. 그 묶음의 계획을 대화로 내 승인받는다(CLAUDE.md 「계획 → 승인 → 구현 → 테스트 → 문서 갱신」) → 구현 → `scripts/check.sh` → 이 파일의 체크 · 「진행」 표를 고친다 → 커밋 메시지 후보를 낸다
5. 13-4 이후 항목의 셈 · 기준선은 13-3 을 마친 작업 트리(2026-11-24) 기준이다 — 「도구」로 다시 잰다. src · tests 에는 주석이 없다(13-3 · 13-3b · 「주석 방침」) — 고친 코드 · 새 테스트에도 달지 않는다

## 지킬 것

- **예약 실행이 매일 00:30 작업 트리의 코드로 돈다** (launchd 가 저장소의 `.venv/bin/blog` 를 부른다). 세션을 끝낼 때는 언제나 전체 검사가 통과한 상태로 둔다 — 반쯤 고친 채 두지 않는다
- 13-2 ~ 13-6 은 **동작을 바꾸지 않는 정리**다. 동작이 바뀌는 것은 13-1 의 항목뿐이다
- **데이터 변경은 실행 직전에 사용자 승인** — 스키마 v7(DB 칸 삭제), `runs/` 의 옛 모양 JSON 이관. 둘 다 백업을 먼저 뜬다. 스키마는 `connect()` 가 열 때 올리므로 예약 실행도 올린다 — 백업 → 승인 → 그 세션 안에서 검증까지
- 측정 원문(`poc/out/` · `runs/` · DB)은 건드리지 않는다. 문서에서 옮기는 수치는 옮겨 적기만 하고 고치지 않는다
- 테스트를 새로 쓸 때 — 주석 · docstring 없이 이름이 확인하는 계약을 말한다(전역 `~/.claude/rules/python-tests.md`)
- 전역 `~/.claude` 를 고치는 일은 13 의 남은 묶음에 없다 — 주석 · 문서 규칙은 2026-11-24 반영했다(「진행」 13-3)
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
7. 전역 규칙 — 2026-11-24 반영을 마쳤다. 주석은 전역 기본도 0 이고 주석을 쓰는 저장소는 저장소 쪽에 규칙을 둔다(팀 저장소 `ghg-apps` · `ghg-bats` 는 `ghg-team-plan` 의 `주석.md`). 위 5 · 6 의 일반 원칙은 전역 「문서」 절에 있다 — 이 저장소의 구체(BACKLOG · 색인 표 · DESIGN 통합)는 이 파일과 CLAUDE.md
8. 주석 — `src/` · `tests/` · `scripts/` 는 0 (2026-11-24, D146 — 테스트도 같이). 아래 「주석 방침」, CLAUDE.md 「코드 규칙」에 한 줄(전역 「주석」과 같고, 이 저장소만의 것 — 스키마 설명 모델 · 설정 파일 — 만 적음)

## 주석 방침 (13-3 에서 확정 — D146)

- **src · tests · scripts 는 주석 · docstring 0** — 남기는 것은 도구 지시(`# pyright:` 등)와 프로그램이 읽는 docstring 뿐: typer 명령(`--help` 문구), pydantic 모델 중 `--json-schema` 의 `description` 이 되는 것(`models.py` 의 `PostDraft` · `NumberReview` · `Decision` · `FinalDraft` — 글자를 바꾸면 AI 입력이 바뀐다)
- 가드 → 지우면 실패하는 테스트, 계약 → 이름 · 타입 · 테스트, 외부 시스템 사실 · 「왜」 → `docs/DESIGN.md`(13-5 · 13-6)
- 테스트는 이름이 확인하는 계약을 말한다(본문은 그대로). 설정 파일은 뜻 · 단위만. `{# #}` 머리 변수 목록은 템플릿 계약이라 둔다
- 지운 주석은 git 에 있다 — src 는 커밋 `8866103`, tests 는 커밋 `a780aea`(13-3b 를 시작한 커밋 — 픽스처 HTML 머리 주석 4줄 포함). 「도구」의 주석 뽑기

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

- [x] 이름만으로 무엇을 확인하는지 알 수 없는 테스트를 먼저 고친다 — 지우기 «전에» docstring 을 읽고 고정하는 계약을 이름으로 옮긴다. 22자 미만 3개(`test_plain_tags_pass` · `test_classify_entry` · `test_ending_classes`)는 반드시. 「왜」(외부 시스템 사실 · 정책 까닭)는 이름에 넣지 않는다 — 13-5 · 13-6 이 DESIGN 으로
  - 613개를 읽고 대상만 말하고 기대를 말하지 않는 26개를 고침(「진행」 메모). `test_scoring.py` 의 경우 설명 주석 6줄은 `ids=` 로(이 저장소의 경우 이름 관용)
- [x] `tests/` 의 docstring(700개 · 3,896줄) · 주석(104줄 — 「98줄」은 `grep "^\s*#"` 셈이라 문자열 안 CSS 줄이 섞이고 줄 끝 주석 9개가 빠진 값)을 지운다 — 「도구」의 주석 지우기. 도구 지시(`# pyright:` · `# noqa` · `# type:`)는 둔다(tests 에는 0개였다). 문자열 안(가짜 페이지)의 HTML · JS 주석도 — `grep -n "//\|<!--\|/\*" tests/*.py` 로 찾아 손으로(`test_publisher_stickers.py` JS 2줄. `test_images.py` 의 `<!-- 주석 -->` 은 「주석이 빠진다」를 보는 시험 입력이라 둠). `tests/fixtures/config.toml` 은 설정 파일이라 뜻 · 단위 주석을 둔다
- [x] 검증: 전체 검사(테스트 수 892 그대로) · AST 대조(「다름」은 이름을 바꾼 테스트 · 문자열 안 주석을 지운 파일만 — 따로 적는다) · tests 의 주석 · docstring 0(도구 지시 제외)

### 13-4 문서 A — 색인 · 규칙 · 안내 문서

- [x] `CLAUDE.md`
  - 머리말을 「문서 색인」 표로(13-6 전까지는 DECISIONS · EDITOR_NOTES · POC 행을 「13 정리에서 합치고/지운다」로 둔다 — 색인 테스트 ① 이 `docs/*.md` 전부를 요구해 POC 행도 둠)
  - 「세션 시작할 때」 → `docs/BACKLOG.md` → (있으면) 진행 중인 단계 프롬프트 → DESIGN 의 해당 절
  - 「전역 규칙과 다르게 하는 것」 — DECISIONS 행(폐기 줄 유지)을 지우고, 진행 상태 행(D91 · ROADMAP)은 「BACKLOG(해결되면 지운다) · 단계 프롬프트」로, 「근거는 GLOBAL_INVENTORY 의 결정 칸」은 지운다(근거는 13-6 에서 DESIGN 「범위 · 원칙」으로)
  - 「사용 한도와 계정」 — 규칙(AI 가 잰다 · 사람에게 묻지 않는다 · 계정을 스스로 고른다)만 남기고 동작 설명은 DESIGN §4.6 을 가리킨다
  - 「단계를 마칠 때」 — ROADMAP · POC · DECISIONS 줄을 「BACKLOG 에서 해결한 항목 지우기 · DESIGN 의 그 장치와 「왜」 고치기」로
  - 주석 방침 — 13-3 에서 「코드 규칙」에 한 줄로 넣었다(D146). 이 묶음에서는 손대지 않는다(D번호는 13-6)
- [x] `docs/BACKLOG.md` 새로 — 머리말에 「해결되면 지운다 — 쌓지 않는다」. ROADMAP 의 「운영 중 남은 일」(때가 되면 알릴 것 포함)과 「지금 하는 일: `prompts/claude-code/13-cleanup.md`」. 「08 이후 시험 임시저장 글 지우기」가 끝났는지 사용자에게 묻고, 남았으면 남은 일로. 설정 값(계정 순서 등)은 키 이름으로. P · D번호 근거는 13-6 에서 정리하므로 이 단계에서는 그대로 옮긴다
  - 「예약 실행」 상태 줄은 할 일이 아니라 「계정 고르기 확인」 항목에 키 이름으로 녹임. 「수동 테스트」 줄은 규칙(저장되는 실행은 직전에 사람 확인)만 CLAUDE.md 「사용 한도와 계정」으로, 나머지(명령 · D129 · P20 의 「1 USD 당 사용률 오름이 달랐다」)는 이미 COMMANDS · CLAUDE.md · POC 에 있어 지움. 08 시험 글은 답을 못 받아 「남았는지 확인 → 남았으면 사람이 지운다」로 남은 일에 둠
- [x] `docs/ROADMAP.md` 지움 · `docs/GLOBAL_INVENTORY.md` 지움 — 지우기 전에 남길 근거가 있는지 본다(GLOBAL_INVENTORY 의 결정 근거는 13-6 「범위 · 원칙」 후보로 이 파일 「대응표」 아래에 메모). 두 문서를 가리키는 곳을 모두 고친다(README · DESIGN §4.4 · DECISIONS)
  - DESIGN §4.4 는 참조만 고침(절은 13-5 가 통째로 지운다). DECISIONS D111 · D93, POC 의 GLOBAL_INVENTORY 괄호 2곳도
- [x] `README.md` — 소개 몇 줄 + 「문서 목록은 `CLAUDE.md` 의 문서 색인」. 문서 표는 지운다
- [x] `docs/SETUP.md` — 「필요 단계」 열 · §6 ego lite · 「10 단계 이후」 같은 단계 문장, D번호. 오류 문구가 가리키는 절 번호(§2 · §3 · §7 ~ 9 · §10 · 「설정 파일과 .env」)는 바꾸지 않는다 — 바꾸면 src 의 오류 문구 16곳을 함께 고친다
  - 빈 §6 자리에 맨 끝의 「설정 파일과 .env」를 옮김(제목 그대로 — 오류 문구는 이름으로 가리킨다). D번호는 출처만 가리키던 8개를 지우고 **D75 는 둠** — 「그래도 쓰는 이유는 D75」는 「왜」를 가리키는 줄이라 13-6 이 DESIGN 의 그 자리로 바꿔 단다
- [x] `docs/GLOSSARY.md` — 설정 값(「운영 3」 · 「지금은 smy375」), D · P번호
  - 「smy375 말투로 다시 쓴 글」은 말하는 법의 예시라 둠
- [x] **`tests/test_docs.py` 새로** — ① CLAUDE.md 색인의 `docs/*.md` 와 실제 `docs/*.md` 가 서로 빠짐없이 같다 ② 색인 · 문서가 가리키는 저장소 경로가 있다 ③ src 오류 문구가 가리키는 `docs/SETUP.md §N` 이 있다. 13-6 에서 ④ D · P번호가 저장소에 없다 · DESIGN § 참조가 살아 있다를 더한다
  - ② 는 CLAUDE.md · README · `docs/*.md` 를 문서마다(parametrize), 경로 앞부분에 `prompts/` 도 본다(BACKLOG 「지금 하는 일」). ③ 은 src · scripts · 문서의 「§N」 · 「§N ~ M」 · 「절 이름」. ② 를 통과시키려고 DESIGN 의 짧은 경로 4곳(`agent/calls.py` 등 → `src/blog_auto/agent/…`) · §4.1 예시의 `prompts/system.md` → `agent/prompts/system.md`, DECISIONS D123 의 `config/config.example.toml` → `config.example.toml`(사용자 결정 — 13-5 의 일을 당김)
- [x] 검증: 전체 검사(새 테스트 포함) + 지운 문서 이름이 남은 곳 0

### 13-5 문서 B — 설계 통합 ① (DESIGN 골격 + DECISIONS 앞 절)

- [ ] 시작할 때 `docs/DECISIONS.md` 의 줄 ID 를 모두 뽑아 이 파일 「대응표」에 붙인다(「도구」의 대응표 점검)
- [ ] `docs/DESIGN.md` 새 골격 — ① 범위 · 원칙 ② 전체 흐름 ③ 에이전트 실행과 격리 · 계정 고르기 ④ 수집 ⑤ 작성 · 검사 ⑥ 이미지 · 조립 ⑦ 임시저장(네이버 에디터 사실 포함) ⑧ 알림 · 실행 · 예약 ⑨ 데이터 ⑩ 실패 처리 ⑪ 안전 · 보안. 장치마다 «어떻게» 요점 + 「왜」 한 줄
  - 남길 것: 모듈 사이 흐름 · 외부 시스템 사실 · 안전 장치 · 데이터 칸의 뜻 · 코드만 봐서는 모르는 계약(지금 §8 의 모양)
  - 값은 키 이름만(「(운영 3)」 · 「(운영 2)」 등)
  - 코드에서 나오는 것은 가리키기만: 저장소 트리는 최상위 폴더의 역할만, 환경변수 표 → `src/blog_auto/agent/invoke.py` `FIXED_ENV` · `build_env`, 실패 패턴 문자열 → `src/blog_auto/agent/failures.py`, CLI 표 → `--help` · COMMANDS
  - 낡은 문장: §2 그림의 「실패 시 1회 재작성」, §7.8 「모니터링 경고 — 11」 · §7.9 5번 「실효 편수는 11」, §3 · §4.4 의 `agent/.claude/` · 저장소 `.claude/`(둘 다 없음 — §4.4 는 통째로), §11 「PoC 로 정할 것」과 머리말의 `(PoC)` 규칙, 「07 에서 더함」 · 「10b 수동 실행의 저장 화면으로 본다」 같은 단계 문장
  - `agent/pool.py` 처럼 쓴 경로는 저장소의 `agent/` 폴더(프롬프트)와 헷갈린다 — `src/blog_auto/agent/…` 로 (지금 있던 4곳은 13-4 에서 고침 — 새로 쓰는 경로는 `tests/test_docs.py` ② 가 막는다)
  - 외부 시스템 사실(claude CLI · 크롬 · 외부 API 응답 모양)은 13-3 이 src 주석에서 지웠다 — 「도구」의 주석 뽑기로 `8866103` 의 src 주석과 `a780aea` 의 tests docstring · 주석을 보고 그 절에 한 줄씩(이미 있으면 건너뜀). 네이버 에디터 사실은 13-6 ⑦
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
  - `8866103` 의 `publisher/` · `style/` 주석과 `a780aea` 의 `tests/test_guard.py` · `tests/test_publisher_*.py` docstring · 주석에 있던 에디터 사실도 함께(「도구」의 주석 뽑기) — 고정하는 테스트가 있는지도 13-5 와 같이 본다
- [ ] `docs/POC.md` — DESIGN 의 「왜」 · BACKLOG 가 기대던 수치 중 지금도 필요한 것을 옮겼는지 본다
- [ ] 「대응표」가 다 찼는지 확인 → 사용자에게 「지움」으로 적은 결정 목록을 보이고 확인 → `docs/DECISIONS.md` · `docs/POC.md` · `docs/EDITOR_NOTES.md` 지움
- [ ] 남은 D · P번호를 걷어 낸다 — CLAUDE.md · GLOSSARY · BACKLOG · SETUP · COMMANDS · README · `agent/` · `style_packs/`
  - SETUP 의 「이 저장소가 그래도 쓰는 이유는 D75」는 DESIGN 에서 그 「왜」가 간 자리로 바꿔 단다(13-4 에서 남김)
  - `src/blog_auto/models.py` 스키마 설명 docstring 의 D23 · D136(`PostDraft` · `Decision` · `FinalDraft`)은 `--json-schema` 로 AI 에게 간다 — 지우면 AI 입력이 바뀌므로 사용자에게 묻는다
- [ ] CLAUDE.md 색인에서 DECISIONS · EDITOR_NOTES · POC 행을 지운다, `tests/test_docs.py` 에 ④ 를 더한다
- [ ] 검증: 전체 검사 + 「도구」의 참조 점검 0

### 마무리

- [ ] 13-1 의 새 결정이 DESIGN 의 그 장치 옆 「왜」로 들어갔는지 본다
- [x] **주석 규칙** — 2026-11-24 13-3 세션에서 반영(사용자 요청). 같은 때 절대 규칙 「전역 `~/.claude` 를 수정하지 않는다」를 지웠다(D147). 저장소 쪽 먼저: `ghg-docs/_스킬/ghg-team-plan/주석.md` 새로 · 그 `SKILL.md` 「3. 구현」 · 「파일」 · `사용자_코드리뷰.md` 가 가리킴 → `ghg-apps` · `ghg-bats` 의 `CLAUDE.local.md` 한 줄(+ `ghg-apps` 엔드포인트 절 참조) → 전역 `~/.claude/CLAUDE.md` 「주석 — 코드에는 두지 않는다」 · `~/.claude/rules/python-tests.md` 「이름이 계약을 말한다」. 이 저장소 CLAUDE.md 는 「전역 규칙과 다르게 하는 것」의 주석 행을 지우고 「코드 규칙」에 한 줄
  - [ ] 남은 확인(사용자) — `ghg-apps` 에서 새 세션을 열어 `CLAUDE.local.md` 의 「이 저장소 소스는 주석을 쓴다」 줄이 실리는지
- [x] **전역 문서 규칙** — 2026-11-24 13-3 세션에서 반영(사용자 요청). 전역 「문서」 절에 「한 사실은 문서 사이에서도 한 곳에」 · 「저장소 문서는 저절로 실리는 문서의 색인에」, 임시 문서 예시에 「PoC 결과 · 단계 진행표」
- [ ] `docs/BACKLOG.md` 「지금 하는 일」 줄을 지운다
- [ ] **이 파일을 지운다** — 남길 근거는 그 전에 영구 문서로 옮겼는지 본다(「이 파일을 지금 지워도 잃는 것이 없는가」)
- [ ] 전체 검사 · 커밋 메시지 후보

## 진행

상태: ⬜ 대기 · 🟨 진행 중 · ✅ 완료

| 묶음 | 상태 | 날짜 | 메모 (멈춘 자리 · 커밋 여부) |
| --- | --- | --- | --- |
| 13-1 버그 · 데드코드 · 결정 반영 | ✅ | 2026-11-24 | 커밋 `ad03209`. 결정 D142 ~ D145. 데이터: 스키마 v7 적용(백업 `data/backups/blog-20261124-173021.db`), `runs/` 35개 이관(원본 `data/backups/runs-old-packages-20261124.tar.gz`) — 70 / 70 읽힘. 알림 줄은 원고가 남으면 `--keep-draft`, 「저장됐을 수 있음」은 글 수 +1 을 본 뒤의 실패 모두, 기록은 그대로(FAILED · SAVE_FAILED). `style/stickers.py` `_wait` 는 테스트하려고 `wait_for_panel` 로 공개. 발견(목록 밖 · 손대지 않음): `collector/naver_search.py` `NewsItem.raw` 도 읽는 곳 0 |
| 13-2 구조 | ✅ | 2026-11-24 | 세션 끝에 커밋 전(staged) — 다음 세션은 커밋됐는지 먼저 본다(「이어 받는 법」 2). 순환 0(점검 스크립트), 테스트 단언 변경 0줄, `gate.json` 은 C 전후 64개 같음(`variation` 제외 — 시드 없는 테스트). 계획과 달라진 곳: 스티커 매핑은 `style/packs.py` 가 publisher ↔ style 순환을 새로 만들어 최상위 `style_packs.py` 로, `writer/command.py` `_write` 는 합치면 안의 `return` 이 「다 쓴 뒤 임시저장」을 건너뛰어 인자를 keyword-only 로만. 정한 것(사용자 추천대로): `gate.json` 모양 그대로 · JSON 쓰기는 3벌만 · 키 파일 검사는 상수만 · `OTHER_RETRY_WAIT_SECONDS` 그대로. 발견(손대지 않음): `publisher/editor.py` `_normalize` 가 `str(값)` 이라 페이지 값이 null 이면 「None」과 대조됨(대조가 달라 멈추는 안전한 쪽) |
| 13-3 주석 · docstring 근거 표기 | ✅ | 2026-11-24 | 커밋 `1bec78a`. 그 뒤 같은 세션에서 주석 · 문서 규칙을 전역 · ghg 쪽에 반영하고 절대 규칙 「전역 `~/.claude` 를 수정하지 않는다」를 지움(D147, 「마무리」의 두 항목) — 원본 백업은 그 세션 스크래치패드(재부팅 시 사라짐), `ghg-docs` 는 git 으로 diff 를 본다. CLAUDE.md 「코드 규칙」 주석 줄 · DECISIONS D146 · SETUP 109줄(콘솔 한도) · ROADMAP 13 줄도 고침. 계획과 달라진 곳: 근거 표기만이 아니라 src 주석 · docstring 을 모두 지움(사용자 결정, D146). 정한 것(추천대로): tests 의 문서 참조도 지움 · `profile.json` 한 줄 손으로 · `write.md` 「2 ~ 4줄」 그대로. 발견: pydantic 모델 docstring 이 `--json-schema` 의 `description` 이 되어 AI 에게 간다 — 그 4개는 글자를 그대로 둠(13-6 에서 D번호를 물음) |
| 13-3b 테스트 주석 0 | ✅ | 2026-11-24 | 커밋 `782569e`. 시작 커밋 `a780aea`(지운 tests docstring · 주석의 출처 — 주석 뽑기 804줄). 전체 검사 892 통과 · AST 대조 같음 37 / 다름 18(이름을 바꾼 17 파일 + `test_publisher_stickers.py` JS 주석) — 새 이름을 옛 이름으로 되돌리고 `ids=` · JS 주석 줄을 빼면 차이 0 · tests 주석 · docstring · 근거 표기 0. 바꾼 이름 26: 반드시 3(`test_tags_without_spaces_or_hash_pass` · `test_entry_is_unknown_unless_login_host_or_own_editor_with_title` · `test_endings_are_classified_ignoring_trailing_laughs_and_tildes`) + 기대를 말하지 않던 23(cli 2 · collector_clients 3 · doctor · failures(DESIGN §9 를 가리키던 이름) · gates_research · gates_similarity · gates_structure · gates_svg · images · notify · notify_message 2 · publisher_editor 2 · publisher_plan · scoring · style_analyze 2 · style_extract 2). 정한 것(추천대로): 26개 전부 · `test_scoring.py` 경우 설명은 `ids=` · 픽스처 HTML 머리 주석 4줄(`poc/out` 경로 · POC P13 출처) 지움 — 13-6 에서 POC 를 지우면 죽는 참조이고 「문서 참조 점검」은 `tests/fixtures` 를 보지 않는다. 보류(이름이 무엇을 재는지는 말함): `test_caption_table_link_and_sticker` · `test_sticker_counts_positions_and_identity` · `test_font_facts_are_read` · `test_blank_line_between_blocks` |
| 13-4 문서 A — 색인 · 규칙 · 안내 | ✅ | 2026-11-24 | 세션 끝에 커밋 전. 전체 검사 904 통과(새 `test_docs` 12 — ② 가 문서마다 돈다) · 문서 참조 점검 0 · 지운 문서 이름은 이 파일에만. `test_docs` 변형 확인: 색인 밖 문서 · 색인만 있는 행 · 없는 경로 · 절 번호 · 절 이름을 깨면 실패, 「### 8.」 번호만 지우면 통과(「## 7~9.」 가 남아 「§7 ~ 9」가 가리키는 절이 그대로 — 등가 변형). 정한 것(추천대로): 할 일이 아닌 두 줄 정리(13-4 체크 아래) · SETUP §6 자리에 「설정 파일과 .env」 · ② 에 걸리던 5곳을 지금 고침. 묻고 답을 못 받은 것: 08 시험 글을 지웠는지 — BACKLOG 「남은 일」에 둠. 발견(손대지 않음): `doctor.py` 의 「파일 없음 — 비밀값이 필요한 단계 전에 만든다」 — 단계 말이 남은 src 문구 |
| 13-5 문서 B — 설계 통합 ① | ⬜ | | |
| 13-6 문서 C — 설계 통합 ② · 옛 문서 지움 | ⬜ | | |
| 마무리 | ⬜ | | |

## 대응표 (13-5 · 13-6 이 채운다)

DECISIONS 의 결정 하나하나가 어디로 갔는지 — 「DESIGN ⑤ 작성 · 검사」 · 「CLAUDE.md 스택」 · 「지움: 까닭」. 13-5 시작 때 줄 ID 를 모두 붙인다. 다 차기 전에는 DECISIONS 를 지우지 않는다.

| ID | 결정 (한 줄) | 간 자리 |
| --- | --- | --- |

### GLOBAL_INVENTORY 에서 옮겨 둔 근거 — 13-6 「범위 · 원칙」 후보

13-4 에서 `docs/GLOBAL_INVENTORY.md` 를 지웠다(원문은 `git show 782569e:docs/GLOBAL_INVENTORY.md`). CLAUDE.md 「전역 규칙과 다르게 하는 것」 행과 전역 항목 결정의 「왜」 — 이미 다른 문서에 있는 것은 그 자리를 적었다.

- 계획서 선행 → 대화로 계획: 계획서 파일을 두면 단계 프롬프트와 두 벌이 되고, `docs/plans/` 가 생기면 전역 계획서 훅 3개가 켜진다 (D93 에도)
- 공통 스택 → uv · ruff: D10 · D11
- 공개 저장소 → 비공개: D12. 회사 정보 · 자격증명을 커밋하지 않는 것은 같다
- 전역 설정을 저장소로 나르지 않는다 → 필요한 것만 복사: 목적은 다르지만(다른 PC 이전 / 이 저장소의 재현성) 회사 정보가 저장소로 들어갈 위험은 같아 회사 업무용 항목(`ghg` · `bo` · `kubectl` · `atlassian` 계열)은 뺀다 (D22)
- `/settings-merge` → 사용자가 직접 부를 때만: 근거였던 절대 규칙 「전역 `~/.claude` 를 수정하지 않는다」가 D147 로 지워졌다 — 13-6 에서 이 행을 둘지 묻는다
- `block-bo-secret.py` → 환경변수 화이트리스트는 테스트로 확인: `[실측] 2026-11-17` 그 변수 이름이 든 셸 명령이 막혔다. `uv run pytest` 명령 글자에는 그 이름이 없다
- 훅을 저장소로 옮기지 않는다: 파이프라인이 저장소 설정을 읽게 되면 00:30 실행의 `claude -p` 호출마다 알림 훅이 뜬다. `[실측] 2026-11-17` P1 — 파이프라인(`cwd=agent/`)은 루트 `.claude/settings.json` 은 읽지 않지만 `.claude/settings.local.json` 은 읽는다 → `--setting-sources user,project` (D28, DESIGN §4.1 에 플래그만 있음)
- 파이프라인에 전역 · 저장소 `CLAUDE.md` 가 실린다: 「Claude Code loads `CLAUDE.md` and `CLAUDE.local.md` from your current working directory and every directory above it」(code.claude.com/docs/en/memory) — `[실측] 2026-11-17` P1 에서 실렸고 `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` 로 막았다 (D28)
- 웹 조사 규율은 스킬이 아니라 `agent/prompts/research.md` 에 녹인다: 리서치 단계에는 Skill 도구가 없다 — `[실측] 2026-11-17` P1 의 init 도구는 `StructuredOutput` · `WebFetch` · `WebSearch` 뿐
- 비율 이름: 전역 파이썬 규칙에서 `_ratio` · `_rate` 는 0 ~ 1 이라, 1 을 넘는 값은 다른 이름을 쓴다(설정 `volume_per_doc_cap` · `trend_multiple_cap`)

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

주석 뽑기 (13-5 · 13-6 — 지운 주석 · docstring 을 그 커밋에서 파일마다 줄 번호와 함께. src 는 `REV=8866103 ROOT=src/`, tests 는 `REV=a780aea ROOT=tests/`. 픽스처 HTML 머리 주석은 `git show a780aea:tests/fixtures/<경로> | sed -n 2p`):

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

문서 참조 점검 (13-4 ~ 13-6 — 없는 경로 · D번호 · DESIGN § 참조, POC 를 지운 뒤에는 P번호도 문제로 센다. 13-4 를 마친 기준선: 0 — 짧은 경로 표기는 13-4 에서 고쳤고 GLOBAL_INVENTORY 를 지웠다. 문서의 경로는 `tests/test_docs.py` ② 도 본다. DECISIONS 를 지운 뒤에는 남은 D번호가 모두 문제로 나온다):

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
