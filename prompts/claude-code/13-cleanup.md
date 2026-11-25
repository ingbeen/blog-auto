# 13 — 정리: 버그 · 데드코드 · 구조 · 주석 · 문서 경량화 (여러 세션)

이 파일 경로만 받아도 이어서 할 수 있게 쓴 인계 문서다. 모든 묶음이 끝나면 이 파일을 지운다(「마무리」).

## 이어 받는 법

1. 읽는다 — `CLAUDE.md`, 이 파일 전체, 고를 묶음이 가리키는 문서 절
2. `git status` · `git log --oneline -8` — 앞 세션의 변경이 커밋됐는지 본다. 커밋 안 된 변경이 있으면 무엇인지 사용자에게 먼저 묻는다(커밋은 사람이 한다)
3. 아래 「진행」 표에서 첫 ⬜ · 🟨 묶음을 고른다 — 한 세션에 한 묶음. 넘치면 묶음 안에서 끊고 「진행」 메모에 멈춘 자리를 적는다
4. 그 묶음의 계획을 대화로 내 승인받는다(CLAUDE.md 「계획 → 승인 → 구현 → 테스트 → 문서 갱신」) → 구현 → `scripts/check.sh` → 이 파일의 체크 · 「진행」 표를 고친다 → 커밋 메시지 후보를 낸다
5. 셈 · 기준선은 「도구」로 다시 잰다(13-6b 를 마친 뒤 문서 참조 점검 0 · 전체 검사 924). src · tests 에는 주석이 없다(13-3 · 13-3b · 「주석 방침」) — 고친 코드 · 새 테스트에도 달지 않는다
6. **남은 묶음은 「마무리」 하나다**(2026-11-25 기준) — 그 절의 「정할 것」을 한 라운드로 묻고 시작한다

## 지킬 것

- **예약 실행이 매일 00:30 작업 트리의 코드로 돈다** (launchd 가 저장소의 `.venv/bin/blog` 를 부른다). 세션을 끝낼 때는 언제나 전체 검사가 통과한 상태로 둔다 — 반쯤 고친 채 두지 않는다
- 13-2 ~ 13-6 은 **동작을 바꾸지 않는 정리**다. 동작이 바뀌는 것은 13-1 의 항목과, 13-6a 에서 찾아 고친 저장 확인 버그(따옴표가 든 제목 — 2026-11-25 사용자 결정)뿐이다
- **데이터 변경은 실행 직전에 사용자 승인** — 스키마 v7(DB 칸 삭제), `runs/` 의 옛 모양 JSON 이관. 둘 다 백업을 먼저 뜬다. 스키마는 `connect()` 가 열 때 올리므로 예약 실행도 올린다 — 백업 → 승인 → 그 세션 안에서 검증까지
- 측정 원문(`runs/` · DB)은 건드리지 않는다. 문서에서 옮기는 수치는 옮겨 적기만 하고 고치지 않는다. `poc/out/` 는 13-6b 에서 사용자 결정으로 지웠다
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

### 13-5a 문서 B — 설계 통합 ① (DESIGN 골격 + DECISIONS 앞 일곱 묶음)

- [x] 시작할 때 `docs/DECISIONS.md` 의 줄 ID 를 모두 뽑아 이 파일 「대응표」에 붙인다(「도구」의 대응표 점검) — 138줄
- [x] `docs/DESIGN.md` 새 골격 — ① 범위 · 원칙 ② 전체 흐름 ③ 에이전트 실행과 격리 · 계정 고르기 ④ 수집 ⑤ 작성 · 검사 ⑥ 이미지 · 조립 ⑦ 임시저장(네이버 에디터 사실 포함) ⑧ 알림 · 실행 · 예약 ⑨ 데이터 ⑩ 실패 처리 ⑪ 안전 · 보안. 장치마다 «어떻게» 요점 + 「왜」 한 줄
  - 남길 것: 모듈 사이 흐름 · 외부 시스템 사실 · 안전 장치 · 데이터 칸의 뜻 · 코드만 봐서는 모르는 계약(§9.4)
  - 값은 키 이름만(「(운영 3)」 · 「(운영 2)」 등)
  - 코드에서 나오는 것은 가리키기만: 저장소 트리는 최상위 폴더의 역할만(src 모듈의 역할은 각 절 제목 옆으로), 환경변수 표 → `src/blog_auto/agent/invoke.py` `FIXED_ENV` · `build_env`, 실패 패턴 문자열 → `src/blog_auto/agent/failures.py`, CLI 표 → `--help` · COMMANDS(`--help` 에 없는 계약만 §8.3)
  - 낡은 문장: §2 그림의 「실패 시 1회 재작성」, 「모니터링 경고 — 11」 · 「실효 편수는 11」, `agent/.claude/` · 저장소 `.claude/`(§4.4 는 통째로), §11 「PoC 로 정할 것」과 머리말의 `(PoC)` 규칙, 「07 에서 더함」 · 「10b 수동 실행의 저장 화면으로 본다」 같은 단계 문장, 표의 「만든 단계」 칸, `templates/` 의 「표」
  - `agent/pool.py` 처럼 쓴 경로는 `src/blog_auto/agent/…` 로 (13-4 에서 고침 — 새로 쓰는 경로는 `tests/test_docs.py` ② 가 막는다)
- [x] ① ~ ⑥ 절에 DECISIONS 의 해당 결정을 흡수하고 「대응표」에 자리를 적는다 — 「목적과 범위」 · 「기술 스택과 환경」 · 「에이전트」 · 「글 품질」 · 「이미지」 · 「말투」 · 「트렌드」 묶음 80줄
  - 지금 유효한 결정만. 지금과 맞지 않는 줄을 그대로 옮기지 않는다: D36(should_fix 를 알림 · 미리보기에) · D38(넘긴 숫자가 미리보기 · 알림에) · D56(미리보기) · D34 「07 단계에서」 · D37 「07 · 08 에서 정한다」 · D41 「08 에서 구현한다」. D84(D85 언급)는 운영 묶음이라 13-6
  - 「왜」는 「되돌리면 무엇이 깨지나」가 보이게 한 줄 — 지금 설계를 지키는 데 필요한 수치 하나는 `[실측]` 날짜와. 출처는 「(YYYY-MM-DD 확정)」 — 이유 칸의 결정 날짜, 없으면 그 줄이 처음 들어온 커밋 날짜. D · P번호는 쓰지 않는다
  - 스택처럼 CLAUDE.md 에 이미 있는 것은 CLAUDE.md 하나로 — D18 · D19 의 「왜」를 CLAUDE.md 스택에, D10 의 「3.12 보안 지원 2028-10 까지」는 BACKLOG 「때가 되면 알릴 것」
  - 글 품질 · 이미지 · 말투 묶음 중 에디터에서 하는 것(D100 · D117 · D57 · D41 토글 · D125 붙여넣기)은 ⑦ §7.2 에 「왜」로 넣었다 — 13-6 이 EDITOR_NOTES 를 합칠 때 그 줄을 지키며 합친다
- [x] 검증: 전체 검사 + 「대응표」의 ① ~ ⑥ 묶음 칸이 다 찼다

### 13-5b 문서 B — 지운 주석의 외부 사실 (13-5 에서 나눔)

시작 전: 13-5a 가 커밋됐는지 본다(`e9f0439`). 이 묶음은 DESIGN 의 절에 줄을 «더하기만» 한다 — 골격 · 배치는 13-5a 그대로 두고, 결정 흡수는 13-6

- [x] 외부 시스템 사실(claude CLI · 크롬 · 외부 API 응답 모양)은 13-3 이 src 주석에서 지웠다 — 「도구」의 주석 뽑기로 `8866103` 의 src 주석(1,166줄)과 `a780aea` 의 tests docstring · 주석(4,055줄)을 보고 ③ ~ ⑥ · ⑧ ~ ⑪ 의 그 절에 한 줄씩(이미 있으면 건너뜀). 네이버 에디터 사실(⑦)은 13-6
  - 뽑은 결과는 크다(src 약 102KB · tests 약 208KB) — 스크래치패드에 파일로 받아 나눠 읽는다. 한 번에 출력하지 않는다
  - tests 는 테스트 함수 docstring 이 대부분 동작 설명이라, 모듈 docstring · 주석 · 「실측 · 공식 · 녹화 · 문서 · macOS · Playwright · CLI · launchd」가 든 줄을 먼저 본다
  - 넣을 자리: claude CLI → §3.1 ~ §3.5, 외부 API(검색광고 · 데이터랩 · 검색 · ECOS) → §4, kiwi · 남의 블로그 글 화면 → §5.1 ~ §5.3, 크롬 렌더 · matplotlib · 폰트 → §6.1, 텔레그램 · launchd → §8.1 · §8.4, SQLite · pydantic-settings → §9, 마스킹 → §11
  - 줄의 꼴은 13-5a 가 정한 DESIGN 머리말대로 — 사실 뒤에 출처(공식 문서 이름 · 녹화 응답 · `[실측] 날짜`). 주석에 날짜가 없으면 `git log -S '<주석 글자>' --format=%ad --date=short` 로 그 주석이 들어온 커밋 날짜. D · P번호는 쓰지 않는다
