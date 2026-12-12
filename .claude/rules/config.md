---
paths:
  - "src/blog_auto/config.py"
  - "config/config.toml"
  - "tests/fixtures/config.toml"
  - "style_packs/*/formats/**"
  - "tests/test_config.py"
---

# 설정 — 파일 · 읽는 법 · 키 이름 · 형식

다루는 것 — 설정 파일 셋(`config.toml` · `local.toml` · `.env`)과 키 파일을 나눈 까닭, 설정을 읽고 검증하는 법, 키 이름을 짓는 규칙, 형식(수집 주제 포함)의 정본과 새 형식을 더하는 곳.

여기 없는 것 — 값과 뜻 · 단위는 `config/config.toml`(주석), 모델 칸은 `src/blog_auto/config.py`, 설정을 바꾸는 사람의 절차는 `docs/COMMANDS.md` 「설정 바꾸기 — `config/config.toml` · `config/local.toml` 한 줄」, 처음 만드는 법은 `docs/SETUP.md` 「설정 파일과 .env」.

## 설정 파일과 읽는 법

- `config/config.toml` (git 으로 추적 — 비밀값(`.env` · 키 파일)과 블로그 · 계정의 값(`config/local.toml`)을 빼 공개 저장소에 두고, 설정 변경을 이력에 남긴다) — 그 밖의 값. 테스트는 `tests/fixtures/config.toml` 을 고쳐 쓴다 — 크롬 프로필은 늘 임시 폴더 (`tests/conftest.py`)
  - 설정 파일(`config/config.toml`) 주석은 뜻 · 단위만 둔다
- `config/local.toml` (git 제외) — `[blog] blog_id` · `name`(블로그명) · `[agent] accounts` 만(`LOCAL_KEYS`). 읽을 때 `config.toml` 옆의 이 파일을 그 표에 합친다 — 다른 키와 두 파일에 다 있는 키는 거부하고, 이 파일이 없으면 그 키들이 «값이 없습니다»로 시작을 거부한다. 왜: 공개 저장소에 계정 · 블로그와 이어지는 값을 올리지 않으면서, `.env` 와 달리 Claude 가 읽고 고칠 수 있어 계정 순서를 말로 부탁하는 설정 변경(`docs/COMMANDS.md`)이 그대로 된다. 거부는 아래 환경변수와 같은 까닭 — 파일에 보이는 값이 실행되는 값이 되게. 대가: 계정 순서를 바꾼 이력은 git 에 남지 않는다
- `.env` (git 제외) — API 키, 텔레그램 토큰
- Claude 토큰은 `.env` 가 아니라 **키 파일**에서 읽는다 (경로만 설정에). 계정 우선순위(`[agent] accounts`)가 있으면 계정마다 `<키 폴더>/claude/<이름>` 을 읽는다 (`.claude/rules/accounts.md` 「계정 고르기」)
- **pydantic-settings 로 `config.toml` 과 `.env` 를 한 모델로 읽어 검증한다**. 잘못되면 시작을 거부하고 어디가 왜 틀렸는지(`agent.steps.research.model: 값이 없습니다` 같은 형식) 출력한다. 왜: pydantic 공식 프로젝트라 모델 검증 · `SecretStr` 를 그대로 쓰고 `.env` 파싱을 직접 짜지 않는다
  - **읽는 출처는 `config.toml` · `local.toml`(tomllib 로 읽어 합친 뒤 init 인자로 넘김) > `.env` 뿐이고 환경변수는 읽지 않는다** — `settings_customise_sources` 로 고정. 왜: 기본 순서는 환경변수가 파일보다 앞서 같은 이름의 환경변수가 설정을 조용히 덮어쓴다 — 파일에 보이는 값이 실행되는 값이 되고, 셸과 launchd 의 환경이 달라도 같게 돈다
  - `load_settings` 의 `# pyright: ignore[reportCallIssue]` 는 둔다 — `_env_file` 은 pydantic-settings 의 공식 인자인데 pyright 는 모델 칸으로 만든 `__init__` 만 본다 (`[실측] 2026-11-17`)
  - 설정 칸에는 기본값이 없다 — `config.toml` 의 키는 모두 필수이고 모르는 키는 거부한다. `.env` 의 모르는 키(`ANTHROPIC_API_KEY`, Claude 토큰 등)도 거부한다. 실제 설정과 테스트 설정이 모델을 통과하는지는 테스트가 고정한다
  - 상대 경로는 저장소 루트 기준, `~` 는 홈으로 펼친다
  - 비밀값은 `SecretStr` 로 받는다 (로그·`repr` 에 값이 찍히지 않게). 빈 값은 없음(`None`)으로 보고, 그 값을 쓰는 단계가 있는지 확인한다. 오류 메시지에는 입력값을 싣지 않는다
