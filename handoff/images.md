# 생성 그림 넣기 (여러 세션)

글마다 손그림 수채 일러스트를 2 ~ 3장 넣는 일의 순서 · 결정 · 인계 문서다. 책 기반 개편의 이미지 단계에서 이어졌다(그 인계 문서는 끝나 지웠다 — 대표 이미지 · 요약 · 일정 카드는 `docs/DESIGN.md` §6.1). 이 파일 경로만 받아도 이어서 할 수 있게 쓴다. 「단계」 표의 일이 다 끝나면 남길 것(장치 · 「왜」 · 실측)을 `docs/DESIGN.md` 로 옮기고 이 파일을 지운다.

## 이어 받는 법

1. 읽는다 — `CLAUDE.md`, 이 파일 전체, `docs/DESIGN.md` §1 · §3.1 · §3.4 · §5.1 · §5.2 · §6.1 · §6.2 · §7.2 · §7.5(이미지 붙여넣기 · 「AI 활용 설정」) · §8.1 · §9.1 · §10
2. 이 일의 조사 · 시험 · 판단은 한 세션에 있다 — 세션 ID `4fe3d7d7-59eb-46b3-af1c-8d726229bada`. 기록은 `~/.claude/projects/` 아래 이 저장소 폴더의 `<세션 ID>.jsonl` 이고 그 세션을 돌린 PC 에만 있다. 매우 길어 통째로 읽지 않고 필요한 대목(사용자 답 · `prompts_v5` · `prompts_v6` · `v7_compare` 등)을 찾아 읽는다. 시험 스크립트 · 그림은 그 세션 스크래치패드에 있어 남지 않는다 — 정한 프롬프트는 아래 「프롬프트」에 옮겼다
3. `git log --oneline -8` · `git status` — 커밋 안 된 변경이 있으면 무엇인지 알리고 멈춘다
4. 아래 「단계」 표에서 첫 ⬜ · 🟨 를 고르고, 「다음은 ○○ 입니다. 진행할까요?」로 확인받은 뒤 착수한다

## 지킬 것

- 공개 저장소다 — 개인 값(블로그 ID · 블로그명 · 별명 · 계정 이름 · 내 글 제목)을 적지 않는다(`docs/DESIGN.md` §11)
- 코드를 고치면 계획 승인 → 구현 → `scripts/check.sh` → `/code-review xhigh` 1회 → 다시 `scripts/check.sh`
- Cloudflare 키 값은 보지 않는다 — 채워졌는지는 개수만 센다
- 비용은 Claude 사용량만 — 그림 생성은 Cloudflare 무료 한도 안에서(아래 「사용자 원문」)
- 글쓰기 시험은 포스팅 로직이 바뀌었을 때 임시저장까지 1편, 아직 쓰지 않은 키워드로 — 이미 쓴 키워드면 같은 주제 임시저장 글이 둘 생긴다

## 사용자 원문

- 「되도록 클로드가 직접 만들었으면 좋겠다. 즉, 자동화를 해야 의미가 있으며, 다른 MCP를 이용하거나 API등을 이용해서 무료로 하는것이 목표다. 즉 비용은 클로드만 하도록」(2026-11-29)
- 「나는 포스팅 글에 퀄리티가 있는 사진을 원해. 다만, 무료로 하고싶어」(2026-12-01)
- 「파이썬 파이프라인이나 자동화 과정에서 "Claude" 호출해서 스킬이나 MCP활용도 가능. 다만 퀄리티 상승이 되는경우만」
- 「실사풍 하지말자. 퀄리티가 많이 안좋네 일러스트로 변경하고 오히려 친근하게 만들어보자. 거부감없이」
- 「모든 그람에서 "바로 수채"로 진행하자」

## 정한 것

2026-12-02 사용자(「추천대로」, 실사풍을 시험한 뒤 일러스트로 바꿈):

