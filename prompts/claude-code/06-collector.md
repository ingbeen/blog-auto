# 06 — 트렌드 수집

## 전제

`.env` 에 네이버 개발자센터·검색광고 API 키, ECOS 키가 있다 (`docs/SETUP.md` §7~9).

## 먼저 읽을 것

`CLAUDE.md`, `docs/DESIGN.md` §6.1·§7.1, `config/config.example.toml` 의 `[collector]`, `agent/rules/topic_policy.md`

## 목표

`blog collect` 로 후보 키워드와 지표를 SQLite 에 쌓고, `blog trends` 로 조건 조회.

## 할 것

1. **DB** `src/blog_auto/db/`
   - DESIGN §6.1 스키마, `PRAGMA user_version` 마이그레이션, WAL
   - `blog db backup [--out]` (`VACUUM INTO`), `blog db export --table T --format csv|json`
2. **API 클라이언트** (각각 주입 가능한 인터페이스, 공식 문서 기준으로 구현)
   - 네이버 검색광고: 키워드 도구 (서명 방식, 요청당 힌트 키워드 수 제한, `"< 10"` 같은 값 정규화)
   - 네이버 데이터랩: 검색어 트렌드 (상위 후보에만, 일 한도 고려)
   - 네이버 검색: 블로그 문서 수, 뉴스 (주제별 질의)
   - ECOS: 설정에 등록한 지표 시계열 (차트용)
   - 호출 한도는 설정값. 남은 호출 수를 실행 중에 세서 넘지 않게
3. **후보 만들기**: 설정의 주제별 씨앗 키워드 + 뉴스 제목에서 명사구 (형태소 분석기 `kiwipiepy` 추가 — 이유를 커밋에 남긴다)
4. **제외**: 설정의 `exclude_terms` 에 걸리면 `EXCLUDED` + 사유
5. **점수**: DESIGN §7.1 초기식. 상수는 설정으로
6. **CLI**: `blog collect`, `blog trends [--topic] [--days] [--status] [--limit]` (표 출력, `--json` 옵션)
7. **테스트**: 클라이언트는 녹화된 응답 파일(fixtures, 비밀값 제거)로. 점수·정규화·제외 단위 테스트

## 하지 않을 것

- 주제 선정 (07 단계의 AI 선정)

## 완료 기준

- 실제 키로 `blog collect` 1회 성공, `blog trends --topic economy --days 7` 결과 확인 (나에게 보여준다)
- 호출 한도 초과 없이 끝남, 전체 검사 통과

## 멈추고 물어볼 때

- API 응답 형식이 문서와 다를 때
- 씨앗 키워드·제외 목록에 대해 판단이 필요할 때

## 끝나면

- `docs/DESIGN.md` §7.1 에 실제 구현과 다른 점 반영
- `docs/ROADMAP.md` 06 ✅, 현재 단계 07
