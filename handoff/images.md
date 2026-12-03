# 생성 그림 넣기 (여러 세션)

글마다 생성 사진(실사 — Cloudflare Workers AI 의 FLUX.2 dev, 2026-12-03 수채 일러스트에서 바꿈)을 2 ~ 3장 넣는 일의 순서 · 결정 · 인계 문서다. 지금 동작의 정본은 `docs/DESIGN.md` §6.1 「생성 사진」이다. 책 기반 개편의 이미지 단계에서 이어졌다(그 인계 문서는 끝나 지웠다 — 대표 이미지 · 요약 · 일정 카드는 `docs/DESIGN.md` §6.1). 이 파일 경로만 받아도 이어서 할 수 있게 쓴다. 「단계」 표의 일이 다 끝나면 남길 것(장치 · 「왜」 · 실측)을 `docs/DESIGN.md` 로 옮기고 이 파일을 지운다.

## 이어 받는 법

1. 읽는다 — `CLAUDE.md`, 이 파일 전체, `docs/DESIGN.md` §1 · §3.1 · §3.4 · §5.1 · §5.2 · §6.1 · §6.2 · §7.2 · §7.5(이미지 붙여넣기 · 「AI 활용 설정」) · §8.1 · §9.1 · §10
2. 이 일의 조사 · 시험 · 판단은 한 세션에 있다 — 세션 ID `4fe3d7d7-59eb-46b3-af1c-8d726229bada`. 기록은 `~/.claude/projects/` 아래 이 저장소 폴더의 `<세션 ID>.jsonl` 이고 그 세션을 돌린 PC 에만 있다. 매우 길어 통째로 읽지 않고 필요한 대목(사용자 답 · `prompts_v5` · `prompts_v6` · `v7_compare` 등)을 찾아 읽는다. 시험 스크립트 · 그림은 그 세션 스크래치패드에 있어 남지 않는다 — 정한 프롬프트는 아래 「프롬프트」에 옮겼다. 2026-12-03 의 비싼 모델 조사 · 계정 6개 결정 · 키 저장은 세션 `1775acbd-fec9-4f1f-85ea-d56532524a6d`(같은 폴더)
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

2026-12-03 사용자 — Cloudflare 무료 계정을 5개 더 만들어(기존 포함 6개) 비싼 모델을 다시 시험한다:

- **Cloudflare 계정 6개를 돌려 쓴다** — 하루 무료 한도가 찬 계정(429 · 내부 코드 3036)은 건너뛰고 다음 계정으로. 기존 계정도 넣는다
  - 약관 위험을 알리고 사용자가 정했다 — Self-Serve Subscription Agreement(2025-09-12 수정) §2.2.1(c) 「access or use the Services in a manner that violates or is intended to circumvent Service-specific usage limits, quotas, or other restrictions」, §8 「we may immediately Suspend or terminate all or part of your use of the Services」. 무료 한도를 늘리려고 계정을 돌려 쓰는 것은 «할당량 우회 의도»로 읽힐 수 있다. 「한 사람 한 계정」 문장은 그 문서 · 개발자 플랫폼 서비스 약관(2026-09-28)에 없었고, §2.2.1(e) 는 스크립트로 계정을 «만드는» 것이다. Claude 계정 여러 개와 같은 갈래(`docs/DESIGN.md` §3.5 마지막 줄) — 마무리 때 그 장치의 「왜」로 옮긴다
