# blog-auto — 프로젝트 규칙

네이버 블로그(새 블로그)에 올릴 **정책·경제·재테크 정보성 글**을 자동으로 만들어 **임시저장까지** 해 두는 파이프라인.
발행은 사람이 검토 후 직접(예약/즉시) 한다.

> 이 문서는 **규칙만** 담는다. 설계는 `docs/DESIGN.md`, 결정과 그 이유는 `docs/DECISIONS.md`.
> 전역 `~/.claude` 규칙과 이 문서가 충돌하면 **이 문서가 우선**한다.

## 세션 시작할 때

1. `docs/ROADMAP.md` — 지금 어느 단계인지
2. 지금 단계의 프롬프트 (`prompts/claude-code/NN-*.md`)
3. `docs/DESIGN.md` 중 해당 절

작업 순서: **계획을 먼저 제시 → 사용자 승인 → 구현 → 테스트 → 문서 갱신**.
승인 전에는 파일을 수정하지 않는다.

## 스택

- Python 3.12, **uv** (가상환경은 프로젝트 안 `.venv`, Python 버전도 uv 가 관리)
- 린트·포맷: **ruff** / 타입: **pyright** / 테스트: **pytest**
- 데이터 모델·JSON 스키마: **pydantic v2** (모델이 스키마의 원천. JSON 스키마는 모델에서 생성)
- HTTP: httpx / 브라우저: playwright(실제 크롬에 CDP 로 연결) / CLI: typer / 템플릿: jinja2 / DB: sqlite3(표준 라이브러리)

**쓰지 않는 것**: Poetry, pyenv, Docker, `playwright install`(브라우저 다운로드 불필요 — 시스템 크롬에 연결한다).

## 명령어

```bash
uv sync                          # 의존성 설치
uv run blog --help               # CLI
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest   # 전체 검사
uv run ruff format .             # 포맷 적용
```

단계를 마치기 전에 **전체 검사가 통과**해야 한다.

## 절대 규칙 (코드로도 막는다)

| 규칙 | 코드에서 막는 곳 |
| --- | --- |
| **발행·공개·게시 버튼을 누르지 않는다.** 임시저장까지만 | `publisher` 의 클릭 가드 + 테스트 |
| **네이버 로그인을 자동화하지 않는다.** 캡차·보안 확인을 우회하지 않는다. 감지되면 즉시 중단 | `publisher` 세션 검사 → 인증 실패로 분류 |
| **`ANTHROPIC_API_KEY` 가 환경에 있으면 시작을 거부한다** (값이 비어 있어도). 구독(`claude -p`)만 쓴다 | `agent.billing_guard` |
| 파이프라인 에이전트에 **환경변수를 통째로 넘기지 않는다.** 화이트리스트만 | `agent.invoke` |
| 비밀값(토큰·API 키)·크롬 프로필·DB·실행 기록은 **git 에 넣지 않는다** | `.gitignore` + `blog doctor` |
| 크롬 프로필·Claude 전용 홈·키 파일은 **저장소 밖** `~/.blog-auto/` | 설정 기본값 |
| **전역 `~/.claude` 를 수정하지 않는다.** 필요한 항목은 이 저장소로 *복사* 한다 | — |
| 다른 블로그 글의 **문장을 재사용하지 않는다.** 패턴만 참고 | 유사도 게이트 |

## 코드 규칙

- 경로·시각·편수 같은 값은 **설정(`config.toml`)에서** 읽는다. 코드에 박지 않는다
- 파일 쓰기는 **임시 파일 → rename** (반쯤 쓴 파일이 완성본 자리에 남지 않게)
- 실패는 `limit / auth / budget / quality / other` 로 분류한다 (`docs/DESIGN.md` §9). 모르는 실패는 `other`
- 에이전트(`claude -p`) 응답은 **관대하게 파싱**하고 원문을 항상 보존한다 (CLI 응답 모양이 바뀌어도 안 죽게)
- 외부 호출(네이버 API, 텔레그램, 브라우저)은 **주입 가능한 인터페이스**로 두고 테스트에서 가짜로 바꾼다
- 실행 폴더·파일 이름은 **ASCII 만** 쓴다 (한글 키워드는 DB 와 JSON 안에만). mac 에서 압축하면 한글이 자모 분해되어 리눅스 255바이트 제한을 넘는다
- 새 의존성은 이유를 커밋 메시지에 남긴다

## 단계를 마칠 때

- `docs/ROADMAP.md` 상태 갱신
- PoC 결과는 `docs/POC.md` 표에 기록
- 결정이 바뀌거나 새로 생기면 `docs/DECISIONS.md` 에 한 줄 추가
- 설계가 바뀌면 `docs/DESIGN.md` 해당 절 수정 (코드와 문서가 어긋난 채로 두지 않는다)
