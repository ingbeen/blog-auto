# 에디터 노트 — 08 단계(임시저장 운영 코드)의 입력

03 PoC 에서 확인한 셀렉터 · 순서 · 대기를 08 이 바로 쓸 수 있게 모은 것이다. 근거와 실측 경위는 `docs/POC.md` P5 ~ P8.
실측 2026-11-17 — Google Chrome 157.0.8103.79 · playwright 1.65.2 · 네이버 스마트에디터(그날 배포본). 에디터가 바뀌면 이 노트부터 다시 잰다.

## 1. 크롬 · 연결

- `blog_auto.browser.chrome` 을 그대로 쓴다 — `chrome_session`(띄움 → `connect_over_cdp` → `Browser.close`)
- 띄우기 전 거부: 프로필 잠금(`SingletonLock`), 디버깅 포트를 이미 누가 씀
- macOS 는 창을 닫아도 크롬이 남는다 → 닫기는 CDP `Browser.close`
- **크롬 창을 앞으로 가져오지 않는다**(`page.bring_to_front()` 금지) — 사람이 다른 앱에 치던 글자가 에디터로 들어갔다(「ㅜ」 · 「ㅏㄴ」)
- 첫 실행에서 블로그 홈 이동이 `net::ERR_ABORTED` 로 1회 실패, 재실행은 정상(원인 미확인) — 이동 1회 재시도를 검토

## 2. 로그인 판별

- 글쓰기 주소로 `goto` 한 뒤 `urlparse(page.url).hostname == "nid.naver.com"` 이면 로그인 필요 → `auth`, 아무 입력 없이 중단
- 캡차 · 보안 확인 화면은 재현하지 못했다(같은 호스트로 넘어갈 것으로 추정)

## 3. 진입

- `https://blog.naver.com/{blog_id}/postwrite` — `wait_until="load"` 뒤 약 3초
- 첫 진입에만 「도움말」 패널이 열린다. 닫지 않아도 입력에 지장 없다(패널의 「닫기」는 같은 이름표가 2개라 가드가 막는다)
- 이어쓰기 팝업 「작성 중인 글이 있습니다 …」(「취소」 · 「확인」): 저장하지 않은 작성 중 내용이 있으면 뜬다. 「취소」는 그 보관 내용만 버리고 임시저장 글은 지우지 않는다. **운영에서는 누르지 않고 전체 중단 + 알림(D65)** — 판별은 보이는 글자 `작성 중인 글|이어서 작성`(`editor_p7_save.py` 의 `RESUME_POPUP`)

## 4. 화면 구조

- 입력은 숨은 iframe `iframe[id^="input_buffer"]` 가 받는다. 커서가 에디터에 있으면 `document.activeElement` 가 이 iframe 이다
- 글 영역 `article.se-components-wrap > .se-component`, 종류는 클래스로 — `se-documentTitle` · `se-text` · `se-sectionTitle` · `se-quotation` · `se-horizontalLine` · `se-table` · `se-image` · `se-sticker`
- 제목 글자 `.se-documentTitle .se-text-paragraph`, 문단 `p.se-text-paragraph`(정렬은 클래스 — `se-text-paragraph-align-left` · `-align-center` 를 봤다. 오른쪽 · 양끝은 미확인)
- 글은 페이지가 아니라 안쪽 상자에서 스크롤된다 — `full_page` 스크린샷에 다 안 담긴다. 상자를 JS 로 스크롤하며 나눠 찍는다(`editor_p7_save.py` 의 `SCROLLER_JS`)
- 버튼 class 끝부분은 해시(`publish_btn__v_kS9`)다 — 셀렉터로 쓰지 않고 이름표로 찾는다

## 5. 이름표 — `get_by_role("button", name=…, exact=True)`

지금 고른 항목은 이름표 끝에 「선택됨」이 붙는다(「본문 선택됨」 · 「가운데 정렬 선택됨」).