- **비싼 모델 셋(FLUX.2 dev · Lucid Origin · Phoenix 1.0)을 다시 시험한다** — 아래 「비싼 모델은 쓰지 않는다」의 전제(계정 1개 · 하루 3 ~ 4장)가 바뀌었다. 6계정이면 하루 dev 18 · Lucid 18 · Phoenix 24장(단가로 계산)
- **실사도 시험한다**(사용자 「둘다해보는것도 나쁘지 않을거 같아」) — 실사가 이기면 `docs/DESIGN.md` §1 을 고친다. 「실제 장소 · 인물 · 사건은 알아볼 수 있게 그리지 않는다」는 품질이 아닌 까닭(허위로 오인)이라 그대로
- **시험은 2주제 × 실사 · 수채 × 3모델 + klein 기준 = 16장**(계정 4개 몫) — 남는 2계정으로 오늘 시험 임시저장. 비교표는 모델 이름을 보이게 둔다(사용자 「모델 이름 가리지 말것」)
- **키는 `.env` 가 아니라 키 폴더 `~/.blog-auto/keys/cloudflare/<가입 이메일>`**(`scripts/save-cloudflare-key.sh`, `docs/SETUP.md` §12) — 계정 이름은 가입한 이메일(사용자 「그래야 내가 구분 가능해」). 이메일은 개인 값이라 전체 검사가 찾는다
- **그림 확인 단계는 구현 초반에 `claude -p` 가 그림을 받는 길(도구 · 표준 입력)을 먼저 재서**, 되면 이번 구현에 넣고 안 되면 다음 단계로 미룬다 — 그동안은 발행 전에 사람이 그림을 본다
  - `[실측] 2026-12-03` 표준 입력 길이 된다 — `--input-format stream-json` 으로 user 메시지에 base64 그림 블록 + 글 블록을 넣고 `--tools ""` · `--json-schema` 를 함께 썼다. Lucid 실사의 그릇 글자(「nicbve afto」)를 찾았고 dev 실사를 「방어회 … 글자 없음」으로 읽었다. 한 번에 2.7 ~ 3.7초 · 0.018 ~ 0.032 USD(opus, effort low) — 그래서 이번 구현에 넣는다

시험(16장) 뒤 2026-12-03 사용자 — 「언급 없는 것은 추천대로」:

- **모델은 FLUX.2 dev**(`@cf/black-forest-labs/flux-2-dev`, 20단계) — 글자 · 서명 결함 0/4, 음식이 가장 정확, 출력물 권리 근거가 가장 분명(「조사 기록」 시험). 아래 2026-12-02 의 klein 결정과 「비싼 모델은 쓰지 않는다」를 바꾼다
- **그림체는 실사**(사용자 「실사로 진행」) — 아래 2026-12-02 의 「실사풍은 쓰지 않는다」 · 「모든 그림을 바로 수채로」와 `docs/DESIGN.md` §1 을 바꾼다. 실사를 안 쓰던 까닭 중 품질은 dev 로 사라졌고, 남은 위험(직접 찍은 사진 · 실제 장소로 오인)은 알리고 정했다 — 「실제 장소 · 인물 · 사건은 알아볼 수 있게 그리지 않는다」와 「AI 활용 설정」은 그대로
- **Cloudflare 는 무료 한도를 넘어도 요청을 거부하지 않는다** — `[실측] 2026-12-03` 1번 계정 대시보드(사용자 캡처): 「Neurons used today: 39.98k/10k」, 「You have exceeded the Neuron limit of 10,000 for this today. Upgrade your plan」(Free 플랜). 모델별 lucid-origin 14.98k · phoenix-1.0 12.48k · flux-2-dev 12k · klein 521 — dev · klein 은 단가 계산과 같고, Leonardo 둘은 계산보다 약 30% 많았다. 그래서 계정 고르기는 3036 을 기다리지 않고 응답 머리 `cf-ai-neurons` 를 계정마다 UTC 하루치로 더해 한도에 닿기 전에 다음 계정으로 넘긴다

2026-12-02 사용자(「추천대로」, 실사풍을 시험한 뒤 일러스트로 바꿈):

- **생성 모델은 Cloudflare Workers AI 의 FLUX.2 klein 4B**(`@cf/black-forest-labs/flux-2-klein-4b`) — 2026-12-03 비싼 모델과 다시 견준다(위). 하루 무료 10,000 뉴런(00:00 UTC = 한국 오전 9시에 다시 참), 1024² 한 장 104.2 뉴런(공식 단가 — 출력 512² 타일당 26.05 — 로 계산하면 하루 95장). 가중치 Apache 2.0, Cloudflare 약관상 출력물 권리는 사용자(「조사 기록」)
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