- [x] 그 사실마다 그 동작을 고정하는 테스트가 있는지 본다 — 주석이 없어진 «이상해 보이는 코드»를 다음 사람이 「단순화」해 깨뜨리지 않게 막는 것은 이제 테스트뿐이다. 없는 것은 목록으로 사용자에게 보이고, 테스트를 더할지 묻는다. 13-3 표본 6개 중 없음 2: `browser/chrome.py` 가 자동화 옵션(`--enable-automation`)을 붙이지 않음(→ 13-5b 에서 확인하니 있음: `test_debug_command_is_plain_chrome_with_port` 가 실행 인자를 정확히 네 칸으로 고정), `publisher/editor.py` 가 스티커를 넣은 뒤 2초 쉼(에디터 — 13-6)
  - 목록은 「사실 · 넣은 DESIGN 절 · 고정하는 테스트 이름(없으면 「없음」)」 표로 대화에 보인다. 테스트를 더하는 것은 소스 변경이라 계획 → 승인 뒤에 — 더하면 변형 확인(코드를 일부러 깨서 그 테스트가 실패하는지)까지
- [x] 검증: 전체 검사 + 문서 참조 점검 0 + `git diff docs/DESIGN.md` 가 더한 줄뿐인지(지운 줄 0)

### 13-6a 문서 C — 설계 통합 ② ⑦ 임시저장 · EDITOR_NOTES (13-6 에서 나눔)

13-6 을 둘로 나눴다(2026-11-25 사용자 결정 — 읽을 양이 13-5a 와 13-5b 를 합친 것보다 커서). 에디터 사실은 새 §7.5 에 모은다(다시 잴 곳이 한 곳 · §7.1 ~ §7.4 번호 그대로), EDITOR_NOTES 는 13-6a 끝에 지운다(두 벌이 남지 않게)

- [x] ⑦ 절에 DECISIONS 「임시저장」 18줄을 흡수하고 「대응표」에 자리를 적는다 — §7 밖(§5 · §8 · §9 · §10 · CLAUDE.md 절대 규칙 · BACKLOG)에서 그 결정을 가리키던 자리도 「왜」나 §7 참조로
- [x] §7 안의 D · P번호를 「(날짜 확정)」 · `[실측] 날짜` 로
- [x] `docs/EDITOR_NOTES.md` → 새 §7.5 「네이버 에디터 사실」
  - 옮길 것: 지금도 참인 이름표 · 셀렉터 · 입력 방식 · 동작 특이점(§3 ~ §7 의 사실)
  - 버릴 것: PoC 경위(머리말의 `poc/` 문장 · §7 의 05 E2E 세부 · §8 PoC 대기 값 표 · §9 PoC 확인 절차), 운영과 다른 문장(§9-3 「불러와 다시 대조」 — 운영은 하지 않음, §1 「이동 1회 재시도를 검토」 — 이미 함), 끝난 미확인(§10 의 태그 · 인용구 모양)
  - DESIGN §7(§7.1 ~ §7.4)과 겹치는 사실은 하나로
  - `8866103` 의 `publisher/` · `style/` 주석과 `a780aea` 의 `tests/test_guard.py` · `tests/test_publisher_*.py` docstring · 주석에 있던 에디터 사실도 함께(「도구」의 주석 뽑기)
- [x] 그 사실마다 고정하는 테스트가 있는지 본다 — 없는 것은 표로 보이고 더할지 묻는다(13-5b 와 같이). 더하면 변형 확인까지
  - 더함(사용자, 추천대로 E1 ~ E5): 「저장」 뒤 글쓰기 화면이 아니면 멈춤 · 목록 항목은 누른 분 · 다음 분만 · 붙여넣기를 에디터가 받지 않으면 멈춤 · 표 칸마다 테두리. 테스트하려고 `publisher/save.py` 의 `_check_still_writing` · `_entry_near` · `_entries` 를 `check_still_writing` · `entry_near` · `list_entries` 로, `Editor._check_paste` 를 모듈 함수 `check_paste` 로 공개(이름만 — 13-1 의 `wait_for_panel` 과 같은 관용)
  - E3(목록 항목의 이스케이프)을 쓰다 버그를 찾아 고침(사용자 결정 — 13-6a 의 «동작 그대로»의 예외 하나): 재현 테스트 `test_title_with_quotes_or_backslashes_is_confirmed_in_the_draft_list` 로 실패를 본 뒤 `list_entries` 가 스냅숏의 이스케이프를 풀어 돌려준다(`SNAPSHOT_ESCAPE`). DESIGN §7.5 이름표 표에 그 사실
- [x] `docs/EDITOR_NOTES.md` 지움 — CLAUDE.md 색인 행, 가리키던 곳(`style_packs/_template/README.md` · DESIGN §7.2 · POC 한 줄)을 §7.5 로
- [x] 검증: 전체 검사 + 문서 참조 점검 0 + 대응표 「임시저장」 18칸 + EDITOR_NOTES 줄마다 간 자리 + §7 의 D · P번호 0

### 13-6b 문서 C — 설계 통합 ③ ⑧ ~ ⑪ · 옛 문서 지움

- [x] ⑧ ~ ⑪ 절에 DECISIONS 의 「운영」 · 「개발 방식」 묶음을 흡수하고 「대응표」에 자리를 적는다 — 개발 방식(D90 ~ D94 · D98 · D106 · D123 등) 중 지금도 유효한 것은 CLAUDE.md 로, 끝난 단계에 관한 것은 버린다
- [x] `docs/POC.md` — DESIGN 의 「왜」 · BACKLOG 가 기대던 수치 중 지금도 필요한 것을 옮겼는지 본다
- [x] 「대응표」가 다 찼는지 확인 → 사용자에게 「지움」으로 적은 결정 목록을 보이고 확인 → `docs/DECISIONS.md` · `docs/POC.md` 지움
  - `poc/out/`(측정 원문 41MB · 584개, git 제외)도 지움 — 사용자 결정 2026-11-25 「어차피 다른 PC 에서 pull 받아도 참조 못한다」. 읽는 코드 · 테스트 0, 비밀값 꼴 0 을 확인한 뒤. CLAUDE.md 「문서 밖의 주인」 · DESIGN §2.1 · `.gitignore` 의 그 줄도 뺌
- [x] 남은 D · P번호를 걷어 낸다 — CLAUDE.md · GLOSSARY · BACKLOG · SETUP · COMMANDS · README · `agent/` · `style_packs/` (+ `.gitignore` 주석의 D123)
  - SETUP 의 「이 저장소가 그래도 쓰는 이유는 D75」는 13-5a 에서 `docs/DESIGN.md` §4 로 바꿨다
  - ① ~ ⑥ · ⑧ ~ ⑪ 에도 운영 · 개발 방식 묶음의 D번호가 남아 있다(D84 · D88 · D95 · D110 · D116 · D120 · D123 · D130 · D131 · D138 · D140 · D142 등) — 그 결정을 흡수할 때 그 자리에서 「왜」로 바꾼다. 임시저장 묶음의 D번호는 13-6a 에서 모두 바꿨다
  - `src/blog_auto/models.py` 스키마 설명 docstring 의 D23 · D136(`PostDraft` · `Decision` · `FinalDraft`)은 `--json-schema` 로 AI 에게 간다 — 지우면 AI 입력이 바뀌므로 사용자에게 묻는다
- [x] CLAUDE.md 색인에서 DECISIONS · POC 행을 지운다, `tests/test_docs.py` 에 ④ 를 더한다
  - ④ = `test_no_decision_or_poc_numbers_are_left_in_the_repo`(문서 · src · scripts · agent · style_packs · templates · tests · 설정 · `.gitignore`) · `test_design_sections_pointed_to_exist`(DESIGN 안의 § · 다른 문서의 `DESIGN §`). 인계 문서(`prompts/`)는 마무리에서 지우므로 뺐다
- [x] 검증: 전체 검사 + 「도구」의 참조 점검 0

### 마무리

시작 전: 13-6b 가 커밋됐는지 본다(13-6a 는 `ce582aa`). `docs/DECISIONS.md` · `docs/POC.md` · `poc/out/` 은 13-6b 에서 지웠다 — 결정 원문이 필요하면 `git show ce582aa:docs/DECISIONS.md`, 어디로 갔는지는 이 파일 「대응표」(이 파일을 지우면 git 이력에만 남는다)