| 용도 | 이름표 |
| --- | --- |
| 임시저장 | `저장` |
| 발행 (누르지 않는다 — 가드가 막음) | `발행` |
| 임시저장 글 수 · 목록 열기 | `임시저장된 글 보기, N개` (`aria-label`) |
| 목록 항목 | `<제목> <YYYY.MM.DD HH:MM>` — 제목에 금지어가 있으면 가드가 막는다 |
| 목록 닫기 | `팝업닫기` |
| 소제목 | `문단 서식 변경` → `소제목` (본문으로 되돌리기 `본문`) |
| 정렬 | `정렬 열기` → `왼쪽 정렬` · `가운데 정렬` · `오른쪽 정렬` · `양끝 정렬` (열린 동안 여는 버튼 이름표는 `정렬 닫기`) |
| 스티커 | `스티커 추가` → 팩 ID(`motion2d_01` · `cafe_001` …) → `<팩>-<순번>`, 패널 닫기 `팝업 닫기` |
| 사진 | `사진 추가` (파일 선택 창 — `expect_file_chooser` 로 가로챔) |
| 인용구 · 구분선 · 표 | `인용구 추가`(모양 `인용구 선택`) · `구분선 추가`(모양 `구분선 선택`) · `표 추가` |
| 이어쓰기 팝업 | `취소` · `확인` |
| 도움말 | `도움말` (role `link`) |

## 6. 요소별 입력 (D63 확정)

| 요소 | 방식 | 하는 법 · 결과 |
| --- | --- | --- |
| 제목 | C | `safe_click_text("제목")` → `keyboard.type` |
| 본문 시작 | — | `safe_click_text("글감과 함께 나의 일상을 기록해보세요!")` (본문 자리표시) |
| 문단 · 굵게 · 색 · 링크 | A | `<p>` · `<b>` · `<span style="color:#…">` · `<a href>` → 서식 그대로 |
| 목록 | A | `<ul>` · `<ol>` (+ 뒤 문단 `<p>` 를 같이) |
| 인용구 | A | `<blockquote>` → `se-quotation`(기본 모양) |
| 구분선 | A | `<hr>` → `se-horizontalLine se-l-line1` |
| 표 | A | `<table>` + 셀마다 `style="border:1px solid #…"` → `se-table`, 셀 글자는 텍스트(테두리 style 이 없으면 테두리가 안 보임) |
| 가운데 정렬 | A + C | `<p style="text-align:center">`. **다음 문단으로 이어지고 붙여넣기로는 안 되돌아감** → 새 문단에서 `Control+Alt+KeyL` 뒤 다음 블록 |
| 소제목 | B | 글을 친 뒤 같은 실행 안에서 `문단 서식 변경` → `소제목` → `se-sectionTitle`. 그 뒤 Enter 는 본문으로 돌아온다 |
| 이미지 | A | `DataTransfer.items.add(File)` 를 담은 붙여넣기 → `blogfiles.pstatic.net` 업로드, `se-image`. 첫 이미지가 자동 「대표」. 이미지마다 「AI 활용 설정」 버튼 · 「사진 설명을 입력하세요.」 칸 |
| 스티커 | B | `스티커 추가` → 팩 → `<팩>-<순번>` → `se-sticker`(`img[alt="<팩>-<순번>"]`). 패널은 닫지 않는다 |

**A(붙여넣기)는 합성 이벤트다** — 입력 iframe 문서(`contentDocument.activeElement || body`)에 `new ClipboardEvent('paste', {clipboardData: DataTransfer, bubbles: true, cancelable: true})` 를 보낸다. `text/html` · `text/plain` 을 담고, 에디터가 받으면 `dispatchEvent` 가 `false`(기본 동작 취소)를 돌려준다. 시스템 클립보드는 쓰지 않는다. 코드는 `editor_p6_try.py` 의 `PASTE_JS` · `PASTE_FILE_JS`.