- `daily_posts = 0` 이면 글 예약(`blog post --trigger schedule`)이 시작을 거부한다 — 댓글 예약은 멈추지 않는다 (하루 편수는 `.claude/rules/run.md` 「`blog run` · `blog post`」, 예약은 같은 파일 「예약 (launchd)」)
- **키 이름** — 표는 그 값을 읽는 모듈 이름을 따르고, `[run]` 에는 실행 단위의 값만 둔다. `blog post` 흐름(수집 · 선정 · 작성 · 임시저장)과 댓글이 같은 뜻의 값을 따로 가지면 `post_` · `comment_` 를 붙이고(`post_start_five_hour_max` · `comment_start_five_hour_max`), 둘이 같이 쓰는 값은 붙이지 않는다(`start_seven_day_max`). 명령 옵션도 같다(`--post-count` · `--comment-count`). `[blog] blog_id` 는 흐름이 아니라 «내 블로그»라는 대상을, `[formats]` 는 검사 · 선정이 같이 읽는 «형식»이라는 대상을, `[agent] accounts` 는 수집 · 글 · 댓글이 같이 쓰는 값을 가리켜 그대로다. 키를 바꾸면 `config.toml` · 테스트 설정을 같은 변경에 넣는다 — 모르는 키는 시작을 거부하고 예약 실행은 작업 트리의 설정으로 돈다(`.claude/rules/run.md` 「예약 (launchd)」). 왜: 「"start_five_hour_max"은 글작성이라는 것을 넣어줘야될거 같아. 즉, 이번 댓글 추가로 인해 프로젝트 전반의 네이밍을 수정하는 것」(사용자) — 댓글이 생기면서 글 쪽에만 쓰이던 이름이 실행 전체처럼 읽혔다

## 형식

- **형식은 수집 주제를 포함한다** — 값은 `src/blog_auto/config.py` 의 `Topic`, 형식마다의 속성(검사 사유에 쓰는 이름 · 선정에 주는 설명 · 공식 출처 검사 · 고지문)은 설정 `[formats.<형식>]`, 형식 사이 경계는 `agent/rules/topic_policy.md`. 새 형식은 `Topic` 한 줄 + 시즌 종류 한 줄(`src/blog_auto/season/events.py` 의 `DateKind` · `MoneyKind` 중 하나 — 빠지면 테스트가 실패한다) + 설정(`[formats]` · `[blog.categories]` · `[blog.category_numbers]` · `[blog.themes]`) + 형식 문서(`style_packs/<팩>/formats/<형식>.md`) + 주제 정책의 행 + 용어집 「형식」이다 — 설정에 형식이 빠지면 시작을 거부한다. AI 에 가는 글(시스템 프롬프트 · 주제 정책 첫 줄 · 검토 사유 · 뉴스 키워드 고르기 프롬프트)은 형식을 나열하지 않고 주제 정책을 가리킨다 — 왜: 형식을 더할 때마다 고칠 글이 늘고, 그 대부분이 판정 기준 지문에 든다. 사람이 읽는 소개(`README.md` · `CLAUDE.md` 의 첫 줄 · `docs/DESIGN.md` 「범위 · 원칙」)는 카테고리로 적어, 카테고리가 늘 때 고친다. `Topic` · 시스템 프롬프트 · 주제 정책 전체(행 하나를 더해도) · 검토 사유 · 수집 주제(`[collector] topics`)는 판정 기준 지문(`.claude/rules/collector.md` 「흐름」 3)에 들어, 바꾸면 다음 수집이 검토 대상을 모두 다시 묻는다. 수집 주제(`[collector] topics`)는 그 일부만 둘 수 있다 — 거기 없는 형식은 수집 후보가 생기지 않고(수집의 AI 검토가 그 형식으로 다시 분류한 후보는 제외 — `.claude/rules/collector.md` 「흐름」 3), 선정도 수집 후보에는 수집 주제의 형식만 보이고 받는다(벗어나면 그 후보의 주제로 되돌리고 응답 문제로 남김, `src/blog_auto/writer/select.py`). 시즌 · 일정 형식의 글은 시즌 후보(`.claude/rules/season.md` 「시즌 달력」)로만 들어오고 그 일정의 종류가 형식이다(`.claude/rules/select.md` 「선정」) — 시즌 후보에는 재테크 · 정책 형식의 일정(재테크 · 정책 일정)도 있어, 그 글은 「재테크 · 정책」 카테고리에 간다. `--keyword` 로 사람이 넣은 글감은 모든 형식을 고를 수 있다. 왜: 수집 후보가 시즌 형식으로 가면 「시즌 · 일정」 카테고리에 재테크 · 정책 글이 들어간다. 왜 값 목록은 코드에 두나: 형식이 AI 에 가는 스키마의 열거값(선정 · 글 패키지 · 뉴스 키워드)이고 타입 검사가 형식 이름 오타를 잡는다. 부동산(집 · 땅이 주제인 제도)만 정책 · 재테크에서 떼어 냈고 주식은 재테크에 둔다. 왜 부동산을 나누나: 선정이 주제마다 후보를 따로 받아(`.claude/rules/select.md` 「선정」) 부동산이 정책 · 재테크와 자리를 다투지 않아 소재가 마르지 않고, 블로그 초반이라 옮길 글이 없을 때가 가장 싸다 — `[실측] 2026-11-28` 임시저장된 글 22편 중 키워드에 부동산 쪽 낱말이 든 글은 0편. 왜 주식은 두나: 같은 날 실제 후보로 가른 예시에서 주식 쪽은 지금 올릴 글감 0건 · 정책 안이지만 지금 글감이 아닌 것 4건이라, 따로 두면 비는 날이 많다(추정)
