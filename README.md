# blog-auto

네이버 블로그 정보성 글(정책·경제·재테크) 자동화 — 트렌드 수집 → 글 작성 → **임시저장**까지.
발행은 사람이 검토 후 직접 한다.

## 문서

| 문서 | 내용 |
| --- | --- |
| [CLAUDE.md](CLAUDE.md) | 개발 세션 규칙 (Claude Code 가 먼저 읽는다) |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 단계와 진행 상태 |
| [docs/DECISIONS.md](docs/DECISIONS.md) | 결정 사항과 이유 |
| [docs/DESIGN.md](docs/DESIGN.md) | 설계 |
| [docs/SETUP.md](docs/SETUP.md) | 사람이 준비할 것 (API 키, 토큰, 크롬 프로필 등) |
| [docs/COMMANDS.md](docs/COMMANDS.md) | 실행 명령어 |
| [docs/POC.md](docs/POC.md) | PoC 항목과 결과 기록 |
| [docs/GLOBAL_INVENTORY.md](docs/GLOBAL_INVENTORY.md) | 전역 `~/.claude` 설정 중 이 저장소로 옮길 것과 그 결정 |
| `prompts/claude-code/` | VS Code Claude Code 에 단계별로 보낼 프롬프트 — 진행 중인 단계가 있을 때만 있다 (끝난 단계 것은 지운다) |

## 시작

1. `docs/SETUP.md` 의 준비물을 갖춘다 (단계별로 필요한 것만 먼저 해도 된다)
2. VS Code 에서 이 폴더를 열고 Claude Code 에 `docs/ROADMAP.md` 「현재 단계」를 보낸다 — 진행 중인 단계가 있으면 그 프롬프트 내용을
3. 이후 `docs/ROADMAP.md` 순서대로 진행한다