**C(단축키)의 출처**는 에디터 도움말 「스마트에디터 단축키」(macOS) — 굵게 ⌘B · 정렬 Ctrl+⌥+L / C / R · 인용구 Ctrl+⌥+Q · 구분선 Ctrl+⌥+H · 스티커 Ctrl+⌥+K · 사진 Ctrl+⌥+I · 임시저장 ⌘⇧S. 발행 단축키는 목록에 없다. 소제목 · 목록 · 표 · 링크는 단축키가 없다. 목록 밖의 단축키는 쓰지 않는다.

## 7. 순서 · 커서

- 위에서 아래로 한 번에 쓴다. 블록 앞에 Enter(첫 블록 제외), **이미지 · 스티커는 앞뒤 Enter 없음** — 컴포넌트는 앞 문단 뒤에 들어가고 커서는 그 아래 빈 문단에 있다
- 붙여넣는 HTML 을 `<p>` 로 끝내면 커서가 그 문단 끝에 남는다 — 목록 · 인용구 · 표는 뒤 문단까지 한 번에 붙인다. 목록 안 Enter 는 새 항목이다
- **포커스를 잃지 않는다** — 스티커 패널을 닫으면 포커스가 `BODY` 로 빠진다. 다시 글자를 누르면 그 요소 **가운데**에 커서가 가고 ⌘↓ 로는 문서 끝으로 안 간다(표가 문단 가운데를 가른 실측)
- 키 입력 전 포커스가 버튼 · 링크가 아닌지 본다(`editor_p6_try.ensure_typing_target`) — 버튼에 포커스가 남은 채 Enter/Space 를 누르면 그 버튼이 눌린다
- 드롭다운(정렬)은 스크립트 연결이 끊기면 닫혀 있다 — 여는 것과 고르는 것을 한 실행 안에서
- 모든 클릭은 `safe_click`(이름표) · `safe_click_text`(글 영역)로만

## 8. 대기 — PoC 에서 쓴 값 (최솟값을 잰 것은 아니다)

| 때 | 값 |
| --- | --- |
| 동작 사이 | 설정 `[browser] delay_ms_min ~ delay_ms_max` 에서 무작위 |
| 키 입력 글자 사이 | 40ms |
| 글쓰기 진입(`load`) 뒤 | 3초 |
| 드롭다운 · 패널을 연 뒤 | 1초 |
| 스티커를 넣은 뒤 | 2초 |
| 이미지 붙여넣기 뒤(업로드) | 8초 |
| 「저장」 뒤 | 4초 |
| 목록을 연 뒤 / 목록에서 불러온 뒤 | 2초 / 4초 |

## 9. 임시저장 · 확인

1. 누르기 «전» 대조 — 제목이 정확히 같음 · 본문 줄(빈 줄 빼고 공백 정리)이 순서까지 같음 · 컴포넌트 수가 같음. 다르면 누르지 않는다. 섞여 들어간 글자(「ㅜ」 같은)도 여기서 잡힌다
2. `safe_click("저장")`
3. 확인 — 글 수 +1, 목록에 `<제목> <날짜 시각>` 항목, 가장 강하게는 새 탭에서 그 항목을 불러와 1 의 대조를 다시 한다(2회 연속 일치)
4. 저장 직후 알림(토스트)은 접근성 트리에 안 보였다 — 확인 신호로 쓰지 않는다

## 10. 아직 확인하지 않은 것

- 캡차 · 보안 확인 화면의 판별
- 이미지 「AI 활용 설정」을 언제 켤지(D41 일러스트), 사진 설명(캡션) 입력
- 표 셀 정렬 · 머리행 서식, 인용구 · 구분선 모양 고르기, 링크 카드(`링크 추가`)
- 자동 임시저장 주기(약 10분 동안 글 수가 늘지 않았다)
- 첫 이동 `net::ERR_ABORTED` 의 원인
