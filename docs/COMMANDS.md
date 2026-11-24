# 실행 명령어

> 실행 명령어는 이 파일에만 둔다 — README · CLAUDE.md 는 이 파일을 가리킨다. 평상시 반복해서 쓰는 명령만 싣고, 처음 한 번 하는 준비는 `docs/SETUP.md` 에 둔다.
> 명령과 한 줄 주석만 둔다. 옵션 전체는 `uv run blog <명령> --help`, 동작은 `docs/DESIGN.md` §7.9.

## 글 쓰기 · 임시저장

```bash
uv run blog run --count 1 --trigger manual                      # 수집 → 선정 → 작성 → 임시저장 → 텔레그램 요약 (수동 실행)
uv run blog write --keyword "<키워드>"                           # 수집 없이 이 키워드로 1편 → 임시저장 (알림 없음)
uv run blog write --pick 1                                      # 쌓인 후보에서 선정 단계가 골라 1편 → 임시저장 (수집 · 알림 없음)
uv run blog rewrite --post-dir runs/<실행 키>/<글 폴더>           # 그 글의 선정 · 리서치로 작성부터 다시 → 임시저장 (리서치 사용량을 아낌)
uv run blog rewrite --post-dir runs/<실행 키>/<글 폴더> --keep-draft   # 저장된 원고(한도로 멈춘 글은 마지막 원고)를 둔 채 검증 · 검토 재작성만 → 임시저장
uv run blog save --post-dir runs/<실행 키>/<글 폴더> --confirm    # post.json 을 고친 뒤 다시 임시저장 — 누르기 직전 y 를 받는다
```

## 로그인

```bash
uv run blog chrome login       # 전용 크롬으로 네이버 로그인(「로그인 상태 유지」) — 끝나면 ⌘Q
```

## 점검

```bash
uv run blog doctor             # 환경 점검 — Claude 인증 · 격리는 짧은 실제 호출 1번
uv run blog schedule status    # 예약 실행 상태 · 마지막 종료 코드
uv run blog notify test        # 텔레그램 시험 한 통 — 지금 무음인지도 보여 준다
uv run blog trends             # 최근 7일 후보 (--topic policy · economy · finance)
```

## 사용 한도 · 계정

```bash
uv run blog usage                   # 지금 계정의 5시간 · 7일 사용률 · 다시 차는 시각 (짧은 호출 1번)
uv run blog usage --all             # 저장된 계정마다
uv run blog account list            # 저장된 계정 (* 지금 계정)
uv run blog account use <계정 이름>  # 지금 계정(doctor · usage)을 바꾸고 사용률을 잰다 — 실행은 [agent] accounts 순서로 고름, 계정 추가는 docs/SETUP.md §3
```

## 예약 실행

```bash
uv run blog schedule install   # plist 를 보이고 y 를 받아야 등록 — 시각은 설정 [run] schedule_time
uv run blog schedule remove    # 해제 — bootout · disable · plist 삭제
```

## 가끔

```bash
uv run blog collect                                         # 수집만
uv run blog db backup                                       # DB 백업 — blog run 도 주 1회 한다
uv run blog style extract --name <팩> --blog-id <ID> --count 30   # 남의 글 추출 (로그인 없는 임시 프로필)
uv run blog style analyze --name <팩>                       # 추출한 샘플 수치 → profile.json
uv run blog style stickers --name <팩>                      # 매핑한 스티커가 내 패널에 있는지
```

## 개발

```bash
scripts/check.sh               # 전체 검사 — 단계를 마치기 전에 통과해야 한다
uv run ruff format .           # 포맷 적용
uv sync                        # uv.lock 대로 의존성 맞추기 — 잠금 파일이 바뀐 뒤
```