> 2026-12-03 실사로 바뀌어 지금의 정본은 코드 쪽이다 — 촬영 · 색감 문구는 `agent/prompts/photo.md`, 장면 문장 규칙은 `agent/prompts/write.md` 「생성 사진」, 확인 기준은 `agent/prompts/photo_check.md`. 아래는 수채 시험(klein) 때의 기록이다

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
| 1 | 키 저장 — `scripts/save-cloudflare-key.sh` · 키 폴더 · 개인 값 검사, 기존 시험 키를 옮기고 사람이 새 5계정을 저장 (아래 「키 저장 · 정리」). 끝난 조건: 키 폴더에 6계정 · `~/.blog-auto/image-test.env` 가 없다 | ✅ | 2026-12-03 6계정 저장(권한 600 · 형식 통과), 시험 키는 옮긴 뒤 지움 |
| 2 | 비싼 모델 시험 16장 — 시험 스크립트는 세션 스크래치패드, 키 폴더의 계정을 이름순으로 쓰고 3036 이면 다음 계정. 비교표(모델 이름 보임) · 장마다 판정 · 시간 · 오류 원문. 3036 응답 원문은 `docs/DESIGN.md` §10 용 `[실측]` 으로 남긴다 | ✅ | 결과는 아래 「조사 기록」 `[실측] 2026-12-03` 시험. 3036 은 나오지 않았다 — 1번 계정이 16장을 다 받았다 |
| 3 | 모델 · 그림체 고르기 → 구현 계획 — 고칠 파일 · 단계 · 검증, 아래 「구현 때 정할 것」 | ✅ | 2026-12-03 계획 승인(4:3 · SVG 일러스트 그대로 · 확인 opus effort low · 다시 만들기 2번 · 1번 계정 그날 사용량을 `photo_calls` 에 넣기) |
| 4 | 구현 — Cloudflare 호출(주입 가능한 인터페이스 · 테스트는 가짜) · 계정 순환 · 작성 프롬프트의 그림 블록 · 그림 확인 AI(위 「정한 것」 2026-12-03) · 실패 알림 · 「AI 활용 설정」 · 설정 · 테스트 | ✅ | 2026-12-03 코드 · 테스트 · 문서(`docs/DESIGN.md` §6.1 등), 코드 리뷰 1회 · 수정분 검증 2회. 실제 DB 에 V15 적용(앞서 `data/backups/blog-20261203-104553.db`), 1번 계정 그날 사용량 39,980 을 `MANUAL` 행으로. 실측 1장 — 1024×768 · 20단계 2,250 뉴런, 확인 호출 4.1초 · 0.044 USD(그 1장은 곶감이 생감으로 보여 「다시」 판정) |
| 5 | 시험 임시저장 1편 — 아직 쓰지 않은 키워드. 그림이 에디터에 올라갔는지, 「AI 활용 설정」, 저장 전 대조, 사람이 볼 것이 있었으면 실패 알림이 왔는지 사람에게 묻는다 | ✅ | 2026-12-03 `blog write --pick 1` 이 글 패키지(`runs/20261203-1049-17fd/post-01-k966`, 생성 사진 2장 — 확인 첫 번에 통과 · 장당 2,250 뉴런, Claude 3.41 USD)를 만들었고 임시저장은 두 번 실패해 고쳤다 — ① 업로드 대기가 모든 그림 주소를 셌는데 화면에서 멀어진 그림이 빈 SVG 로 바뀌어 60초를 넘김 → 새 그림만 봄, ② 열린 채인 스티커 패널이 넓은 사진의 「AI 활용 설정」 토글을 덮음 → 마무리 전에 「팝업 닫기」(둘 다 `docs/DESIGN.md` §7.5). `blog save --confirm` 으로 다시 저장(`runs/20261203-1115-a2af`) — 저장 전 대조 차이 0, 사람 y 뒤 임시저장. JPEG 업로드 `[실측]` 확인. **사람 확인 남음** — 에디터 「임시저장된 글 보기」에서 사진 두 장의 자리 · 「AI 활용 설정」 표시를 봤는지 사람에게 묻는다. 발행 전 글 내용 두 가지도 알렸다(본문 「2026년 12월 3일 확인 기준」 — 기준일은 월까지만(§5.2), 발행 창 글 주제가 「국내여행」 — 「시즌 · 일정」 카테고리의 주제분류 값) |
| 6 | 다음 묶음 고르기 — 아래 「다음 묶음 후보」 | ⬜ | |
| 7 | 마무리 — 장치 · 「왜」 · 실측을 `docs/DESIGN.md` §6.1 등으로 옮기고 이 파일을 지운다 | ⬜ | |