- **생성 모델은 Cloudflare Workers AI 의 FLUX.2 klein 4B**(`@cf/black-forest-labs/flux-2-klein-4b`) — 하루 무료 10,000 뉴런(00:00 UTC = 한국 오전 9시에 다시 참), 1024² 한 장 104.2 뉴런(공식 단가 — 출력 512² 타일당 26.05 — 로 계산하면 하루 95장). 가중치 Apache 2.0, Cloudflare 약관상 출력물 권리는 사용자(「조사 기록」)
  - 비싼 모델(Phoenix · Lucid Origin · FLUX.2 dev)은 하루 3 ~ 4장이라 쓰지 않는다 — 하루 2 ~ 3편 × 글당 2 ~ 3장을 채우지 못한다(사용자 「비싼모델 사용할 필요가 있을까?」). FLUX.1 schnell 은 싸지만(57.6 ~ 96 뉴런) 시험하지 않았다 — 사용자가 klein 만 보기로 했다
  - 이 맥에서 직접 생성(mflux · M4 16GB)은 Cloudflare 가 모자랄 때만 다시 본다(설치 승인 필요 — 이름이 비슷한 `mflux-streamlit` 0.0.3 · 0.0.4 가 2026-06 악성 코드였다)
  - 뺀 것: Pollinations(약관을 찾지 못함 · 생성물이 30일 공개), NVIDIA(무료는 시험 용도만), Gemini · OpenAI · Together · Hugging Face · Replicate(무료 없음 — 「조사 기록」)
- **그림체는 손그림 수채(gouache · watercolor 동화책풍), 모든 그림을 바로 수채로 그린다** — 시안(말랑한 3D · 플랫 벡터 · 손그림 수채)에서 사용자가 골랐다
  - 실사풍은 쓰지 않는다(사용자 — 품질). `docs/DESIGN.md` §1 「사진형(실사) 이미지 생성은 하지 않는다」
  - 실사를 먼저 만들고 그것을 참조로 수채를 다시 그리는 2단계는 쓰지 않는다(사용자 「큰차이 없는거 같아」) — `[실측] 2026-12-02` 9주제 비교에서 음식 생김새(방어)는 정확해졌지만 사람 · 장면은 «사진에 수채 필터» 느낌으로 배경이 복잡해지고, 밤 축제가 낮처럼 밝아졌고, 실사의 문제(사람 한 명 더 · 가방의 캐릭터 그림)가 따라왔다
  - 브랜드 수첩 캐릭터는 넣지 않는다(사용자) — 프로필을 참조 그림으로 넣으면 생김새는 그대로였지만 자세 · 연필까지 거의 그대로였다
- **영화 · OTT 글은 작품을 그리지 않는다** — 포스터 · 장면 · 인물 · 배우 · 로고 · OTT 화면 대신 «보는 장면 + 장르 분위기»: 극장 개봉작은 극장 좌석과 화면의 장르 풍경(듄이면 사막), OTT 공개작은 집 소파에서 TV. 작품 이름 · 날짜는 대표 이미지(글자 카드)가 맡는다
  - 왜: 포스터 · 장면을 AI 로 다시 그려도 2차적 저작물이고, 배우 초상권 · OTT 로고 상표, 공식 그림으로 오인될 위험(BFL 약관 1.3(m) 「create, use or distribute Output in a fraudulent or misleading way」 금지)
