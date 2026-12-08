---
paths:
  - "src/blog_auto/images/photo.py"
  - "src/blog_auto/images/cloudflare_keys.py"
  - "src/blog_auto/db/photos.py"
  - "agent/prompts/photo.md"
  - "agent/prompts/photo_check.md"
  - "scripts/save-cloudflare-key.sh"
  - "tests/test_photo.py"
  - "tests/test_cloudflare_keys.py"
---

# 생성 사진 — Cloudflare Workers AI · 확인 · 계정

다루는 것 — 생성 사진(펜 담채 그림)을 두는 자리와 프롬프트 원칙 · 그림체, Cloudflare Workers AI 를 고른 까닭과 모델, `claude -p` 의 사진 확인, Cloudflare 무료 계정을 고르고 뉴런을 세는 법.

여기 없는 것 — 실사가 아닌 그림으로 그리고 실제 대상을 그리지 않는 원칙은 `docs/DESIGN.md` 「범위 · 원칙」, 다른 이미지(제목 카드 · 카드 · 차트 · 일러스트)와 렌더는 `.claude/rules/images.md`, 그림을 보는 `claude -p` 호출은 `.claude/rules/agent.md` 「호출」, 키 저장은 `docs/SETUP.md` 「Cloudflare Workers AI — 생성 사진」, 기준 값은 `config/config.toml` 의 `[images]`.

## 원칙