## 구현 때 정할 것

> 2026-12-03 계획 승인으로 모두 정했다 — 장치는 `docs/DESIGN.md` §6.1 「생성 사진」. 아래는 그때의 질문 목록이다

- 그림 프롬프트를 누가 쓰나 — 추천: 작성 AI 가 그림 블록에 영어 프롬프트를 쓴다(지금 일러스트 블록 `kind: "illustration"` 과 같은 길, `docs/DESIGN.md` §6.1). 위 「프롬프트」 규칙을 작성 프롬프트에 넣는다
- 지금의 SVG 일러스트(`claude -p` 가 그리는 개념도, `illustration_max`)를 생성 그림으로 바꿀지 · 함께 둘지 · 글당 장수
- 그림 확인 AI 의 모델 · 비용(재서 정한다) · 다시 만들기 상한. 그림을 보는 호출이라 `claude -p` 가 그림 파일을 읽는 길(도구 · 권한, `docs/DESIGN.md` §3.1 의 격리)을 먼저 확인한다
- Cloudflare 가 실패하면(한도 · 인증 · 네트워크) 생성 그림만 빼고 저장하고 실패 알림 — 매번 부르는 API 라 로그와 텔레그램(`docs/DESIGN.md` §8.1 원칙). 무료 한도를 넘었을 때의 응답 모양은 미검증 — 실패 갈래(§10)에 어떻게 넣을지 그때 잰다
- 설정 키(모델 · 크기 · 단계 수 · guidance · 글당 장수 · 다시 만들기 상한), `blog doctor` 의 키 점검(키 폴더의 계정 수 · 권한 · 형식). 키는 키 폴더에서 읽는다(`src/blog_auto/images/cloudflare_keys.py`) — 토큰을 마스킹 목록(`docs/DESIGN.md` §11)에 넣는다
- Lucid Origin 은 크기를 꼭 적는다 — 기본 1120² 은 512 배수가 아니라 타일 세는 법이 문서에 없다(올림이면 9타일 · 5,724 뉴런)
- 에디터 붙여넣기는 `image/png` 로 고정이다(`src/blog_auto/publisher/editor.py`) — Cloudflare 응답은 JPEG 라 PNG 로 바꿔 저장 경로를 그대로 두거나 MIME 을 파일에 맞춘다
- 그림 속 핵심 내용은 본문 글자로도 쓴다(네이버 검색 가이드의 「읽기 쉬운 구조」 — 2차 정리로만 확인)

## 키 저장 · 정리 (반드시)

- 계정마다 `scripts/save-cloudflare-key.sh <가입 이메일>`(`docs/SETUP.md` §12) — 키 폴더 `~/.blog-auto/keys/cloudflare/` 에 권한 600, 꼴은 `CF_ACCOUNT_ID` · `CF_API_TOKEN` 두 줄. 저장 전에 Cloudflare 에 물어 받아들일 때만 쓴다
- 기존 시험 키 `~/.blog-auto/image-test.env`(같은 두 줄, Cloudflare 토큰 이름 「blog-auto-image」)는 같은 스크립트에 파이프로 넣어 옮기고(값이 화면 · 명령 줄에 나오지 않음), 저장을 확인한 뒤에만 지운다:
  ```
  ( set -e; . ~/.blog-auto/image-test.env; printf '%s\n%s\n' "$CF_ACCOUNT_ID" "$CF_API_TOKEN" ) | scripts/save-cloudflare-key.sh <가입 이메일> && grep -c '^CF_[A-Z_]*=.\+' ~/.blog-auto/keys/cloudflare/<가입 이메일> && rm ~/.blog-auto/image-test.env
  ```
- 생성 그림을 그만 쓰게 되면 키 폴더를 지우고, 사람이 Cloudflare 대시보드에서 계정마다 토큰을 폐기한다

