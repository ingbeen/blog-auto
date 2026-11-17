# 01 — 뼈대: uv 프로젝트, 검사 도구, 폴더 구조

## 먼저 읽을 것

`CLAUDE.md`, `docs/DESIGN.md` §3·§4·§5·§10, `docs/GLOBAL_INVENTORY.md` (결정 칸), `config/config.example.toml`, `.env.example`, `.gitignore`

## 목표

`uv run blog --help` 와 `uv run blog doctor` 가 동작하고 전체 검사(ruff·pyright·pytest)가 통과하는 뼈대.

## 할 것

1. **uv 프로젝트**
   - Python 3.12 고정(`.python-version`), 패키지 `src/blog_auto`, 진입점 `blog = "blog_auto.cli:app"`
   - 의존성: `httpx`, `pydantic`, `pydantic-settings`, `typer`, `jinja2`, `playwright`, `holidays`, `matplotlib`
   - 개발 의존성: `ruff`, `pyright`, `pytest`
   - **`playwright install` 은 실행하지 않는다** (시스템 크롬에 연결한다)
   - ruff(린트+포맷, 줄 길이 120), pyright(standard), pytest 설정을 `pyproject.toml` 에
2. **폴더 구조**: DESIGN §3 대로. 모듈은 빈 `__init__.py` 정도만. `poc/`, `data/`, `runs/` 포함 (`.gitignore` 확인)
3. **설정** (`config.py`)
   - `config/config.toml` 을 pydantic 모델로 로딩·검증. 필수값이 없으면 무엇이 없는지 출력하고 종료
   - `.env` 로딩은 `pydantic-settings` 로 (DESIGN §5, D16). 추가 이유를 커밋 메시지에 남긴다
   - `~` 경로 확장
4. **과금 가드** (`agent/billing_guard.py`): 환경에 `ANTHROPIC_API_KEY` 가 **존재하면**(빈 값 포함) 예외. 테스트 포함
5. **마스킹** (`common` 또는 적당한 곳): 토큰·키 형태 문자열과 `.env` 의 값들을 가리는 함수. 테스트 포함
6. **`blog doctor`**: 아래를 점검해 표로 출력, 하나라도 실패면 종료 코드 1
   - `ANTHROPIC_API_KEY` 부재
   - 키 파일 존재·권한 600
   - 설정 로딩
   - 크롬 실행 파일 경로
   - `claude` 실행 파일, 버전
   - `~/.blog-auto/` 하위 폴더 존재
7. **인벤토리 반영**: `docs/GLOBAL_INVENTORY.md` 에서 `복사` 로 결정된 항목을 저장소 `.claude/` 또는 `agent/.claude/` 로 복사 (링크 금지). 개발 세션에서 전역과 **중복 실행**될 훅이 있으면 알려준다
8. **검사 스크립트**: 전체 검사를 한 번에 돌리는 명령(예: `scripts/check.sh`)

## 하지 않을 것

- 수집·작성·브라우저 기능 구현 (다음 단계들)
- git 커밋 — 내가 확인한 뒤 커밋한다. 커밋 메시지 초안만 제안한다

## 완료 기준

- `uv sync` → `uv run blog --help` → `uv run blog doctor` (준비 안 된 항목은 실패로 나와도 됨) → 전체 검사 통과
- `git status` 에 `.env`, `config/config.toml`, `data/`, `runs/`, `.venv/` 가 보이지 않음

## 멈추고 물어볼 때

- 인벤토리에서 복사하기로 한 항목이 이 프로젝트 규칙(`CLAUDE.md`)과 충돌할 때
- 의존성 선택에 판단이 필요할 때

## 끝나면

- `docs/ROADMAP.md` 01 ✅, 현재 단계 02
- 바뀐 설계가 있으면 `docs/DESIGN.md` 수정