- **참조 그림을 넣지 않는다** — 웹 사진 · 포스터 · 관광정보 사진을 다시 그려도 2차적 저작물(책 부록 B 17 — 무단 이미지), 관광정보 사진은 3유형(변경 금지). `[실측] 2026-12-02` 참조를 넣으면 구도 · 배경을 거의 그대로 따라 그려(축제 · 캐릭터 · 2단계 시험) 같은 사진을 쓰는 블로그와 닮는다(B 8 — 공용 이미지 중복)
- **실제 장소 · 인물 · 사건은 알아볼 수 있게 그리지 않는다** — 축제 글도 그 장소로 알아볼 풍경이 아니라 가까운 장면(등불 · 손잡은 가족 · 음식). `[실측] 2026-12-02` 실사 시험의 축제 그림이 실제 하천 산책로처럼 보였다
- **확인은 최종 그림을 한 번** — 만든 뒤 Claude 가 그림을 보고 판정(깨진 글자 · 가짜 로고 · 화가 서명 같은 낙서 · 내용 불일치 · 음식 생김새 · 실제 장소 · 기존 캐릭터와 닮음) → 다시 만들기, 끝내 안 되면 그 그림만 빼고 저장. 왜 한 번인가: 생성은 무료 한도라 다시 만들어도 비용이 없고, 확인은 Claude 사용량이라 줄이는 쪽이 싸다
- **글당 이미지** — 코드 카드(대표 · 요약 · 일정 — `docs/DESIGN.md` §6.1) + 생성 그림 2 ~ 3. 대표 이미지는 지금의 글자 카드 그대로(아래 점검)
- **대표 이미지 점검 — 고칠 것 없음** — `[실측] 2026-12-02` `docs/DESIGN.md` §6.1 에 옮겼다
- **공공 사진(관광정보)은 쓰지 않는다** — `[실측] 2026-12-02` 녹화 응답(`tests/fixtures/season/`) 52건 모두 `cpyrhtDivCd` 가 `Type3`(공공누리 3유형 · 출처 표시 · 변경 금지)라 부록 B 13(「밝기, 크기, 구도 조정」 · 「글자 추가나 재편집」)처럼 바꿔 쓸 수 없고 B 8 의 중복을 피하지 못한다
- **에디터 「AI 활용 설정」은 생성 그림에 켠다** — 지금 일러스트(SVG)만 켜는 길과 같다(`docs/DESIGN.md` §7.2)

## 프롬프트

`[실측] 2026-12-02` klein 4B 시험 88장(실사 · 일러스트 14 → 글 주제를 넣은 실사 14 → 고친 실사 5 → 그림체 셋 × 7 + 브랜드 캐릭터 참조 3 → 수채 다듬기 11 → 고친 수채 2 → 2단계 비교 실사 9 · 수채 9), 장당 5 ~ 17초, 88번 모두 200 응답. 근거 문서는 「조사 기록」의 BFL 가이드.

- 영어 산문 30 ~ 80단어. 그림 종류 · 기법을 맨 앞에 → 주제 · 동작 → 장소 → 빛 → 구도, 끝에 그림체 꼬리를 모든 그림에 똑같이 붙인다 — 앞머리를 뒤에 두니 극장 장면만 실사처럼 그려졌다
  - 앞머리: `A hand-painted gouache and watercolor storybook illustration of …`
  - 그림체 꼬리:
    ```
    Soft visible brush strokes, gentle paper texture and slightly uneven painted edges, cozy palette of warm cream, soft coral, mustard yellow, sage green and warm brown, gentle diffused light, heartwarming friendly mood, simple uncluttered composition with generous empty space on a warm cream background.
    ```