## 다음 묶음 후보 (단계 6)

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
- `[실측] 2026-12-03` 비싼 모델 셋 — 공식 문서(조사 도구 · Context7)
  - 모델 페이지([flux-2-dev](https://developers.cloudflare.com/workers-ai/models/flux-2-dev/) · [lucid-origin](https://developers.cloudflare.com/workers-ai/models/lucid-origin/) · [phoenix-1.0](https://developers.cloudflare.com/workers-ai/models/phoenix-1.0/)): 셋 다 「Partner」 · 「Zero data retention」, 유료 전용 표시 없음. FLUX.2 dev 「highly realistic and detailed images」 — multipart, `steps` · `guidance` · `width` · `height`(256 ~ 1920) · `seed`, 단계 기본값은 문서에 없음, 응답 base64 `image`. Lucid Origin 「most adaptable and prompt-responsive model」 — JSON, `guidance` 기본 4.5(0 ~ 10) · `num_steps`(1 ~ 40, 기본값 없음) · 크기 기본 1120, 부정 프롬프트 없음, 응답 base64 `image`. Phoenix 1.0 「exceptional prompt adherence and coherent text」 — JSON, `guidance` 기본 2(2 ~ 10) · `num_steps` 기본 25(1 ~ 50) · `negative_prompt` 있음
  - [Cloudflare 블로그](https://blog.cloudflare.com/workers-ai-partner-models/)(2025-08-27): Phoenix 「excelling at things like text rendering and prompt coherence」, Lucid Origin 「great at generating photorealistic images」, 25단계 1024² 에 4.89초 · 4.38초
  - 단가([가격](https://developers.cloudflare.com/workers-ai/platform/pricing/)): FLUX.2 dev 출력 512² 타일 · 단계마다 37.50, Lucid Origin 타일 636 + 단계 12, Phoenix 타일 530 + 단계 10 → 1024² 한 장 dev 20단계 3,000 · Lucid 25단계 2,844 · Phoenix 25단계 2,370. 시험 한 조합(주제 × 그림체)의 셋 + klein 하나 = 8,318 로 계정 하나
  - [오류](https://developers.cloudflare.com/workers-ai/platform/errors/): 한도 소진은 HTTP 429 · 내부 코드 3036 「You have used up your daily free allocation of 10,000 neurons」, 같은 429 인 3040 은 「Capacity temporarily exceeded」 — 내부 코드로 가른다. 유료 전용 모델은 403 · 5035
  - 출력물 권리: FLUX.2 dev 모델 페이지는 klein 과 같은 BFL 약관을 걸고, 가중치 라이선스([FLUX Non-Commercial License](https://huggingface.co/black-forest-labs/FLUX.2-dev/blob/main/LICENSE.md)) §2(d) 「You may use Output for any purpose (including for commercial purposes)」 — §4(a) 의 상업 «실행» 금지는 직접 돌리는 경우이고 Workers AI 는 Cloudflare 가 「host the licensed version」(추정). Leonardo 약관은 다시 403(미검증). [Leonardo 도움말](https://intercom.help/leonardo-ai/en/articles/8044018-commercial-usage)(2026-08-25)은 무료 사용자 예시에도 「download their own generations for commercial usage」, 공개된 그림은 「Leonardo.Ai … retain worldwide perpetual rights」 — Leonardo 앱 이야기다. Cloudflare 서비스 약관 Workers AI 1항은 「you retain all applicable intellectual property … in Inputs and Outputs」, 3항은 모델 제공사 약관이 걸릴 수 있다
  - 프롬프트: [BFL FLUX.2 가이드](https://docs.bfl.ai/guides/prompting_guide_flux2)(pro · max 용) 「For photorealism, specify camera models, lenses, and film stocks」, hex 색은 물건에 묶을 때 듣는다, JSON 프롬프트도 산문과 같게 이해한다. Leonardo 문서([Phoenix](https://docs.leonardo.ai/docs/phoenix.md) · [Lucid Origin](https://docs.leonardo.ai/docs/lucid-origin.md))는 자체 API 파라미터(그림체 프리셋 · contrast · mode)뿐이고 Workers AI 에는 없다 — 프롬프트 작성 안내는 찾지 못했다
  - 키 확인 주소: 기존 시험 키로 `GET /accounts/{id}/ai/models/search` 200 · `/user/tokens/verify` 200(사용자 토큰) · `/accounts/{id}/tokens/verify` 401 — 계정 ID 와 Workers AI 읽기 권한을 함께 보는 첫째를 쓴다. 쓰기(Edit) 권한은 보지 않는다 — 대시보드 템플릿 토큰은 Read · Edit 둘이고, 빠졌으면 첫 생성이 거부로 드러낸다(그 응답 모양은 미검증). 토큰은 53자 영문 · 숫자 · `_` · `-`(값은 보지 않고 일치 개수로)
- `[실측] 2026-12-03` 비싼 모델 시험 16장(2주제 × 수채 · 실사 × klein · dev · Lucid · Phoenix, 1024², dev 20단계 · Lucid 25 · Phoenix 25, seed 42, Phoenix 에만 부정 프롬프트) — 16번 모두 200, 장당 klein 6.7 ~ 9.1초 · dev 11.5 ~ 12.2 · Lucid 6.1 ~ 6.6 · Phoenix 3.6 ~ 4.2초. 그림과 비교표는 그 세션 스크래치패드에만 있다
  - 글자 · 서명 결함: dev 0/4. klein 1/4(실사 꿀병 라벨의 깨진 글자). Lucid 4/4(수채에 「© 2012 …」 같은 저작권 글자 · 음식 그림에 가짜 한글 문단 · 실사 병 · 그릇 글자). Phoenix 3/4(수채 둘에 구석 서명 낙서, 실사 병 라벨의 가짜 한글) — 부정 프롬프트에 text · signature · label 을 넣어도 나왔다
  - 내용: 「plain unlabeled glass jar」를 지킨 것은 dev 실사뿐. 방어회는 dev 가 수채 · 실사 모두 가장 방어다웠고(분홍빛 살 · 검붉은 띠 · 깻잎 · 초장 · 김치 · 밥), klein 도 어제와 달리 생선으로 나왔다. Lucid 는 햄 · 광어 같았고, Phoenix 수채는 케이크 · 햄 같은 덩어리, Phoenix 실사는 띠 하나가 모든 조각을 가로질렀다. 「dried persimmons」는 Phoenix 수채 · klein 실사만 말린 감에 가까웠다
  - 그림체: dev 수채는 깔끔하고 부드러운 수채(붓 자국은 klein 보다 덜함), Lucid 수채는 평면 일러스트에 가깝고, Phoenix 수채는 스케치풍에 배경이 복잡해졌다
  - 한도: 1번 계정이 16장(단가로 약 33,000 뉴런)과 확인용 1장을 모두 200 으로 받았다 — 3036 은 나오지 않았다. 응답 머리 `cf-ai-neurons` 에 그 요청의 뉴런이 온다(klein 512² 한 장에 「104.20」 — 1024² 와 같다). 한도를 늦게 거는지, 그 계정이 Free 가 아닌지는 대시보드로만 가린다(미검증)
- 무료 사진 API 는 쓰지 않는다(2026-11-29 조사) — 픽사베이는 내려받아 쓰기는 되지만 영구 핫링크 · 대량 자동 다운로드를 금지하고, 언스플래쉬는 API 가이드라인이 핫링크(다시 올리기 금지)와 사진가 표시를 요구해 네이버에 올리는 자동화와 맞지 않는다
- 프롬프트 가이드(BFL): [FLUX.2](https://docs.bfl.ai/guides/prompting_guide_flux2)(중요한 것을 앞에 · 30 ~ 80단어), [부정 프롬프트](https://docs.bfl.ai/guides/prompting_guide_t2i_negative)(「FLUX models don't support negative prompts」), [스타일](https://docs.bfl.ai/guides/prompting_unified_style) · [작성](https://docs.bfl.ai/guides/prompting_unified_building)(「highly detailed」 같은 품질 낱말 대신 구체적으로). klein 전용 가이드 페이지는 404 였다