- **생성 사진은 작성 단계가** `image` 블록(`kind: "photo"`)으로 글당 `photo_min` ~ `photo_max` 장 둔다(작성 프롬프트 「생성 사진」, 벗어나면 재작성). 자리는 이미지 간격이 고르게 — 다른 이미지(글 맨 앞 제목 카드 · 카드 · 차트 · 일러스트)와 글 끝으로 나뉜 구간 중 가장 넓은 구간이나 그와 너비가 거의 같은 구간(가장 넓은 구간의 1 − `photo_offset_max` 배 이상)의 가운데이고, `photo_offset_max` 를 넘어 벗어나면 재작성한다(`src/blog_auto/gates/structure.py`). 하한을 검사하는 까닭: 자리 사유를 받은 재작성이 사진을 지우면 자리 검사가 통과해 버린다. 사진이 1장일 때만 본다 — 여러 장의 고른 자리는 정하지 않았다. 위치는 글 블록의 글자 수(공백 제외, 표 포함)로 재는 근사라 소제목 · 표의 화면 높이는 넣지 않는다. `spec` 은 영어 장면 문장이다 — 그림체 문구는 코드가 붙인다. 프롬프트 규칙(한국 단서 · 사람 수와 구체적 동작 · 글자 생기는 물건 피하기 · 무늬 없는 물건 · 부정문 대신 원하는 모습 · 실제 대상 금지 · 영화는 보는 장면)은 작성 프롬프트에 있다
  - 왜 한 장 · 가운데인가: 「수채화 사진을 3장에서 한장으로만」 · 「간격이 최대한 동일했으면 좋겠어. 단 문맥에 어울리게끔」(사용자). 허용 폭은 문맥에 맞는 자리를 늘 고를 수 있게 잡았다 — `[실측] 2026-12-08` 최근 글 16편에서 허용 폭 0.2 면 모든 글의 허용 구간 안에 소제목 바로 뒤 첫 문단이 1개 이상, 0.15 면 1편이 0개였다
  - 왜 장면 문장만 작성 AI 가 쓰나: 모델 · 그림체를 바꿔도 작성 프롬프트를 고치지 않게 — 그림체 문구는 `agent/prompts/photo.md` 하나다. 왜 영어 산문인가: BFL 가이드(「Word order matters」, 30 ~ 80단어)와 `[실측] 2026-12-02 · 03` 시험 — 한국 단서를 빼면 서양인이 그려졌고, 「plain unlabeled」 없이는 병 · 비행기에 상표 같은 글자가 생겼다. 부정문(「no text」)을 쓰지 않는 것은 FLUX 에 부정 프롬프트가 없어서다(BFL 가이드 「FLUX models don't support negative prompts」) — 적은 낱말이 오히려 그려질 수 있다
  - **그림체는 펜 담채이고(문구는 `agent/prompts/photo.md`), 그림체 문구에는 사람 · 얼굴 말을 넣지 않는다**. 왜 펜 담채인가: `[실측] 2026-12-04` FLUX.2 dev 에 수채 문구(「gouache and watercolor storybook」)를 넣으니 얼굴 비율이 사실적이고 이를 드러낸 웃음 · 손톱까지 그린 손이 나와 «수채로 칠한 사진» 같았다. 수채 계열 셋(부드러운 동화책 · 펜 담채 · 색연필) × 3장면에서 펜 담채가 사람 장면이 가장 친근하고 흰 여백이라 본문에 깔끔했으며 음식(방어의 붉은 띠 · 깻잎)도 정확했다(사용자 「추천대로」). 왜 얼굴 말을 빼나: 그림체 문구는 모든 장면에 붙는다 — 같은 시험에서 얼굴 말을 넣으면 음식만 있는 장면 3/3 에 얼굴이 생겼고(가장자리 얼굴 · 밥공기 얼굴 · 캐릭터) 30대가 10대처럼 그려졌다. 빼자 음식 장면 2/2 에 얼굴이 없고 어른이 어른으로 보였으며 얼굴은 단순한 채였다. 작성 프롬프트도 장면 문장에 그림체 말을 쓰지 못하게 한다
  - **영화 · OTT 글은 작품(포스터 · 장면 · 배우 · 로고 · OTT 화면)이 아니라 보는 장면과 장르 분위기를 그린다**(작성 프롬프트). 왜: 포스터 · 장면을 AI 로 다시 그려도 2차적 저작물이고, 배우 초상권 · OTT 로고 상표, 공식 그림으로 오인될 위험이 있다(BFL 약관 1.3(m) 「create, use or distribute Output in a fraudulent or misleading way」 금지)
  - **참조 그림(웹 사진 · 포스터 · 관광정보 사진)을 넣지 않고 글 프롬프트로만 만들며, 공공 사진(관광정보)도 쓰지 않는다**. 왜: 다시 그려도 2차적 저작물이다(블로그 운영 책 부록 B 17 — 무단 이미지). `[실측] 2026-12-02` 참조를 넣으면 구도 · 배경을 거의 그대로 따라 그려(축제 · 캐릭터 시험) 같은 사진을 쓰는 블로그와 닮는다(B 8 — 공용 이미지 중복). 관광정보 사진은 녹화 응답(`tests/fixtures/season/`) 52건 모두 `cpyrhtDivCd` 가 `Type3`(공공누리 3유형 — 출처 표시 · 변경 금지)라 B 13(「밝기, 크기, 구도 조정」 · 「글자 추가나 재편집」)처럼 바꿔 쓸 수 없고 B 8 의 중복을 피하지 못한다

## 서비스와 모델

  - **왜 Cloudflare Workers AI 인가** — 「퀄리티가 있는 사진을 원해. 다만, 무료로 하고싶어」 · 「비용은 클로드만 하도록」(사용자)이라 하루 무료 한도(10,000 뉴런, 00:00 UTC = 한국 오전 9시에 다시 참)가 있는 곳을 골랐고 유료 플랜으로 올리지 않는다(`docs/SETUP.md` 「Cloudflare Workers AI — 생성 사진」). 서비스 약관(2026-09-28)은 「you retain all applicable intellectual property … in Inputs and Outputs」 · 「Cloudflare does not use any Customer Content to train generative AI tools」다. `[실측] 2026-12-02` 뺀 것 — Gemini API(이미지 모델 무료 등급 「Not available」) · OpenAI · Together(무료 체험 없음, 무료 FLUX 엔드포인트는 2025-12-23 종료) · Hugging Face(무료 회원 달마다 크레딧 「None」) · Replicate(일부 모델만 잠깐 무료 뒤 결제 등록)는 무료가 없고, NVIDIA 는 「prototyping, research, development and testing purposes only」, Pollinations 는 약관을 찾지 못했고 저장된 생성물이 30일 동안 공개된다. 무료 사진 API 도 쓰지 않는다 — 픽사베이는 영구 핫링크 · 대량 자동 다운로드를 금지하고, 언스플래쉬는 핫링크(다시 올리기 금지)와 사진가 표시를 요구해 네이버에 올리는 자동화와 맞지 않는다(2026-11-29 조사). 이 맥에서 직접 생성(mflux)은 Cloudflare 가 모자랄 때만 다시 본다 — 설치 승인이 필요하고, 이름이 비슷한 `mflux-streamlit` 0.0.3 · 0.0.4 가 2026-06 악성 코드였다
  - **모델은 FLUX.2 dev** — `[실측] 2026-12-03` 2주제(사람 + 사물, 방어회) × 실사 · 수채 × 4모델 16장에서 글자 · 서명 결함이 dev 0/4 · klein 4B 1/4 · Lucid Origin 4/4 · Phoenix 3/4(부정 프롬프트에 글자 · 서명을 넣어도), 「plain unlabeled glass jar」를 지킨 것은 dev 뿐, 방어회가 가장 방어다웠다. 출력물 권리도 dev 가 가장 분명하다 — 모델 페이지가 BFL 약관을 걸고, 가중치 라이선스 Section 2(d) 「You may use Output for any purpose (including for commercial purposes)」. Leonardo(Lucid · Phoenix) 약관은 열리지 않았다(미검증). 한 장 단가는 출력 512² 타일 × 단계마다 37.5 뉴런 — 단계 수(`photo_steps`)에 비례한다. `[실측] 2026-12-03` 1024×768 · 20단계 한 장이 `cf-ai-neurons` 2,250 — 타일은 면적으로 센다(3타일, 1024² 는 4타일 · 3,000). 그래서 4:3 이고 계정 하나가 하루 4장이다. 요청은 multipart(프롬프트만 있어도 — Cloudflare 변경 기록 2025-11-25)이고 응답은 base64 그림이다. Leonardo 모델은 JSON 요청이라, `photo_model` 을 FLUX.2 밖으로 바꾸면 `src/blog_auto/images/photo.py` 의 요청 · 응답도 바꾸고 한 장 뉴런(`photo_neurons_per_image`)도 다시 잰다 — `[실측] 2026-12-03` 대시보드의 모델별 뉴런은 dev · klein 이 단가 계산과 같았고 Lucid Origin · Phoenix 는 약 30% 많았다

## 확인

  - **확인은 `claude -p` 가 사진을 한 번 본다**(`agent/prompts/photo_check.md` — 글자 · 로고 · 서명, 장면 다름, 손 · 얼굴 · 몸, 음식 생김새, 실제 대상, 기타). `verdict` 가 `pass` 이고 문제가 없을 때만 쓴다(스크립트 재검사). 걸리면 새 seed 로 `photo_regenerate_max` 번까지 다시 만들고, 끝내 걸리면 그 사진 블록만 빼고 저장하며 글의 「사람이 볼 것」에 위치와 문제를 남긴다. 확인 호출이 한도 · 인증이 아닌 이유로 실패하면 사진을 두고 「확인하지 못했습니다」를 남긴다. 시도마다(seed · 파일 · 뉴런 · 판정)는 글 폴더 `gate.json` 의 `photos` 에. 왜 다시 만들기인가: 생성은 무료 한도라 다시 만들어도 비용이 없고 — 「알림보다 자동 수정」(사용자) — 확인은 Claude 사용량이라 한 장에 한 번만 본다
    - 왜 이 횟수인가: 「재시도 횟수를 늘려서 1장만큼은 최대한 글에 넣을수 있도록」(사용자) — 한 장뿐이라 빠지면 글에 사진이 없다. `[실측] 2026-12-08` 그때까지 사진 14장 · 시도 16번 중 13번이 첫 시도에 통과했고, 빠진 1장은 3번 모두 같은 항목(옷차림 소품을 안 그림 · 노점 간판의 가짜 글자 · 한 손에 컵 둘)에 걸렸다 — seed 를 바꿔도 못 건지는 장면이라 작성 프롬프트가 그리기 쉬운 장면을 쓰게 한다. 한 번 더 만들 때마다 한 장 뉴런(모자라면 다음 Cloudflare 계정)과 확인 한 번(같은 실측 평균 0.028 USD · 3.3초, 생성 9.8초)이 더 든다. 만들기 오류(5xx · 시간 초과 · 그림 없는 응답)는 다시 만들지 않고 그 사진을 뺀다 — 같은 실측 35번 중 0번이었다
  - **단순한 그림체는 문제로 보지 않게 확인 프롬프트에 적는다**(무엇이 단순함이고 무엇이 결함인지는 그 프롬프트). 손은 예외를 두지 않고 표의 `anatomy` 기준에만 맡긴다 — `[실측] 2026-12-04` 「단순한 손」 예외 문장은 고칠 때마다 손가락이 붙은 손을 통과시키거나 모아 쥔 손을 거르는 틈이 새로 나왔다(리뷰 · 수정분 검증 세 번). 예외가 없으면 틀려도 단순한 손을 다시 만드는 쪽이다. `[실측] 2026-12-04` 펜 담채 3장은 그림체로 걸리지 않았고, 곶감이 생감처럼 보임(`food`) · 김치 빠짐(`mismatch`)만 걸렸다
  - **작은 얼굴의 눈 결함은 확인이 잡지 못한다** — `[실측] 2026-12-04` 실사 한 장(1024×768, 아이 한쪽 눈의 검은자가 빠짐)을 실제 글에서 넘겼고, `anatomy` 에 눈 기준을 적은 문구로 1번 · 사람마다 두 눈을 따로 보라는 절차까지 넣은 문구로 2번 다시 물어도 모두 `pass` 였다(opus · effort low, 한 번 3초 안팎). 절차 문구는 효과가 없어 두지 않았다. 그래서 눈을 점으로 그리는 펜 담채가 이 결함을 피하는 쪽이다

## Cloudflare 계정 고르기

  - **Cloudflare 계정 고르기** — 키 폴더(`docs/SETUP.md` 「Cloudflare Workers AI — 생성 사진」)의 계정을 이름순으로, 그 계정이 오늘(UTC) 쓴 뉴런 + 한 장(`photo_neurons_per_image`)이 하루 한도(`photo_daily_neurons`)를 넘으면 건너뛴다. 쓴 뉴런은 응답 헤더 `cf-ai-neurons` 를 `photo_calls`(`.claude/rules/db.md` 「SQLite」)에 남겨 더한다. 헤더가 없거나 숫자가 아니면 — 그림을 받았거나 · 5xx 이거나 · 요청을 보낸 뒤 끊겼으면 한 장 값으로, 연결도 못 했거나(연결 실패 · 연결 시간 초과) 4xx(한도 · 키 거부처럼 모델이 돌기 전의 거절)면 0 으로 센다 — 모를 때는 더 세는 쪽으로. 왜: 덜 세면 한도를 넘겨 쓰고(아래 실측), 더 세면 그 계정을 조금 일찍 건너뛸 뿐이다. 429 · 코드 3036(한도)이나 401 · 403(키 거부)이면 그 계정을 이 실행에서 빼고 다음 계정, 429 · 3040(바쁨)이면 `photo_capacity_wait_seconds` 뒤 같은 계정으로 `photo_capacity_retries` 번, 403 · 5035(유료 전용 모델)는 설정 문제로 멈춘다. 고를 계정이 없거나 키 폴더가 비었거나 읽을 수 없으면 그 실행의 남은 사진은 만들지 않고 뺀다 — 글은 그대로 저장한다
    - 왜 스스로 세나: `[실측] 2026-12-03` Cloudflare 는 무료 한도를 넘어도 요청을 거부하지 않았다 — 한 계정이 하루 39.98k / 10k 뉴런까지 200 으로 받았고(Free 플랜, 대시보드 「You have exceeded the Neuron limit of 10,000 for this today. Upgrade your plan」), 3036 은 오지 않았다. 스스로 세지 않으면 무료 한도를 넘겨 쓰고, 어느 계정이 Workers Paid 면 넘은 만큼 과금된다($0.011 / 1,000 뉴런). 그날 앞서 쓴 양이 기록에 없으면(기록 전 사용) `photo_calls` 에 `MANUAL` 행으로 넣는다
    - **무료 계정 여러 개를 돌려 쓰는 것은 사용자가 정했다** — Cloudflare Self-Serve Subscription Agreement(2025-09-12 수정) Section 2.2.1(c) 「access or use the Services in a manner that violates or is intended to circumvent Service-specific usage limits, quotas, or other restrictions」와 Section 8 「we may immediately Suspend or terminate all or part of your use of the Services」에 걸릴 여지를 알렸다(2026-12-03). 「한 사람 한 계정」 문장은 그 문서와 개발자 플랫폼 서비스 약관(2026-09-28)에 없었다. 정지되면 잃는 것은 생성 사진뿐이다 — 글은 사진 없이 저장된다. Claude 계정 여러 개(`.claude/rules/accounts.md` 「계정 고르기」 마지막 줄)와 같은 갈래
    - 키 확인(`docs/SETUP.md` 「Cloudflare Workers AI — 생성 사진」 의 저장 전 확인, `src/blog_auto/images/cloudflare_keys.py`)은 `GET /accounts/{id}/ai/models/search` 로 한다 — 계정 ID 와 Workers AI 읽기 권한을 함께 본다. `[실측] 2026-12-03` 같은 키로 `/user/tokens/verify` 는 200 이지만 계정을 보지 않고, `/accounts/{id}/tokens/verify` 는 401 이었다. 쓰기(Edit) 권한은 보지 않는다 — 대시보드 템플릿 토큰은 Read · Edit 둘이고, 빠졌으면 첫 생성이 거부로 드러낸다(그 응답 모양은 미검증)

## 파일

- 사진 파일은 JPEG 그대로 넣는다 — 에디터 붙여넣기는 파일 확장자로 형식을 정한다(`.claude/rules/naver-editor-input.md` 「입력」)