- 사람에게 한국 단서를 적는다(「Korean woman in her thirties with shoulder-length black hair」) — 빼면 서양인처럼 그려졌다. 일러스트는 사람 얼굴을 그려도 어색하지 않았다. 동작은 구체적으로(「walking hand in hand with her mother」 — 「holding a parent's hand」는 허공에 손 하나가 떠 있었다)
- 상표가 붙는 물건(비행기 · 차 · 병)은 「plain all-white … unmarked tail」 · 「plain unlabeled glass jar」 — 꿀병에 「HONEY」, 비행기 꼬리에 항공사 같은 무늬가 나왔다
- 글자가 생기는 물건(달력 · 서류 · 표 · 포장 · 간판 · 지폐 · 동전 앞면 · 화면 글자)은 피하고, 꼭 있으면 「plain unprinted · blank」 — 실사 시험에서 달력에 「January 2024」(틀린 해), 컵에 「MARKET HOT CHOC」가 나왔다. 동전은 「smooth blank faces」를 써도 앞면 무늬가 나와 클로즈업을 피한다
- 부정문(「no text」)을 쓰지 않는다 — FLUX 는 부정 프롬프트가 없고 부정은 오히려 그것을 그리게 할 수 있다. 원하는 모습을 쓴다(「clean surfaces」 · 「blank」)
- 조명 장비 이름(「softbox」)을 쓰지 않고 빛의 효과로 — 장비가 그림에 나왔다
- 한국 단서(밥 · 김치 · 초장 · 보자기에 싼 선물 · 낮은 산 · 논)를 적는다 — 서양식 상차림 · 시골길이 한국식으로 바뀌었다
- 음식 · 사물의 생김새는 프롬프트만으로 다 막지 못한다 — 수채에서는 방어를 「pale pinkish white with a dark red stripe」로 써도 햄처럼 나왔다. 확인 단계가 본다
- 수채화풍은 구석에 화가 서명 같은 작은 낙서가 생길 수 있다(1장) — 확인 단계가 본다
- 보기(시험에서 고른 것, 꼬리는 생략):
  - 극장 개봉작: `A hand-painted gouache and watercolor storybook illustration of a Korean couple seen from behind, sitting in comfy red seats of a cinema and sharing a big striped popcorn bucket, the wide screen in front of them painted with a vast golden desert of rolling sand dunes under a hazy orange sky. Everything in the scene, the seats, walls and screen, is painted in the same loose watercolor style.`
  - OTT 공개작: `… of a cozy living room at night, a young Korean couple wrapped in a soft knit blanket on a sofa, a bowl of tangerines and two mugs of hot cocoa on the low table, their faces lit by the warm glow of a large TV screen showing soft abstract colors.`
  - 환율 · 여행: `… of a cheerful young Korean man with a small yellow rolling suitcase and a backpack standing at a tall airport window, looking out at a plain all-white airplane with an unmarked white tail under a clear winter sky.`
  - 축제: `… of a little Korean girl in a cream puffy winter coat and a red knit hat walking hand in hand with her mother along a stone path at night, both looking up in wonder at glowing pink and amber lanterns shaped like lotus flowers and cranes hanging overhead.`
  - 정책 · 지원금: `… of a smiling Korean woman in her thirties with shoulder-length black hair, wearing a coral knit sweater, opening a small gift box filled with orange dried persimmons and a plain unlabeled glass jar of golden honey at a wooden kitchen table, a small red heart floating above the box.`

## 단계

| # | 일 | 상태 | 메모 |
| --- | --- | --- | --- |
| 1 | 구현 계획 — 고칠 파일 · 단계 · 검증, 아래 「구현 때 정할 것」 | ⬜ | |
| 2 | 구현 — Cloudflare 호출(주입 가능한 인터페이스 · 테스트는 가짜) · 작성 프롬프트의 그림 블록 · 그림 확인 AI · 실패 알림 · 「AI 활용 설정」 · 설정 · 테스트. 코드가 키 이름을 받은 직후 아래 「시험 키 옮기기」 | ⬜ | |
| 3 | 시험 임시저장 1편 — 아직 쓰지 않은 키워드. 그림이 에디터에 올라갔는지, 「AI 활용 설정」, 저장 전 대조, 사람이 볼 것이 있었으면 실패 알림이 왔는지 사람에게 묻는다 | ⬜ | |
| 4 | 다음 묶음 고르기 — 아래 「다음 묶음 후보」 | ⬜ | |
| 5 | 마무리 — 장치 · 「왜」 · 실측을 `docs/DESIGN.md` §6.1 등으로 옮기고 이 파일을 지운다. 시험 키 파일이 남았으면 지운다 | ⬜ | |

## 구현 때 정할 것

- 그림 프롬프트를 누가 쓰나 — 추천: 작성 AI 가 그림 블록에 영어 프롬프트를 쓴다(지금 일러스트 블록 `kind: "illustration"` 과 같은 길, `docs/DESIGN.md` §6.1). 위 「프롬프트」 규칙을 작성 프롬프트에 넣는다
- 지금의 SVG 일러스트(`claude -p` 가 그림)를 생성 수채로 바꿀지 · 함께 둘지
- 그림 확인 AI 의 모델 · 비용(재서 정한다) · 다시 만들기 상한. 그림을 보는 호출이라 `claude -p` 가 그림 파일을 읽는 길(도구 · 권한, `docs/DESIGN.md` §3.1 의 격리)을 먼저 확인한다
- Cloudflare 가 실패하면(한도 · 인증 · 네트워크) 생성 그림만 빼고 저장하고 실패 알림 — 매번 부르는 API 라 로그와 텔레그램(`docs/DESIGN.md` §8.1 원칙). 무료 한도를 넘었을 때의 응답 모양은 미검증 — 실패 갈래(§10)에 어떻게 넣을지 그때 잰다
- 키 이름(가안 `CLOUDFLARE_ACCOUNT_ID` · `CLOUDFLARE_API_TOKEN`)과 설정 키(모델 · 크기 · 글당 장수 · 다시 만들기 상한), `blog doctor` 의 키 점검, `docs/SETUP.md` 에 가입 · 토큰 안내
- 그림 속 핵심 내용은 본문 글자로도 쓴다(네이버 검색 가이드의 「읽기 쉬운 구조」 — 2차 정리로만 확인)

## 시험 키 옮기기 · 정리 (반드시)

- 시험 키는 `~/.blog-auto/image-test.env`(권한 600, `CF_ACCOUNT_ID` · `CF_API_TOKEN` 두 줄). Cloudflare 토큰 이름 「blog-auto-image」, 권한은 Account · Workers AI 의 Read · Edit 뿐
- 저장소 `.env` 로는 **코드가 키 이름을 받은 뒤에** 옮긴다 — 그 전에 넣으면 설정 검사가 「알 수 없는 키입니다」로 모든 `blog` 명령(밤의 예약 실행 포함)의 시작을 거부한다(`src/blog_auto/config.py`). 옮기는 한 줄(키 이름은 계획에서 정한 것으로 바꾼다) — 값은 화면에 나오지 않고, `2` 가 나온 뒤에만 시험 파일을 지운다:
  ```
  ( set -e; . ~/.blog-auto/image-test.env; printf 'CLOUDFLARE_ACCOUNT_ID=%s\nCLOUDFLARE_API_TOKEN=%s\n' "$CF_ACCOUNT_ID" "$CF_API_TOKEN" >> .env ) && grep -c '^CLOUDFLARE_[A-Z_]*=.\+' .env && rm ~/.blog-auto/image-test.env
  ```
- 생성 그림을 그만 쓰게 되면 키 파일 · `.env` 의 두 줄을 지우고, 사람이 Cloudflare 대시보드에서 토큰을 폐기(Revoke)한다

## 다음 묶음 후보 (단계 4)

- GIF — 카드 프레임을 이어 붙인다. 먼저 볼 것: 에디터가 GIF 를 `File` 붙여넣기(`docs/DESIGN.md` §7.5)로 받아 움직이게 두는지, 크기 · 길이 상한, 영상으로 바뀌는지(모두 미검증 — 사람이 에디터에 한 장 붙여 보기). 책: 3 ~ 5초, 「길이가 길어지거나 용량이 커지면 블로그에 업로드되지 않는 경우도」. 만드는 도구는 Pillow — 지금은 matplotlib 을 거쳐 `uv.lock` 에만 있고 직접 쓰는 곳이 없어, 쓰려면 직접 의존성으로 들이는 것을 검토 항목과 함께 제안한다
- 코드 카드 더하기 — 체크리스트 · 단계 · 비교(요약 · 일정 카드와 같은 길 `templates/card.html`)

## 조사 기록

`[실측] 2026-12-02` 공식 문서(조사 도구로 연 것). 네이버 블로그 · 도움말 도메인은 조사 도구에서 열리지 않아, 네이버 화면은 사람이 보낸 캡처로 본다.

- Cloudflare Workers AI
  - [요금](https://developers.cloudflare.com/workers-ai/platform/pricing/)(2026-11-18 수정): 「a total of 10,000 Neurons per day at no charge」, 「All limits reset daily at 00:00 UTC」, 넘으면 유료 플랜 $0.011 / 1,000 뉴런. 1024² 한 장 — FLUX.1 schnell 4단계 57.6 · 8단계 96, FLUX.2 klein 4B 104.2(입력 그림은 512² 타일당 5.37 더), klein 9B 1,363.64, FLUX.2 dev 20단계 3,000, Lucid Origin 20단계 2,784, Phoenix 25단계 2,370(단가로 계산). 무료 플랜에 카드가 필요한지는 문서에 없었다 — 사람이 가입하면서 카드를 요구받았다는 말은 없었다(미검증)
  - 모델 목록에서 SD 계열 넷과 DreamShaper 는 「Deprecated 11/20/2026」
  - [REST 시작](https://developers.cloudflare.com/workers-ai/get-started/rest-api/): `POST https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/ai/run/{model}`, `Authorization: Bearer`. 대시보드 Workers AI 화면의 「REST API」 → 「Create a Workers AI API Token」(토큰 권한 Workers AI Read · Edit)
  - klein 4B 요청은 multipart form(`prompt` · `width` · `height`, 참조 그림은 `input_image_0` ~ `3`), 단계 수는 4 로 고정, 응답은 JSON 의 base64 그림(JPEG 1024², `[실측]` 첫 요청부터 200). Phoenix 는 JSON 요청에 날 JPEG 응답이 온다
  - [서비스 약관](https://www.cloudflare.com/service-specific-terms-developer-platform/)(2026-09-28): 「you retain all applicable intellectual property … in Inputs and Outputs」, 「Cloudflare does not use any Customer Content to train generative AI tools」, 모델은 제삼자 제품이라 제공사 약관이 걸릴 수 있다
- 모델 라이선스(Hugging Face 모델 카드): [FLUX.1-schnell](https://huggingface.co/black-forest-labs/FLUX.1-schnell) · [FLUX.2-klein-4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) Apache 2.0(상업 이용 가능), [FLUX.2-klein-9B](https://huggingface.co/black-forest-labs/FLUX.2-klein-9B) FLUX Non-Commercial License, [Z-Image-Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) apache-2.0(메타데이터만). [BFL 약관](https://bfl.ai/legal/terms-of-service)(2026-08-01): 출력물 소유를 주장하지 않음, 오해를 부르는 사용 금지(1.3(m)), AI 표시를 지우지 말 것(1.3(p)). Leonardo 약관은 403 으로 열지 못했다(미검증)
- 뺀 서비스 — [Gemini API 요금](https://aistudio.google.com/docs/pricing): 이미지 모델 무료 등급 「Not available」(Nano Banana 2 1K $0.067). [Together](https://docs.together.ai/docs/billing): 무료 체험 없음 · 처음 $15 이상 구매, 무료 FLUX 엔드포인트는 2025-12-23 지원 종료([목록](https://docs.together.ai/docs/deprecations)). [Hugging Face](https://huggingface.co/docs/inference-providers/pricing): 무료 회원 달마다 크레딧 「None」. [Replicate](https://replicate.com/pricing): 일부 모델만 잠깐 무료 뒤 결제 등록. [NVIDIA](https://forums.developer.nvidia.com/t/nvidia-nim-faq/300317): 「prototyping, research, development and testing purposes only」. [Pollinations](https://github.com/pollinations/pollinations): 키 없으면 401, 저장된 생성물은 「unlisted but publicly readable … retention is 30 days」, 약관 페이지를 찾지 못했다
- 무료 사진 API 는 쓰지 않는다(2026-11-29 조사) — 픽사베이는 내려받아 쓰기는 되지만 영구 핫링크 · 대량 자동 다운로드를 금지하고, 언스플래쉬는 API 가이드라인이 핫링크(다시 올리기 금지)와 사진가 표시를 요구해 네이버에 올리는 자동화와 맞지 않는다
- 프롬프트 가이드(BFL): [FLUX.2](https://docs.bfl.ai/guides/prompting_guide_flux2)(중요한 것을 앞에 · 30 ~ 80단어), [부정 프롬프트](https://docs.bfl.ai/guides/prompting_guide_t2i_negative)(「FLUX models don't support negative prompts」), [스타일](https://docs.bfl.ai/guides/prompting_unified_style) · [작성](https://docs.bfl.ai/guides/prompting_unified_building)(「highly detailed」 같은 품질 낱말 대신 구체적으로). klein 전용 가이드 페이지는 404 였다