이 묶음은 소스를 바꾸지 않는다 — 문서 · 인계 문서만. 아래 「정할 것」을 **한 라운드로** 묻고(질문 형식은 전역 「질문 형식 표준화」, 항목마다 추천), 답을 받은 뒤 옮기고 지운다

- [ ] 13-1 의 새 결정이 DESIGN 의 그 장치 옆 「왜」로 들어갔는지 본다 — 대응표상 D142 → §9.4 · D143 → §10 · D144 → §10 · D145 → 지움. DESIGN 에서 그 줄을 읽어 「왜」가 있는지만 확인(13-6a · 13-6b 에서 넣었다)
- [ ] **이 파일을 지우기 전에 옮길 것 — 정할 것(한 라운드)**
  1. 「진행」 메모의 «발견(손대지 않음)» 3개 — `collector/naver_search.py` `NewsItem.raw` 읽는 곳 0(13-1) · `publisher/editor.py` `_normalize` 가 `str(값)` 이라 페이지 값이 null 이면 「None」과 대조됨 — 대조가 달라 멈추는 안전한 쪽(13-2) · `doctor.py` 의 「파일 없음 — 비밀값이 필요한 단계 전에 만든다」에 단계 말이 남음(13-4). 선택지: BACKLOG 「남은 일」로 옮긴다 / 버린다(git 이력에만). 추천: 옮긴다 — 셋 다 고칠 거리이고 이 파일과 함께 사라지면 다시 찾을 길이 없다. 그 전에 지금 코드에 아직 그대로인지 `grep` 으로 다시 본다
  2. 13-3b 「보류」 테스트 이름 4개(`test_caption_table_link_and_sticker` · `test_sticker_counts_positions_and_identity` · `test_font_facts_are_read` · `test_blank_line_between_blocks` — 무엇을 재는지는 말하지만 기대를 말하지 않음). 선택지: BACKLOG 로 / 버린다. 추천: 버린다 — 13-3b 에서 보류로 정했고 동작 문제가 아니다
  3. 에이전트 셸 함정 「`VIRTUAL_ENV` 가 다른 프로젝트를 가리킬 수 있어 `uv run` · `scripts/check.sh` 는 `env -u VIRTUAL_ENV` 로 부른다」(아래 「도구」 절에만 있다). 선택지: CLAUDE.md 「명령어」에 한 줄 / `docs/COMMANDS.md` 「개발」에 / 버린다. 추천: CLAUDE.md 「명령어」 — 사람이 아니라 AI 세션의 함정이고 CLAUDE.md 만 세션에 저절로 실린다
  4. 전역 도구 함정 후보 — 「zsh 는 `set -- $변수` 가 낱말로 나뉘지 않는다 — 여러 값은 한 줄씩」(아래 「도구」 절). 이모지 훅 쪽은 전역 「막히면 우회하지 않는다」의 heredoc 문단이 이미 맡는다. 선택지: 전역 `~/.claude/CLAUDE.md` 「셸은 zsh 다」 절에 한 줄 / 버린다. 전역을 고치는 일이라 사용자가 정한다(CLAUDE.md 「전역 규칙과 다르게 하는 것」의 `/settings-merge` 행과 같은 까닭)
  5. `ghg-apps` 새 세션에서 `CLAUDE.local.md` 의 「이 저장소 소스는 주석을 쓴다」 줄이 실리는지(사용자 확인, 아래) — 했는지 묻고, 안 했으면 선택지: BACKLOG 「남은 일」에 「사람이 확인」으로 / 버린다. 추천: 했는지 먼저 묻는다
  - 버려도 되는 것(묻지 않음 — 보고에만): 「정한 것」 · 「주석 방침」(CLAUDE.md · DESIGN 에 있음), GLOBAL_INVENTORY 메모(13-6b 에서 모두 자리를 찾음), 「도구」의 스크립트(한 번 쓰고 버리는 것 — git 이력), 「대응표」(git 이력), 13-5b · 13-6a 의 「고정 테스트 없이 둔 사실」(사용자가 더하지 않기로 정함 — 사실은 DESIGN 에 있음), 각 묶음의 「진행」 메모(git 이력)
- [x] **주석 규칙** — 2026-11-24 13-3 세션에서 반영(사용자 요청). 같은 때 절대 규칙 「전역 `~/.claude` 를 수정하지 않는다」를 지웠다(D147). 저장소 쪽 먼저: `ghg-docs/_스킬/ghg-team-plan/주석.md` 새로 · 그 `SKILL.md` 「3. 구현」 · 「파일」 · `사용자_코드리뷰.md` 가 가리킴 → `ghg-apps` · `ghg-bats` 의 `CLAUDE.local.md` 한 줄(+ `ghg-apps` 엔드포인트 절 참조) → 전역 `~/.claude/CLAUDE.md` 「주석 — 코드에는 두지 않는다」 · `~/.claude/rules/python-tests.md` 「이름이 계약을 말한다」. 이 저장소 CLAUDE.md 는 「전역 규칙과 다르게 하는 것」의 주석 행을 지우고 「코드 규칙」에 한 줄
  - [ ] 남은 확인(사용자) — `ghg-apps` 에서 새 세션을 열어 `CLAUDE.local.md` 의 「이 저장소 소스는 주석을 쓴다」 줄이 실리는지
- [x] **전역 문서 규칙** — 2026-11-24 13-3 세션에서 반영(사용자 요청). 전역 「문서」 절에 「한 사실은 문서 사이에서도 한 곳에」 · 「저장소 문서는 저절로 실리는 문서의 색인에」, 임시 문서 예시에 「PoC 결과 · 단계 진행표」
- [ ] 위 답대로 옮긴다 → `docs/BACKLOG.md` 「지금 하는 일」 줄을 지운다(다른 줄이 없으면 「없음」이 아니라 절 제목만 남긴다 — 문서 머리말의 규칙대로)
- [ ] **이 파일을 지운다** — 「이 파일을 지금 지워도 잃는 것이 없는가」를 위 목록으로 한 번 더 본다. `prompts/claude-code/` 에 다른 파일이 없으면 폴더도 비지만 CLAUDE.md 색인의 `prompts/claude-code/NN-*.md` 행은 둔다(앞으로의 여러 세션 작업의 자리 — 경로 꼴이라 `test_docs` ② 에 걸리지 않는다. 걸리면 그 행을 어떻게 할지 묻는다)
- [ ] 전체 검사 · 문서 참조 점검(아래 「도구」 — 이제 기준선 0, `test_docs` ④ 도 본다) · 커밋 메시지 후보

## 진행

상태: ⬜ 대기 · 🟨 진행 중 · ✅ 완료

