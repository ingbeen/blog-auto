---
paths:
  - "src/blog_auto/runlog.py"
  - "tests/test_runlog.py"
  - "runs/**"
---

# 실행 폴더 — 트리 · 원문 · 단계 로그

다루는 것 — 실행 기록을 남기는 명령마다 만드는 실행 폴더의 트리와 파일마다 담는 것, 원문 · 단계 로그를 남기는 까닭.

여기 없는 것 — 폴더 이름을 만드는 코드는 `src/blog_auto/runlog.py` 의 `new_run_key`, DB 의 실행 기록은 `.claude/rules/db.md` 「SQLite」.

```
runs/20261118-0000-a1b2/              RUN_KEY (ASCII) — 실행 기록을 남기는 명령마다 하나(`new_run_key` 를 부르는 곳)
├── run.jsonl                         단계 로그 (한 줄 JSON, 비밀값 가림)
├── raw/api/0001-searchad.json.gz     외부 API 호출 원문 — 요청(키 뺌) · 응답 본문 그대로, 비밀값 가림
├── raw/agent/<step>-<session>.json   에이전트 원문 (수집의 AI 단계 · 선정)
├── select.json                       선정 — 후보(id) · 응답 · 받아들인 것 · 응답 문제
├── scrape.json                       스크래핑(`.claude/rules/scrape.md`) — 화면마다 robots 결과 · 제목 줄, 고른 키워드마다 검색광고 행 · 검토 판정 · 데이터랩 · 뜨는 후보
├── comment/01-<블로그 ID>-<글번호>/   댓글 대상 하나(`.claude/rules/commenter.md` 「이웃 글 댓글 · 공감」) — post.png · before-submit.png · after-submit.png · like.png · 이웃 찾기면 buddy-window.png · buddy-before.png · buddy-done.png · raw/(AI 원문)
└── post-01-k123/                     post-<순번>-k<KEYWORD_ID>
    ├── research.json                 열리지 않는 출처를 뺀 리서치 (작성 · 검증의 근거)
    ├── draft.json                    작성 단계 응답(파싱 결과)
    ├── draft-rewrite-1.json          재작성 응답 (있으면)
    ├── gate.json                     구성 변주 · 리서치 시도(URL 확인 · 뺀 출처) · 검사 회차(실패 · should_fix · AI 가 넘긴 숫자 · 합친 검증 응답과 각 응답) · 뺀 블록 · 버린 강조 조각 · AI 마무리(넘긴 지적 · 회차마다 판정과 다시 본 자동 검사, `finalize`) · 실패 사유
    ├── post.json                     조립된 글 패키지 (임시저장 입력)
    ├── images/*.png                  제목 카드 · 요약 · 일정 카드 · 차트 · 일러스트
    ├── images/block-N-illustration.svg  일러스트 원문 — 검사에 걸린 것도 남김
    ├── raw/<step>-<session>.json     에이전트 원문
    └── save/<YYYYMMDD-HHMMSS>/       임시저장 시도 한 번 — stickers.json(무작위로 고른 스티커 블록 → 팩 · 스티커)
                                      · compare.json(대조 · 알림 · 발행 창에서 확인한 카테고리 · 글 주제 · 태그) · editor-NN.png(누르기 전 편집 화면)
                                      · after-save.png · list.png · save.json(글 수 전후 · 목록 항목 · 확인창),
                                      실패하면 last-screen.png · last-article.html · last-notes.json
                                      · last-sticker-tabs.html(스티커 패널이 열려 있었으면 팩 탭 줄 원문)
```

- **모든 외부 API 호출의 요청 · 응답 원문과 단계 로그를 실행 폴더에 남긴다** — 원문은 gzip, 비밀값은 가린다. 보관 기간은 정하지 않는다. 왜: 나중에 조회 결과 전체를 보고 자동화를 개선하려고
  - 원문 gzip 은 `mtime=0` 으로 쓴다 — gzip 헤더에 시각이 들어가 같은 내용이 다른 바이트가 되지 않게(시각은 기록 안에 있다)
- `blog run` · `post` 는 실행 폴더 하나에 수집 원문(`raw/api/`)과 선정 · 글 폴더(`run` 은 댓글 화면 `comment/` 까지)를 함께 남긴다 — 수집 · 작성 · 댓글 명령과 같은 본문(`collect_in_run` · `write_in_run` · `comment_in_run`)을 한 실행 기록 안에서 부른다
- `runs/` 는 `blog db backup` 에 들어가지 않는다