| 묶음 | 상태 | 날짜 | 메모 (멈춘 자리 · 커밋 여부) |
| --- | --- | --- | --- |
| 13-1 버그 · 데드코드 · 결정 반영 | ✅ | 2026-11-24 | 커밋 `ad03209`. 결정 D142 ~ D145. 데이터: 스키마 v7 적용(백업 `data/backups/blog-20261124-173021.db`), `runs/` 35개 이관(원본 `data/backups/runs-old-packages-20261124.tar.gz`) — 70 / 70 읽힘. 알림 줄은 원고가 남으면 `--keep-draft`, 「저장됐을 수 있음」은 글 수 +1 을 본 뒤의 실패 모두, 기록은 그대로(FAILED · SAVE_FAILED). `style/stickers.py` `_wait` 는 테스트하려고 `wait_for_panel` 로 공개. 발견(목록 밖 · 손대지 않음): `collector/naver_search.py` `NewsItem.raw` 도 읽는 곳 0 |
| 13-2 구조 | ✅ | 2026-11-24 | 커밋 `8866103`. 순환 0(점검 스크립트), 테스트 단언 변경 0줄, `gate.json` 은 C 전후 64개 같음(`variation` 제외 — 시드 없는 테스트). 계획과 달라진 곳: 스티커 매핑은 `style/packs.py` 가 publisher ↔ style 순환을 새로 만들어 최상위 `style_packs.py` 로, `writer/command.py` `_write` 는 합치면 안의 `return` 이 「다 쓴 뒤 임시저장」을 건너뛰어 인자를 keyword-only 로만. 정한 것(사용자 추천대로): `gate.json` 모양 그대로 · JSON 쓰기는 3벌만 · 키 파일 검사는 상수만 · `OTHER_RETRY_WAIT_SECONDS` 그대로. 발견(손대지 않음): `publisher/editor.py` `_normalize` 가 `str(값)` 이라 페이지 값이 null 이면 「None」과 대조됨(대조가 달라 멈추는 안전한 쪽) |
| 13-3 주석 · docstring 근거 표기 | ✅ | 2026-11-24 | 커밋 `1bec78a`. 그 뒤 같은 세션에서 주석 · 문서 규칙을 전역 · ghg 쪽에 반영하고 절대 규칙 「전역 `~/.claude` 를 수정하지 않는다」를 지움(D147, 「마무리」의 두 항목) — 원본 백업은 그 세션 스크래치패드(재부팅 시 사라짐), `ghg-docs` 는 git 으로 diff 를 본다. CLAUDE.md 「코드 규칙」 주석 줄 · DECISIONS D146 · SETUP 109줄(콘솔 한도) · ROADMAP 13 줄도 고침. 계획과 달라진 곳: 근거 표기만이 아니라 src 주석 · docstring 을 모두 지움(사용자 결정, D146). 정한 것(추천대로): tests 의 문서 참조도 지움 · `profile.json` 한 줄 손으로 · `write.md` 「2 ~ 4줄」 그대로. 발견: pydantic 모델 docstring 이 `--json-schema` 의 `description` 이 되어 AI 에게 간다 — 그 4개는 글자를 그대로 둠(13-6 에서 D번호를 물음) |
| 13-3b 테스트 주석 0 | ✅ | 2026-11-24 | 커밋 `782569e`. 시작 커밋 `a780aea`(지운 tests docstring · 주석의 출처 — 주석 뽑기 804줄). 전체 검사 892 통과 · AST 대조 같음 37 / 다름 18(이름을 바꾼 17 파일 + `test_publisher_stickers.py` JS 주석) — 새 이름을 옛 이름으로 되돌리고 `ids=` · JS 주석 줄을 빼면 차이 0 · tests 주석 · docstring · 근거 표기 0. 바꾼 이름 26: 반드시 3(`test_tags_without_spaces_or_hash_pass` · `test_entry_is_unknown_unless_login_host_or_own_editor_with_title` · `test_endings_are_classified_ignoring_trailing_laughs_and_tildes`) + 기대를 말하지 않던 23(cli 2 · collector_clients 3 · doctor · failures(DESIGN §9 를 가리키던 이름) · gates_research · gates_similarity · gates_structure · gates_svg · images · notify · notify_message 2 · publisher_editor 2 · publisher_plan · scoring · style_analyze 2 · style_extract 2). 정한 것(추천대로): 26개 전부 · `test_scoring.py` 경우 설명은 `ids=` · 픽스처 HTML 머리 주석 4줄(`poc/out` 경로 · POC P13 출처) 지움 — 13-6 에서 POC 를 지우면 죽는 참조이고 「문서 참조 점검」은 `tests/fixtures` 를 보지 않는다. 보류(이름이 무엇을 재는지는 말함): `test_caption_table_link_and_sticker` · `test_sticker_counts_positions_and_identity` · `test_font_facts_are_read` · `test_blank_line_between_blocks` |
| 13-4 문서 A — 색인 · 규칙 · 안내 | ✅ | 2026-11-24 | 커밋 `88b8260`. 전체 검사 904 통과(새 `test_docs` 12 — ② 가 문서마다 돈다) · 문서 참조 점검 0 · 지운 문서 이름은 이 파일에만. `test_docs` 변형 확인: 색인 밖 문서 · 색인만 있는 행 · 없는 경로 · 절 번호 · 절 이름을 깨면 실패, 「### 8.」 번호만 지우면 통과(「## 7~9.」 가 남아 「§7 ~ 9」가 가리키는 절이 그대로 — 등가 변형). 정한 것(추천대로): 할 일이 아닌 두 줄 정리(13-4 체크 아래) · SETUP §6 자리에 「설정 파일과 .env」 · ② 에 걸리던 5곳을 지금 고침. 묻고 답을 못 받은 것: 08 시험 글을 지웠는지 — BACKLOG 「남은 일」에 둠. 발견(손대지 않음): `doctor.py` 의 「파일 없음 — 비밀값이 필요한 단계 전에 만든다」 — 단계 말이 남은 src 문구 |
| 13-5a 문서 B — 설계 통합 ① (골격 · 앞 일곱 묶음) | ✅ | 2026-11-24 | 커밋 `e9f0439`. 13-5 를 둘로 나눔(사용자 결정 — 읽을 양 DESIGN 79KB · DECISIONS 85KB · 지운 주석 310KB). 전체 검사 904 통과 · 문서 참조 점검 0 · 대응표 13-5 묶음 80/80 · DESIGN 1 ~ 6절에 13-5 묶음 D번호 0 · P번호 0. 옮김 대조: 옛 DESIGN 줄 중 새 문서에 그대로 없는 222줄을 모두 보고 분류(번호 · 제목 바뀜 · D/P/단계 표시 뺌 · 가리키기로 바꿈 · 낡아서 지움 · 쪼개 옮김) — 빠진 내용 없음. DESIGN 안 § 참조 59개를 주변 글과 함께 봄. 계획과 달라진 곳: SETUP 의 D75 를 13-6 대신 지금 §4 로(그 「왜」가 이제 DESIGN 에 있음), 대응표 줄 수는 147 이 아니라 138(번호 사이 빈 번호). 정한 것(추천대로): 배치 표대로 — 설정 · 글 패키지 모델은 ⑨, 말투 팩은 ⑤ 하위 절, AI 를 쓰는 자리는 ③ |
| 13-5b 문서 B — 지운 주석의 외부 사실 | ✅ | 2026-11-25 | 커밋 전(사람이 커밋). DESIGN 에 38줄 더함 · 지운 줄 0 — §3.1 · §3.2 · §4 · §5.2 · §5.3 · §6.1 · §7.1 · §8.3 · §8.4 · §9.1 · §9.2 · §9.3 · §11. 전체 검사 908 통과(904 + 새 테스트 4) · 문서 참조 점검 0 · 더한 줄에 D · P번호 0. 정한 것(사용자, 추천대로): `browser/chrome.py` 의 크롬 · macOS 사실(에디터 아님 — 13-6 의 주석 범위 `publisher/` · `style/` 밖)도 이 묶음에서 §7.1 에 넣음, 테스트는 T1 ~ T5 만. 더한 테스트 4: `test_timed_out_subprocess_output_is_text_although_python_hands_over_bytes`(변형 — 시간 초과 출력을 풀지 않으면 실패), `test_lower_case_news_keyword_finds_the_upper_case_row_searchad_returns`(대문자 맞추기가 `text.compact` 와 수집의 `upper()` 두 층이라 둘 다 뺄 때만 실패 — 하나만 빼면 통과), `test_day_missing_from_datalab_counts_as_zero_searches`(빠진 날을 건너뛰면 실패), `test_transaction_holds_the_write_lock_from_its_start`(`BEGIN` 으로 바꾸면 실패). 계획과 달라진 곳: T4(음수 눈금 글리프)는 뺐다 — 변형(`unicode_minus` 켬)에도 통과했고, 재 보니 번들 Pretendard 두 굵기 모두 U+2212 가 있다. 지운 주석 「한글 글꼴에 빼기 기호가 없어 깨진다」 · 「눈금 글자는 저장할 때 그려져 글꼴 설정 안에서 저장」은 `[실측] 2026-11-25` 측정값으로 고쳐 적었다(저장 때 읽히는 것은 `unicode_minus` 같은 글자 설정이고 글꼴은 아님 — 끄는 까닭은 미확인). SQLite 사실(`VACUUM INTO` 기존 파일 실패 · 트랜잭션 안 WAL 전환 실패)은 재서 맞음. 출처 표기: 공식 문서는 이름, 녹화 응답 · `[실측]` 은 그 날짜, 설계 「왜」는 「확정」, 근거를 모르는 관찰은 주석이 들어온 커밋 날짜만. 고정 테스트가 없는 채 둔 사실: 검색광고 재시도마다 새 서명 · 글 화면 대기 · 저장할 때의 눈금 설정 · SQLite 바인딩 상한으로 나눠 묻기 · 백업 남은 임시 파일 · gzip `mtime=0` · 크롬 새 세션 · `ps -ww` · `Browser.close` 중 끊김. 넣지 않은 것: DESIGN 에 이미 있는 사실, 낡은 것(typer 의 명령 하나뿐 문제), 코드가 쓰지 않는 것(`launchctl` 113), 외부 사실이 아닌 설계 「왜」(실패 갈래 순서 등) |
| 13-6a 문서 C — 설계 통합 ② ⑦ 임시저장 · EDITOR_NOTES | ✅ | 2026-11-25 | 커밋 전(사람이 커밋). 전체 검사 924 통과(907 + 새 테스트 13 + 버그 재현 4 — EDITOR_NOTES 를 지워 문서마다 도는 `test_docs` 가 하나 줄어 908 → 907) · 문서 참조 점검 0 · 대응표 「임시저장」 18칸 · §7 의 D · P번호 0. 변형 확인: E1(주소 확인 없앰) · E2(다음 분 뺌 / 두 분 뒤까지 넓힘) · E4(기본 동작 취소 확인 없앰) · E5(칸 테두리 뺌) 모두 실패로 잡힘. EDITOR_NOTES 131줄의 간 자리는 그 세션 스크래치패드 표로 대조(옮김 · 겹침 · 버림 — 빠진 줄 0). 정한 것(사용자, 추천대로): 13-6 을 나눔 · 에디터 사실은 새 §7.5 · EDITOR_NOTES 는 13-6a 끝에 지움 · 테스트 E1 ~ E5. **고친 버그(사용자 결정, 추천대로)**: 제목에 ASCII 큰따옴표 · 역슬래시가 있으면 「저장」 뒤 확인이 실패한다 — 접근성 스냅숏이 그 글자를 이스케이프해(`\"`) `list_entries` 가 이스케이프된 항목을 돌려주고, `entry_near` 는 이스케이프하지 않은 제목을 떼어 내 시각을 읽지 못한다(`[실측] 2026-11-25` 헤드리스 크롬 — 「청년 "월세" 지원」 항목을 찾고도 False). 저장된 글이 「저장됐을 수 있음」 실패(SAVE_FAILED)로 남고 남은 글이 멈췄다. 지금까지 제목 22개 중 그런 글자 0개(DB 읽기만 — 일어난 적 없음). 재현 테스트 4개(따옴표 · 역슬래시 · 둘 다 · 보통 제목)가 고치기 전 3개 실패 → 고친 뒤 통과, 실제 헤드리스 크롬으로도 넷 다 확인됨 |
| 13-6b 문서 C — 설계 통합 ③ ⑧ ~ ⑪ · 옛 문서 지움 | ✅ | 2026-11-25 | 커밋 전(사람이 커밋). 운영 · 개발 방식 40줄 흡수 · 대응표 138/138(통째로 지움 19 · 일부 지움 15 — 사용자 확인) · DESIGN · CLAUDE.md · BACKLOG · 템플릿 · `.gitignore` 의 D · P번호 0 · `models.py` 스키마 설명의 D번호 3곳 뺌(스키마 전후 비교로 바뀐 곳은 그 셋) · `docs/DECISIONS.md` · `docs/POC.md` · `poc/out/` 지움 · `test_docs` ④ 둘(변형 확인: DESIGN 에 D번호 · src 에 P번호 · DESIGN 안의 없는 절 · 다른 문서의 없는 DESIGN 절 모두 실패로 잡힘) · 전체 검사 924(문서마다 도는 경로 검사 −2, ④ +2). 「도구」의 대응표 점검은 DECISIONS 를 지워 더 쓰지 않는다. 정한 것(사용자, 추천대로): 개발 규칙의 「왜」는 CLAUDE.md 그 행 옆, `/settings-merge` 행은 두고 「왜」는 전역 규칙 · 설정을 고칠 일은 사용자가 요청한 세션에서, `models.py` 는 번호만 뺌 |
| 마무리 | ⬜ | | |

## 대응표 (13-5 · 13-6 이 채운다)

DECISIONS 의 결정 하나하나가 어디로 갔는지 — 「DESIGN ⑤ 작성 · 검사」 · 「CLAUDE.md 스택」 · 「지움: 까닭」. 13-5 시작 때 줄 ID 를 모두 붙인다. 다 차기 전에는 DECISIONS 를 지우지 않는다.

| ID | 결정 (한 줄) | 간 자리 |
| --- | --- | --- |
| D01 | 「새 블로그에 정책·경제·재테크 정보성 글을 올린다. 수익은 애드포스트」 | 지움 — 폐기(D07 로 대체) |
| D02 | 「자동화는 임시저장까지. 검토·발행(예약/즉시)은 사람이 한다」 | DESIGN §1 |
| D03 | 「다루지 않는 주제: 정당·정치인 이슈, 연예 가십, 사건·사고, 건강·의료. *정책 정보(지원금·제도 변경…」 | DESIGN §1 |
| D04 | 「AI 가 1인칭 경험을 꾸며내지 않는다 ("직접 가봤는데", "신청해 보니" 등). 대신 글마다 원본 데이터…」 | DESIGN §1 (금지 표현은 §5.2) |
| D05 | 「매매일지·퀀트 글은 사용자가 직접 쓴다. 이 프로그램 범위 밖」 | DESIGN §1 |
| D06 | 「재테크 글은 특정 상품·종목 매수 권유 표현 금지 + 하단 고지문」 | DESIGN §1 (검사는 §5.2) |
| D07 | 「이미 있는 내 블로그를 개편해 정책·경제·재테크 정보성 글을 올린다. 수익은 애드포스트. 개편(기존 글 ·…」 | DESIGN §1 (「삭제」 막음은 §7.4) |
| D10 | 「Python 3.12 + uv. Poetry·pyenv·Docker 는 쓰지 않는다」 | CLAUDE.md 스택 · BACKLOG(3.12 보안 지원 기한) |
| D11 | 「ruff(린트+포맷) · pyright · pytest」 | CLAUDE.md 스택 |
| D12 | 「비공개 GitHub 저장소」 | CLAUDE.md 「전역 규칙과 다르게 하는 것」 |
| D13 | 「저장소 밖 `~/.blog-auto/` 에 크롬 프로필·Claude 전용 홈·키 파일」 | CLAUDE.md 절대 규칙 |
| D14 | 「저장소는 SQLite 파일 하나. DB 는 git 제외, `blog db backup/export` 로 백업…」 | DESIGN §9.2 |
| D15 | 「실행 폴더·파일 이름은 ASCII 만」 | CLAUDE.md 코드 규칙 |
| D16 | 「설정은 pydantic-settings 로 `config.toml` 과 `.env` 를 한 모델로 읽는다.…」 | DESIGN §9.1 |
| D17 | 「설정은 `config.toml` 과 `.env` 에서만 읽는다. 환경변수는 읽지 않는다」 | DESIGN §9.1 |
| D18 | 「Python 은 uv 가 내려받은 것만 쓴다 (`[tool.uv] python-preference = "on…」 | CLAUDE.md 스택 |
| D19 | 「pyright 는 `pyright[nodejs]` 로 들인다」 | CLAUDE.md 스택 |
| D20 | 「글 작성은 Claude 구독의 `claude -p` 로 한다. `ANTHROPIC_API_KEY` 가 있으면…」 | DESIGN §3.1 (CLAUDE.md 절대 규칙) |
| D21 | 「에이전트 격리: `CLAUDE_CONFIG_DIR=~/.blog-auto/claude-home` + 작업 폴…」 | DESIGN §3.1 |
| D22 | 「전역 `~/.claude` 의 스킬·훅·규칙은 인벤토리 후 필요한 것만 복사. 개발용 → 저장소 `.clau…」 | 지움 — CLAUDE.md 「전역 규칙과 다르게 하는 것」의 전역 설정 행이 맡음, `agent/.claude/` · 저장소 `.claude/` 는 없음 |
| D23 | 「에이전트는 JSON 만 낸다(`--json-schema`). 글 조립·이미지 렌더·파일 쓰기는 코드가 한다」 | DESIGN §3.2 |
| D24 | 「프롬프트는 표준 입력으로 넘긴다」 | DESIGN §3.1 |
| D25 | 「모델 ID 는 별칭이 아니라 전체 ID 로 설정에 고정. 단계별로 모델·effort 를 설정 가능하게」 | DESIGN §3.1 |
| D26 | 「`--max-budget-usd` 는 과금 방지가 아니라 폭주 감지용」 | DESIGN §3.1 |
| D27 | 「시스템 프롬프트는 CLI 기본 프롬프트에 덧붙인다(append) (`--append-system-prompt…」 | DESIGN §3.1 |
| D28 | 「D21 에 더해 화이트리스트 환경에 `CLAUDE_CODE_DISABLE_CLAUDE_MDS` · `CLAU…」 | DESIGN §3.1 |
| D96 | 「에이전트 단계 모델은 모두 opus(`claude-opus-5-5`)로 한다 — 선정 · 뉴스 키워드 고르기…」 | DESIGN §3.1 |
| D29 | 「작성 단계 effort 는 high 를 유지한다 (xhigh 로 올리지 않는다)」 | DESIGN §5.1 |
| D30 | 「검사 게이트: 출처 URL 실재(HEAD→GET 재확인), 숫자·날짜 문장의 출처 연결, 금지 표현, 유사도…」 | DESIGN §5.2 |
| D31 | 「정책 글은 공식 출처 1개 이상 필수 (정부·공공기관 도메인)」 | DESIGN §5.2 |
| D32 | 「리서치와 작성은 별도 세션」 | DESIGN §5.1 |
| D33 | 「선정 단계가 정하는 「독자의 검색 질문 하나」를 검색 의도(`search_intent`)라 부른다. 「각도(…」 | DESIGN §5.1 |
| D34 | 「글마다 구성 변주(도입 · 소제목 문체 · 요약 표 위치 · 자주 묻는 질문 · 마무리 · 길이)를 코드가…」 | DESIGN §5.1 |
| D35 | 「출처 목록 · 링크를 본문에 보이지 않는다. 출처는 리서치 · 글 패키지에 남아 검사(D30 · D31)에…」 | DESIGN §5.1 |
| D36 | 「작성 뒤 검증(팩트체크) 단계를 둔다 — 두 겹. ① 코드: 글의 숫자 · 날짜가 리서치 `facts` 에…」 | DESIGN §5.1 · §5.2 — 지움: 「재작성 1회 · should_fix 는 알림 · 미리보기에」(지금은 재작성 · AI 마무리, 사람에게 가지 않음) |
| D38 | 「숫자 · 날짜 대조(D36 ①)의 근거는 리서치 `facts` 와 `conflicts` — 「일부 기사는 1…」 | DESIGN §5.2 — 지움: 「넘긴 숫자는 미리보기 · 알림에」(지금은 `gate.json` 에만) |
| D39 | 「작성 응답(`PostDraft`)에 출처 목록을 두지 않는다 — 블록의 `source_ids` 가 리서치 출…」 | DESIGN §9.4 |
| D100 | 「문단 사이 빈 줄(D37)은 블록 사이에만 넣는다 — 블록 안의 `\n` 줄은 붙이고(줄바꿈), 블록과 블록…」 | DESIGN §7.2 |
| D117 | 「D100 에 예외 하나 — 소제목 바로 뒤 에디터 표 앞에는 빈 문단을 넣지 않는다. 표 뒤 · 다른 블록…」 | DESIGN §7.2 |
| D121 | 「에디터 표는 최대 3열 — 넘으면 재작성 사유. 칸은 짧게 쓰고(연도 · 단위는 머리행이나 캡션으로) 칸 글…」 | DESIGN §5.2 |
| D37 | 「모바일에서 읽기 좋게 — 문단 사이에 빈 줄을 두고, 문단은 짧게, 줄바꿈 사이 한 줄이 길지 않게 쓴다.…」 | DESIGN §5.1 — 지움: 「07 · 08 에서 정한다」 |
| D108 | 「게이트 기준값은 예시 설정의 초기값을 그대로 둔다 — 본문 길이 1,500 ~ 3,500자, 상투어 `max…」 | DESIGN §5.2 |
| D125 | 「본문 강조는 굵게와 강조색 한 가지(`#D9381E`)만 쓴다 — 굵게는 글당 최대 5곳(한 줄 이내), 강…」 | DESIGN §6.2 (붙여넣기는 §7.2) |
| D126 | 「짧은 핵심 문구 인용구를 글당 하나 허용한다 — 에디터 기본 인용구(따옴표 모양, 이미 시험한 붙여넣기)로…」 | DESIGN §5.1 |
| D133 | 「AI 검증의 엄격도는 종류가 아니라 「독자가 읽고 믿게 될 내용이 리서치에 있는가」로 가른다 — 리서치에 없…」 | DESIGN §5.1 |
| D134 | 「글에 쓴 날에 묶인 말을 쓰지 않는다 — 기준일은 「2026년 11월 기준」처럼 월까지만(숫자 대조도 오늘의…」 | DESIGN §5.2 |
| D135 | 「검사 회차마다 AI 검증을 `factcheck_samples`(운영 2)번 돌려 지적을 합친다 — 지적은 합…」 | DESIGN §5.1 |
| D136 | 「재작성을 다 쓰고도 지적이 남으면 AI 마무리가 최종본을 쓴다 — 사람에게 남기지 않는다. 반드시 고칠 것과…」 | DESIGN §5.1 |
| D40 | 「표·차트·썸네일(제목 카드)은 코드로 생성 (HTML 템플릿/차트 → PNG)」 | DESIGN §6.1 |
| D41 | 「일러스트는 `claude -p` 가 SVG 로 그리고 코드가 검사한 뒤 PNG 로 변환. 작성 단계가 필요한…」 | DESIGN §6.1 (토글은 §7.2) — 지움: 「08 에서 구현한다」 |
| D42 | 「사진형 이미지 생성 API 는 1차 범위 제외」 | DESIGN §1 |
| D43 | 「로고(정부·은행 등)·실존 인물·캐릭터는 그리지 않는다. 뉴스·연예 사진을 가져오지 않는다」 | DESIGN §6.1 |
| D44 | 「무료 한글 폰트(Pretendard 등, OFL)를 저장소에 포함」 | DESIGN §6.1 |
| D45 | 「표는 기본 에디터 표(`table_render = "native"`)로 넣는다. 표 블록마다 `render=…」 | 지움 — 폐기(D128 로 대체). 「에디터 표는 칸 글자가 텍스트로 남는다」는 §6.1 의 표 「왜」로 |
| D46 | 「이미지 렌더는 헤드리스 시스템 크롬 · 임시 프로필에서 한다(전용 크롬이 아니다). 페이지의 네트워크 요청은…」 | DESIGN §6.1 |
| D48 | 「일러스트 단계 모델은 opus(`claude-opus-5-5`, effort medium)」 | DESIGN §6.1 |
| D49 | 「차트 모양은 지표마다 설정(`[[collector.ecos_series]] chart_style`)으로 정한…」 | DESIGN §6.1 |
| D47 | 「제목 카드(대표 이미지)는 1080×1080 정사각형. 글자는 가운데 16:9 띠 안에 둔다」 | DESIGN §6.1 |
| D127 | 「제목 카드(대표 이미지)는 제목 전체가 아니라 AI 가 쓰는 짧은 썸네일 문구 2줄을 크게 쓴다. 문구는 작…」 | DESIGN §6.1 |
| D128 | 「표는 에디터 표만 쓴다 — 이미지 표(`render = "image"`)와 그 템플릿 · 렌더를 지운다. 넓…」 | DESIGN §6.1 |
| D50 | 「말투 학습은 필요할 때만: 추출기(자동) → Claude Code 로 프롬프트 다듬기(사람)」 | DESIGN §5.3 |
| D51 | 「스타일 팩은 말투(tone) 와 글 구조(format) 를 분리. smy375(맛집 블로그)는 말투만 참고」 | DESIGN §5.3 |
| D52 | 「추출은 캡처보다 HTML(본문 블록 구조) 우선」 | DESIGN §5.3 |
| D53 | 「다른 블로그도 참고 가능. 추출 샘플은 로컬에만 두고(git 제외) 패턴만 사용」 | DESIGN §5.3 |
| D54 | 「남의 블로그 추출은 빈 임시 프로필(로그인 없음)의 일반 크롬으로 한다 — 전용 프로필은 내 스티커 패널을…」 | DESIGN §5.3 |
| D55 | 「참고 샘플(남의 글)과 공백을 뺀 `reference_overlap_min_chars` 자 이상이 그대로 겹…」 | DESIGN §5.2 |
| D56 | 「가독성 수치 (D37): 문단 블록 안 줄은 한 줄에 한 문장(짧은 문장 둘까지), 문장 중간에서 줄을 바꾸…」 | DESIGN §5.1 — 지움: 「미리보기」 |
| D57 | 「본문은 왼쪽 정렬, 이미지 · 스티커는 가운데 정렬. 글을 다 쓴 뒤 그림마다 골라 도구 막대의 「가운데 정…」 | DESIGN §7.2 |
| D60 | 「블로그 전용 크롬 프로필(`--user-data-dir`)을 평범하게 띄우고 Playwright 를 CDP…」 | DESIGN §7.1 |
| D61 | 「위장 패치(UA 변조 등)는 쓰지 않는다」 | DESIGN §7.1 (§5.3 의 헤드리스 줄이 가리킴) |
| D62 | 「ego lite 와 비교」 | 지움 — 보류된 ego lite 비교는 하지 않았다(그 단계를 건너뛰고 CDP 경로로 감) |
| D63 | 「에디터 입력은 요소별로 — 제목은 키보드, 소제목은 툴바(「문단 서식 변경」 → 「소제목」), 스티커는 툴바…」 | DESIGN §7.2 (요소마다는 §7.5) |
| D64 | 「하루 저장 횟수 상한, 사람 속도 대기, 보안 확인·로그인 풀림 감지 시 즉시 중단(재시도 없음)」 | DESIGN §7.3 「속도와 상한」 |
| D65 | 「글쓰기 진입 때 「작성 중인 글이 있습니다」(이어쓰기) 팝업이 뜨면 누르지 않고 전체 중단 + 알림. 구현은…」 | 지움 — 폐기(D107 → D118). 「취소」는 보관만 버린다는 사실은 §7.5 |
| D107 | 「이어쓰기 팝업은 그 시각이 이 프로그램의 앞선 저장 시도 동안(`saves` 의 시작 분 ~ 끝 + 2분,…」 | DESIGN §7.3 「시간 판정의 까닭」 — 폐기 줄이지만 시간 판정은 D118 이 그대로 쓴다 |
| D118 | 「이어쓰기 팝업은 누구의 보관이든 「취소」하고 새 탭으로 다시 들어간다. 앞선 저장 시도의 보관이면(D107…」 | DESIGN §7.3 (보관은 계정에 남는다는 사실은 §7.5) |
| D119 | 「예약 실행만, 사람이 켜 둔 전용 크롬을 끄고 저장한다 — 잠금 링크의 프로세스가 이 프로필로 띄운 크롬일…」 | DESIGN §7.1 |
| D101 | 「캡션: 차트 · 일러스트는 에디터의 사진 설명 칸, 에디터 표는 표 바로 아래 회색 문단, 이미지 표는 그림…」 | DESIGN §7.2 (사진 설명 칸 사실은 §7.5) — 지움: 이미지 표의 캡션(이미지 표 없음) |
| D102 | 「`blog write` 는 글을 다 쓴 뒤 한 번에 임시저장한다 — 전용 크롬은 저장하는 동안만 띄운다. 쓰…」 | DESIGN §7.3 (§7.1 포트 줄이 가리킴) |
| D103 | 「저장 시도 기록 테이블 `saves`(스키마 v4) — 「저장」을 누르기 직전 누른 시각을 커밋하고, 하루…」 | DESIGN §7.3 (§9.2 `saves` 가 가리킴) |
| D104 | 「운영의 저장 확인은 「임시저장된 글 보기」 수 +1 · 목록 항목 · 스크린샷까지 — 저장한 글을 불러와 다…」 | DESIGN §7.3 |
| D109 | 「임시저장에서 브라우저 실패가 나면 지금처럼 남은 글을 멈춘다. 저장하지 못한 글은 요약 알림의 `blog s…」 | DESIGN §7.3 — 지움: 「남이 쓰던 글의 이어쓰기 팝업으로 멈추면 조치 필요」(D118 뒤로 그 경우는 없다) |
| D122 | 「카테고리 · 태그를 임시저장 때 미리 넣는다 — 카테고리는 글쓰기 주소의 카테고리 번호(`…/postwrit…」 | 지움 — D137 로 구현(「미리 세팅」의 「왜」는 §7.4) |
| D137 | 「카테고리 · 태그를 임시저장 때 넣는다 — 절대 규칙의 예외 하나: 태그를 넣으려고 머리줄 「발행」으로 발행…」 | DESIGN §7.4 (말풍선은 §7.2, 카테고리 주소 · 발행 창 순서는 §7.3, CLAUDE.md 절대 규칙이 가리킴) |
| D105 | 「`blog save --confirm` — 누르기 직전 대조 요약 · 스크린샷 경로를 보이고 터미널에서 `y…」 | DESIGN §8.3 (§7.3 이 가리킴) |
| D144 | 「「저장」 뒤 글 수 +1 을 본 뒤 확인하다 멈춘 글은 알림에서 다시 저장 줄을 빼고 「저장됐을 수 있음 —…」 | DESIGN §10 (§8.1 이 가리킴) |
| D70 | 「소스: 네이버 검색광고 API(월간 검색수·연관 키워드), 데이터랩(추세), 검색 API(문서 수·뉴스),…」 | DESIGN §4 |
| D71 | 「수집 결과는 SQLite 에 날짜별 스냅샷으로 쌓고, CLI 파라미터로 골라 수동 생성도 가능」 | DESIGN §4 |
| D72 | 「자동 실행 시 주제 선정은 AI 가 한다 (후보 점수 + 제외 정책 + 최근 글 중복 회피)」 | DESIGN §5.1 |
| D73 | 「1을 넘을 수 있는 값에는 `_ratio`·`_rate`·`_pct` 이름을 쓰지 않는다 (`ratio_ca…」 | 지움 — 전역 파이썬 규칙 그대로이고 이름은 이미 바뀜(`volume_per_doc_cap` · `trend_multiple_cap`) |
| D74 | 「네이버 검색 · 데이터랩 검색어트렌드 키는 NAVER API HUB(네이버 클라우드 플랫폼)에서 받는다. `…」 | DESIGN §4 |
| D75 | 「검색 API 약관 개정(2026-09-07 시행) 뒤에도 검색 API(뉴스 후보 · 블로그 문서 수 · 노출…」 | DESIGN §4 (SETUP §7 이 가리킴) |
| D76 | 「외부 API 호출 상한은 코드가 `api_calls` 기록으로 KST 날짜 · 달 단위로 세고, 콘솔 한도(…」 | DESIGN §4 |
| D77 | 「키워드 스냅샷은 키워드 · 날짜당 한 행이고, 같은 날 다시 수집하면 그 날 결과를 통째로 바꾼다(이번 실행…」 | DESIGN §9.2 |
| D78 | 「모든 외부 API 호출의 요청 · 응답 원문과 단계 로그를 실행 폴더(`runs/<RUN_KEY>/`)에 남…」 | DESIGN §9.3 |
| D97 | 「선정에 넘길 후보 풀은 주제마다 점수 상위 「편수 × `candidate_multiplier`」개다(전체 점…」 | DESIGN §5.1 |
| D99 | 「`blog write --keyword` 도 선정 단계를 그 키워드 하나로 돌려 형식 · 검색 의도를 정한다…」 | DESIGN §5.1 |
| D79 | 「반응 속도는 데이터랩 일간 검색량 추이로 잰다 — 데이터랩을 블로그 문서 수 조회보다 먼저, 뉴스 키워드부터…」 | DESIGN §4 |
| D80 | 「알림: 텔레그램 단방향. 조종 기능 없음」 | DESIGN §1 (표 — 알림은 단방향) |
| D81 | 「조용한 시간(평일 00~08시, 주말·공휴일 00~10시)엔 무음 발송. 대기열 없음」 | DESIGN §8.1 |
| D82 | 「실행: launchd 00:00 + 수동 `blog run`. 실행 시각은 설정으로 변경. `caffeina…」 | 지움 — 폐기(D113 으로 대체) |
| D113 | 「실행: launchd 00:30 + 수동 `blog run`. 실행 시각은 설정(`[run] schedule…」 | DESIGN §8.4 |
| D83 | 「절전 해제 예약(pmset)은 하지 않는다」 | DESIGN §8.4 |
| D84 | 「하루 2편 (`daily_drafts = 2`)을 목표로 시작한다. 노출 모니터링의 감속(D85)과 한도 사…」 | DESIGN §8.2 「하루 편수」 — 지움: 「1편 ≈ 5시간 25%p」 등 옛 수치(지금 1편 약 65%p — §3.5) |
| D85 | 「노출 모니터링: 검색 누락이 늘면 편수 자동 감속 + 알림」 | 지움 — 폐기(D138 로 대체) |
| D86 | 「발행은 예약 발행으로 하루에 나눠서 하는 것을 권장」 | DESIGN §1 (사람의 운영 지침) |
| D87 | 「모든 `claude -p` 호출을 stream-json 으로 받고, 마지막 `rate_limit_event`…」 | DESIGN §3.2 (이미 있음) |
| D110 | 「요약 알림의 「사람이 볼 것」: AI 검증 `should_fix` 는 항목마다 앞 약 100자(위치 · 종류…」 | DESIGN §8.1 — 지움: `should_fix` 앞 100자 · 미리보기 맨 위(검토 항목은 사람에게 가지 않고 미리보기는 없다) |
| D115 | 「요약 알림의 임시저장 사유 · 브라우저 오류는 첫 줄만 싣고, 여러 줄이면 「… (전문은 run.jsonl)…」 | DESIGN §8.1 |
| D111 | 「하루 편수 시작: 2026-11-20 ~ 23 의 예약 실행은 1편(`daily_drafts = 1`), 1…」 | 지움 — 끝난 일정(11-24 부터 하루 편수를 올림) |
| D112 | 「`blog run` 에서 수집이 실패해도(키 없음 · API 인증 실패 · 모르는 예외) 최근 `select…」 | DESIGN §8.2 (§10 이 가리킴) |
| D114 | 「동시 실행 잠금 `~/.blog-auto/run.lock` 을 `run` · `collect` · `writ…」 | DESIGN §8.2 |
| D116 | 「사람에게 보이는 문구를 사람 말로 바꾼다 — ① 요약 알림은 묶음마다 이름 줄 · 값은 한 줄에 하나(머리…」 | DESIGN §8.1 (위치 · 우리말은 §6.2, CLAUDE.md 코드 규칙이 가리킴) — 지움: 「미리보기」 |
| D120 | 「검토는 사람은 에디터에서 최종본만 보고 발행하고, 나머지는 프로그램 · AI 가 맡는다 — AI 검증의 검토…」 | DESIGN §5.1 — 지움: 재작성 1번 · 남은 검토 알림(D131) · 앞 원고로 저장하고 알림(D136) · 「세부는 10b 계획에서」 |
| D124 | 「2026-11-20 ~ 23 은 예약 실행을 멈추고 수동 실행으로 시험한다 — 11-20 21:12 `blo…」 | 지움 — 끝난 일정(11-20 ~ 23 수동 시험) |
| D129 | 「5시간 · 7일 한도 사용률은 AI 가 `blog usage` 로 직접 잰다 — 사람에게 묻지 않는다. 격리…」 | DESIGN §8.3 (CLAUDE.md 「사용 한도와 계정」이 가리킴) |
| D130 | 「Claude 계정은 이름을 붙여 여럿 저장하고 바꿔 쓴다 — 계정마다 장기 토큰을 `~/.blog-auto/…」 | DESIGN §8.3 (§2.1 · §3.5 가 가리킴) — 지움: 예약은 계정을 저절로 바꾸지 않음 · 작업 중 AI 가 바꿈(D140 으로 바뀜), 처음 계정 이름 |
| D131 | 「검토 항목은 사람에게 가지 않는다 — 재작성(`max_rewrites`)을 운영 3번까지 하고, 검토 재작성…」 | DESIGN §5.1 — 지움: 마지막 회차의 타협 · `settled_reviews`(D136 으로 바뀜), 「운영 3번」(값은 설정) |
| D132 | 「예약 실행은 당분간 다시 켜지 않는다 — 수동 테스트(`blog run --trigger manual` ·…」 | 지움 — 폐기(D139 로 대체) |
| D138 | 「노출 모니터링 · 편수 자동 감속은 만들지 않는다 — 발행된 글이 검색에 나오는지는 사람이 블로그 통계(검색…」 | DESIGN §1 (§9.2 `posts` 가 가리킴) — 지움: 지운 것의 목록(11 단계 · `[monitor]` · 칸 — 이력은 git) |
| D139 | 「예약 실행을 다시 켠다 — 매일 00:30, 하루 2편(`daily_drafts = 2`), 계정은 dbzo…」 | 지움 — 끝난 일정(11-24 예약 재개), 계정 고정은 D140 으로 바뀜 |
| D140 | 「실행이 Claude 계정을 우선순위대로 고르고, 한도로 거부되면 다음 계정으로 같은 호출을 다시 한다 — 설…」 | DESIGN §3.5 (이용 정책을 알리고 사용자가 정한 줄 포함) |
| D141 | 「조립 전에 멈춘 글도 `blog rewrite` 로 이어 쓴다 — `post.json` 이 없으면 그 실행의…」 | DESIGN §8.3 (§10 이 가리킴) |
| D88 | 「키워드 상태: 글 패키지가 되면 USED(`--no-save` 포함), 품질 · 예산 실패로 건너뛰면 SKI…」 | DESIGN §5.1 「키워드 상태」 |
| D143 | 「한도로 멈춘 글은 알림에 이어 쓰는 명령 줄을 준다 — 검사를 통과한 리서치가 남았으면 `→ blog rew…」 | DESIGN §10 (§8.1 이 가리킴) |
| D90 | 「PoC·구현은 사용자가 VS Code 의 Claude Code 확장에서 진행. 단계별 프롬프트 제공」 | 지움 — CLAUDE.md 「세션 시작할 때」와 단계 프롬프트 행이 맡음 |
| D91 | 「한 세션 = 한 단계. 결과는 문서에 남기고 다음 세션은 문서를 읽고 시작」 | 지움 — CLAUDE.md 「전역 규칙과 다르게 하는 것」의 진행 상태 행이 맡음 |
| D92 | 「research-lab 은 레거시. 아이디어(호출 방식·실패 분류·URL 검사)만 참고하고 관습은 가져오지…」 | 지움 — 레거시 참고는 끝남 |
| D93 | 「계획은 대화로 제시해 승인받는다. 단계 프롬프트가 계획의 틀이고, `/impl-plan` 계획서 파일(`do…」 | CLAUDE.md 「전역 규칙과 다르게 하는 것」 계획서 행 |
| D94 | 「의존성은 `pyproject.toml` 에 `>=검토한 버전`, 정확한 버전은 `uv.lock` 이 고정한다…」 | CLAUDE.md 스택 |
| D98 | 「07 의 실제 실행은 1편(policy)으로 파이프라인만 검증한다. 3형식 표본 · 가독성 수치(D37) ·…」 | 지움 — 끝난 단계(07 실제 실행 범위) |
| D106 | 「08 완료 기준의 「07 패키지 3개」를 실제 패키지 1개 + 손으로 만든 시험 패키지 1개로 바꾼다 — 시…」 | 지움 — 끝난 단계(08 완료 기준) |
| D95 | 「AI 는 기계적 1차 뒤 검토 · 고르기에 적극 쓴다. 응답은 스크립트가 바로 쓰는 모양(JSON 스키마 ·…」 | DESIGN §3.4 |
| D123 | 「파일 정리 — `.env.example` 은 지우고 `.env` 에 넣을 키 이름은 `docs/SETUP.m…」 | DESIGN §9.1 (설정을 git 으로 추적) — 지움: `.env.example` · `poc/` · 끝난 단계 프롬프트 정리(끝남, `.env` 키 이름은 SETUP) |
| D142 | 「옛 모양 글 패키지 · 원고를 한 번 옮기고 읽기 호환 코드를 지운다 — `runs/` 의 `post.jso…」 | DESIGN §9.4 |
| D145 | 「쓰지 않는 설정 · 칸을 지운다 — 설정 `[blog] rss_url`(읽는 곳 없음 — 스타일 추출은 RS…」 | 지움 — 지운 설정 · 칸의 목록(이력은 git). 「모르는 키는 거부」는 §9.1 |
| D146 | 「코드(`src/` · `tests/` · `scripts/`)에는 주석 · docstring 을 두지 않는다…」 | CLAUDE.md 코드 규칙 |
| D147 | 「절대 규칙 「전역 `~/.claude` 를 수정하지 않는다」를 지운다 — 전역 규칙을 고칠 일은 사용자가 요…」 | CLAUDE.md 「전역 규칙과 다르게 하는 것」 `/settings-merge` 행 |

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

이 파일처럼 상태 기호(⬜ · 🟨 · ✅)가 든 마크다운을 Bash(heredoc · python)로 고치면서 같은 명령에 코드 파일 이름(`tests/…py` 등)이 들어 있으면 전역 이모지 훅이 명령을 막는다(`[실측] 2026-11-24`) — 마크다운 편집은 Edit 도구로, 검사 실행은 따로 부른다. 셸은 zsh 라 `set -- $변수` 가 낱말로 나뉘지 않는다 — 아래 도구를 반복문으로 여러 번 돌릴 때는 `REV=… ROOT=…` 를 한 줄씩 따로 쓴다.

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

대응표 점검 (13-5 · 13-6 — DECISIONS 의 ID 중 이 파일 「대응표」에 없거나 「간 자리」가 빈 것. 13-6b 에서 138/138 로 끝났고 DECISIONS 를 지워 지금은 돌지 않는다 — 다시 보려면 `docs/DECISIONS.md` 대신 `git show ce582aa:docs/DECISIONS.md` 의 내용을 읽게 바꾼다):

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

문서 참조 점검 (13-4 ~ 13-6 — 없는 경로 · D번호 · DESIGN § 참조, POC 를 지운 뒤에는 P번호도 문제로 센다. 13-4 를 마친 기준선: 0 — 짧은 경로 표기는 13-4 에서 고쳤고 GLOBAL_INVENTORY 를 지웠다. 문서의 경로는 `tests/test_docs.py` ② 도 본다. DECISIONS · POC 를 지운 13-6b 뒤로는 D · P번호가 하나라도 있으면 모두 문제로 나온다 — 기준선 0, 같은 것을 `test_docs` ④ 가 전체 검사에서 본다):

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
