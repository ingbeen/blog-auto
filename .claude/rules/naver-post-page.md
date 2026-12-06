---
paths:
  - "src/blog_auto/commenter/page.py"
  - "tests/test_commenter_page.py"
---

# 네이버 글 화면 사실 — 글 · 댓글 · 관리 화면 · 서로이웃 창

다루는 것 — 댓글 · 공감 · 서로이웃 신청이 다루는 네이버 화면(데스크톱 글 화면 · 공감 · 댓글 상자 · RSS · 관리 화면의 댓글 목록과 서로이웃 신청 · 주제별 보기 목록 · 신청 창)에서 본 것과 아직 확인하지 않은 것.

여기 없는 것 — 셀렉터의 정본은 `src/blog_auto/commenter/page.py` · `src/blog_auto/publisher/guard.py` 의 상수, 이 사실로 짠 흐름은 `.claude/rules/commenter.md` · `.claude/rules/buddy.md`, 누르는 가드는 `.claude/rules/guard.md`.

`[실측] 2026-11-25 · 11-26 · 11-27 · 12-02` — 로그인된 전용 크롬과 로그인 없는 curl 로 본 데스크톱 글 화면 · 주제별 보기 · 서로이웃 신청 창. **글 화면이 바뀌면 이 파일부터 다시 잰다.** 셀렉터의 정본은 `src/blog_auto/commenter/page.py` · `src/blog_auto/publisher/guard.py` 의 상수다 — 여기에는 코드만 봐서는 모르는 «무엇을 봤는지»를 둔다.

## 글 틀

- `https://blog.naver.com/<블로그 ID>/<글번호>` 는 바깥 틀이고, 글은 스크립트가 만드는 iframe `mainFrame`(`PostView.naver?blogId=…&logNo=…`) 안에 있다. 그 안에 본문 `.se-main-container` 1개, 공감 영역 `#area_sympathy<글번호>`, 「댓글」 버튼 `#Comi<글번호>`, 댓글 상자 스크립트(cbox)
- 글마다 숨은 `iframe#captchalayeredframe`(`about:blank`)이 있다 — 「등록」 뒤 이 프레임이 보이면 캡차로 본다
- 스크롤되는 것은 `mainFrame` 안 문서다 — 바깥 문서는 창 높이 그대로라 스크롤되지 않는다. 연 직후 프레임은 이미 글 머리까지 내려가 있고, 프레임 문서의 끝은 본문 끝 바로 아래 공감 · 「댓글」 줄이다(3편 모두 본문 끝 + 732px). 끝에 닿은 뒤에는 휠을 굴려도 위치가 그대로였다(`[실측] 2026-12-04` 로그인 없는 헤드리스 크롬 1280 × 800, 내 블로그 3편 — 로그인한 화면 · 남의 블로그 스킨은 미검증)

## 공감

- 내 공감 버튼은 공감 영역의 `.my_reaction` 안 `a.u_likeit_button._face`(글자 없음 · `role="button"`)다. 꺼짐은 클래스 `off` · `aria-pressed="false"`, 누르면 곧바로 `on` · `aria-pressed="true"` 로 바뀌었다. 내 글에도 눌린다
- 같은 영역의 `span.u_likeit_button._face`(글자 「공감 N」)는 남의 공감 표시이고, `button.other_reaction._symList` 는 공감한 블로거 목록 열기다. 글자 「공감」은 댓글마다의 공감(`a.u_cbox_btn_recomm`)에도 있어 글자로 찾지 않는다
- 누른 뒤 그 영역의 반응 목록(`ul.u_likeit_layer._faceLayer`)이 펼쳐진 채 남는다 — 다른 반응을 누르지 않고 다음 글로 넘어간다
- 공감이 없는 글은 「댓글」 버튼은 있는데 공감 영역이 0개였다 — 그래서 «「댓글」 버튼은 있고 공감 영역이 없음»만 공감 없음, 둘 다 없으면 상태 모름(실패)으로 본다

## 「댓글」 버튼

- 글자가 「댓글 45 새 댓글 이 글에 댓글 단 블로거 열고 닫기」 · 「댓글 쓰기 이 글에 댓글 단 블로거 열고 닫기」(댓글 0개)처럼 「댓글」로 시작한다 — 수에 따라 이름표가 바뀌어 `safe_click` 의 정확한 이름표로 찾지 못한다(`.claude/rules/guard.md` 「클릭 가드」)
- 수는 정적 HTML 의 `em#commentCount` 에 있다(`[실측] 2026-11-27` 로그인 없는 curl) — 스크립트가 나중에 채우는 수가 아니라 글을 연 직후에 읽어도 된다. 같은 동작의 떠 있는 버튼 `#btn_comment_2` 에도 같은 수가 있다
- 누르기 전에는 쓰기 상자가 안 보이고 누르면 펼쳐진다
- 「댓글 45」의 수와 펼친 목록의 댓글 수가 같았다(한 건)

## 댓글 상자

`[id^="naverComment_"][id$="_<글번호>"]` 가 글마다 정확히 1개이고, 댓글 목록과 쓰기 상자가 모두 그 안에 있다
- 쓰기 상자 `.u_cbox_write_box.u_cbox_type_logged_in`(로그인 표시) 안에 입력칸 `div.u_cbox_text[contenteditable=true]`(textarea 아님), 글자 수 `.u_cbox_count_num`, 비밀댓글 체크, 「등록」 `button.u_cbox_btn_upload[data-action="write#request"]`(글자 「등록」, 글마다 보이는 것 1개). 안내 글이 「@별명을 입력하면 서로이웃이 소환됩니다」라 댓글에 `@` 를 넣지 않는다
- 입력칸 `click()` 은 5초 안에 되지 않았다(안내 글이 위를 덮은 것으로 추정) — `focus()` 뒤 `document.activeElement` 가 그 칸인지 보고 키 입력으로 넣으면 그대로 들어갔다. AI 를 부르는 동안 포커스를 둔 채여도 입력 · 대조 · 등록이 정상이었다(`[실측] 2026-11-26`)
- 글자 수 표시는 파이썬 `len` 과 같았다 — 「ㅎㅎ」 자모도 한 글자씩 센다(`[실측] 2026-11-26`)
- 댓글 한 건은 `li.u_cbox_comment` — `data-info` 에 `mine:true/false` · `commentNo` · `regTime`, 본문 `.u_cbox_contents`. 정렬 탭이 있어 내 댓글은 위치가 아니라 `mine:true` · 본문 글자로 찾는다
- 「등록」 뒤 1초 안팎에 `mine:true` 이고 본문이 같은 `li` 가 생겼고, 입력칸은 비고 글자 수는 0 으로 돌아갔다. 확인창은 뜨지 않았다

## RSS

답방은 `https://rss.blog.naver.com/<블로그 ID>.xml`(`.claude/rules/style.md` 「추출」)의 첫 글을 쓴다. 본문이 빈 404 는 크롬이 이동 자체를 `net::ERR_HTTP_RESPONSE_CODE_FAILURE` 예외로 낸다(`[실측] 2026-11-27` 헤드리스 크롬에 지어낸 응답) — 실제 없는 블로그의 응답이 그런지는 미검증이고, 예외면 «최신 글 없음»이 아니라 실패가 된다

## 관리 화면의 댓글 목록

`[실측] 2026-12-02` 로그인된 전용 크롬, 29건(2쪽) — 쓰는 곳은 `.claude/rules/commenter.md` 「답방」
- `https://admin.blog.naver.com/<블로그 ID>/userfilter/commentlist` 는 바깥 틀이고, 표는 iframe `papermain`(`AdminNaverCommentManageView.naver?blogId=…`) 안에 있다. 그 주소에 `&paging.currentPage=N` 을 붙여 바로 열면 N쪽 표가 온다 — 서버가 그린 HTML 이라 스크립트를 기다리지 않는다
- 표 `tbody#tableListById` 에 한 쪽 20행, 날짜 내림차순이 다음 쪽으로 이어졌다. 다른 쪽은 `.paginate` 안 링크의 `paging.currentPage` 다
- 행마다 체크박스 `input[name="commentKey"]` 의 값이 `<번호>_<종류>_<내 글번호>|<작성자 ID>|<댓글번호>` — 종류 `201` 은 글 댓글, `202` 는 안부글. 날짜는 행의 마지막 `p.desc1`(「2026.12.01. 14:50」, 분까지 · KST). 숨은 `span._writerId` · `span._writerNickname` 도 있다
- 내 답글(작성자 ID 가 내 블로그 ID)도 같은 목록에 섞여 나온다
- 같은 화면에 「삭제」 · 「차단후 삭제」 버튼이 있다 — 쪽은 주소로만 넘기고 아무것도 누르지 않는다
- 로그인이 풀렸을 때 어느 주소로 넘어가는지는 미검증이다 — 연 뒤의 주소가 `admin.blog.naver.com` 이 아니면 로그인 · 보안 확인으로 본다

## 주제별 보기 목록

`[실측] 2026-12-02` 로그인 없는 curl · 로그인된 전용 크롬 — 쓰는 곳은 `.claude/rules/commenter.md` 「이웃 찾기」
- `https://section.blog.naver.com/ThemePost.naver?directoryNo=0&activeDirectorySeq=0&currentPage=N` 은 스크립트(Angular)가 그리는 화면이고, 글 목록은 그 화면이 부르는 `/ajax/DirectoryPostList.naver?directorySeq=<주제>&pageNo=<쪽>` 의 JSON 이다 — 본문 앞에 `)]}',` 한 줄이 붙는다. 화면 주소의 `currentPage=N` 이 `pageNo=N` 응답으로 이어졌다. 주제 번호는 화면 라디오의 `data-directoryseq`(전체 0)
- 한 쪽 10편, `totalCount` 1000. 101쪽을 불러도 10편이 왔다 — 끝 쪽 처리는 보지 않았다(`theme_pages_max` 가 그보다 훨씬 작다)
- 글마다 `postUrl`(블로그 ID · 글번호를 여기서 읽는다) · `logNo` · `commentCnt` · `commentEnable` · `sympathyEnable` · `buddyRelationType` · `buddyWithUser` 등. 관계 칸은 로그인해도 20편 모두 `None` · `False` 였다 — 그 20편에 내 이웃이 없어서인지 늘 비는지 가르지 못해 쓰지 않는다
- 1쪽 10편의 작성 시각이 3일에 걸쳤고 시각순이 아니었다. 같은 쪽에 같은 블로그가 두 번 나온 적이 있다

## 이웃 버튼과 서로이웃 신청 창

`[실측] 2026-12-02` 로그인된 전용 크롬 + 사용자 캡처. 측정에서 누른 것은 창 열기 · 「서로이웃」 · 첫 「다음」 · 「취소」뿐이다 — 쓰는 곳은 `.claude/rules/buddy.md`, 누르는 가드는 `.claude/rules/guard.md` 「클릭 가드」
- 글 화면 `mainFrame` 안에 프로필 영역 `a._addBuddyPop` 과 글 헤더 `a._buddy_popup_btn` 이 보인다 — 이웃이 아니면(받지 않는 · 신청 중 블로거도) 글자 「이웃추가」, 서로이웃이면 「서로이웃」. 내가 한쪽만 이웃이면 블로그 프로필 버튼 글자가 「이웃」이었다(사용자 캡처 — 블로그 첫 화면이라 글 헤더 버튼 글자는 미검증). 같은 글자의 숨은 `a._addBuddy` 가 하나 더 있다. 블로그 주소만 열면 프롤로그로 가는 블로그가 있었다 — 그 화면에는 글 헤더 버튼이 없다
- 버튼은 새 창 `BuddyAdd.naver?blogId=…&trackingCode=…` 을 연다. 그 주소로 바로 가면 `net::ERR_ABORTED` 였다
- 새 창은 화면 맨 앞으로 뜬다(사용자, 2026-12-02 첫 실제 시험) — 글 화면의 스크립트(`window.open`)가 여는 창이라 `.claude/rules/browser.md` 「브라우저」 의 「크롬 창을 앞으로 가져오지 않는다」로 막지 못한다. 창이 열린 동안 사람이 다른 앱에 치는 글자는 그 창으로 간다. 메시지 칸에 섞이면 누르기 «전» 대조가 막는다(`.claude/rules/buddy.md`). 대가: 메시지를 치는 동안 Tab → Enter 가 겹치면 「다음」이 눌릴 수 있다(추정)
- 창이 «load» 를 알린 직후에도 제목이 「Loading <창 주소>」이고 이웃추가 양식이 0개였다 — 2초 뒤 화면은 보통 이웃추가 창이었다(`[실측] 2026-12-02` 첫 실제 시험)
- 이웃추가 창: 제목 「네이버 :: 이웃추가」, 양식 `buddyFrm`, 라디오 `#buddy_add`(value 0 「이웃」 — 골라진 채 열림) · `#each_buddy_add`(value 1 「서로이웃」), 「취소」(`window.close()`) · 「다음」(`a._buddyAddNext`, 양식 제출). 서로이웃 신청을 받지 않는 블로거는 `#each_buddy_add` 가 `disabled` 이고 「서로이웃 신청을 받지 않는 이웃입니다.」가 보인다(원문 주석은 `disabled` 클래스도 말한다). 라디오 input 은 이름표가 덮어 눌리지 않았다. 「서로이웃」을 고르면 옆 글자가 「서로이웃으로 추가합니다.」에서 「서로이웃으로 신청합니다.」로 바뀐다(사용자 캡처)
- 이웃 설정 창(내가 한쪽만 이웃, 사용자 캡처): 제목 「이웃 설정 : 네이버 블로그」, 「<별명>님과 현재 이웃입니다.」, 「이웃을 서로이웃으로 변경합니다.」(골라진 채 열림) · 「이웃을 취소합니다.」, 「취소」 · 「다음」 — 「다음」 뒤 화면은 모른다. 프로그램은 이 창을 열지 않는다(`.claude/rules/commenter.md` 「이웃 글 댓글 · 공감」 «이미 이웃»)
- 서로이웃 설정 창(이미 서로이웃): 제목 「서로이웃 설정 : 네이버 블로그」, 양식 `buddyOrDelFrm`, 「서로이웃을 이웃으로 변경합니다.」(골라진 채 열림) · 「서로이웃과 이웃을 모두 취소합니다.」, 「다음」
- 신청 중인 블로거: 첫 창은 이웃 아님과 같고, 「서로이웃」 → 첫 「다음」 뒤 약 2초에 `alert` 「서로이웃 신청 진행중입니다.」 → 닫으면 창이 스스로 닫혔다
- 둘째 창(첫 「다음」 뒤): 제목 「네이버」, 주소 `BuddyAdd.naver`(POST 결과), 양식 `buddyApplyFrm`(숨은 `relation=1` · `groupId=1` …), 그룹 「이웃들」 · 「그룹추가」 · 공개 여부 글자, 메시지 `textarea#message`(이름표가 위를 덮음, `maxlength` 없음), 「다음」(`a._addBothBuddy`) — 메시지 칸과 「다음」은 양식 안이다. 둘째 창 스크립트(`BuddyBothAddOption-…js`)는 메시지가 비면 「서로이웃 신청 메시지를 입력해주세요.」, 앞뒤 공백을 뺀 길이가 400 을 넘으면 「서로이웃 신청 메시지가 400자를 넘으면 안됩니다.」로 막고 두 번째 누름은 무시한다
  - 블로그 주인이 서로이웃 안내 메시지를 정해 두었으면 그룹 고르기 위에 「<별명>님의 서로이웃 안내 메세지」와 그 글이 뜬다 — 메시지 칸 · 「다음」은 그대로였다(`[실측] 2026-12-06` 실제 신청 1건)
- 둘째 창에서 「취소」하면 아무것도 남지 않았다 — «보낸신청» 목록에 없었고, 다시 연 버튼도 「이웃추가」(한쪽 이웃으로도 추가되지 않음)
- 완료 창(사용자 캡처): 제목 「네이버 :: 이웃추가 완료」, 「<별명>님에게 서로이웃을 신청하였습니다.」, 「닫기」. 신청은 둘째 창의 「다음」에서 나간다. 프로그램도 첫 실제 신청 2건에서 이 완료 문구를 읽었다(`[실측] 2026-12-02`)
- 스팸 차단: 둘째 창의 「다음」 뒤 완료 창 대신 `alert` 「블로그 주인이 설정한 스팸 차단에 의해 서로이웃 신청을 할 수 없습니다.」가 떴다(`[실측] 2026-12-06` 실제 신청 1건). 문구로 보아 신청은 나가지 않은 것으로 본다(추정 — «보낸신청» 목록은 보지 않았다). 프로그램은 «처음 보는 신청 창»으로 남긴다(`.claude/rules/buddy.md`)
- 모든 창에 도움말 글자 「이웃공개, 서로이웃공개 글은 …」이 있다 — 금지 패턴의 「공개」가 창 안에 있지만 누르지 않는다

## 관리 화면 «서로이웃 신청»

`[실측] 2026-12-02` 읽기만. `https://admin.blog.naver.com/<블로그 ID>/buddy/relation` 안 iframe `papermain` 이 «받은신청»(`BuddyInviteReceivedManage.naver`)이고, «보낸신청»은 `BuddyInviteSentManage.naver?blogId=…` — 행마다 상대 별명 · ID · 메시지 · 신청일 · 「신청취소」. 같은 화면에 «서로이웃 신청받기 사용 / 사용하지 않음» 설정이 있다(받지 않는 블로거는 이것을 끈 것). 프로그램은 이 화면을 읽지 않는다(`.claude/rules/buddy.md` «신청 중»)

## 아직 확인하지 않은 것

- 캡차 · 보안 확인 화면, 횟수 제한 같은 확인창의 문구 — 모르는 화면 · 확인창은 멈추는 쪽으로 둔다(`.claude/rules/commenter.md` 「이웃 글 댓글 · 공감」)
- 대댓글이 「댓글」 수에 드는지, 「1,234」 · 「99+」 같은 수의 형식(나오면 못 읽음으로 실패 — 이어지면 멈춰 드러난다)
- RSS 가 낡은 응답을 주는지(`.claude/rules/commenter.md` 「이웃 글 댓글 · 공감」 «댓글 기록»의 대가)
- 관리 화면 댓글 목록의 탈퇴 회원 · 비밀댓글 행, 댓글이 0건인 화면 — 읽지 못하는 행이 있으면 답방만 실패로 드러난다. 블로그 주소를 바꾼 사람의 작성자 ID 로 RSS 가 열리는지(열리지 않으면 «최신 글 없음»)
- 한쪽 이웃 블로거의 글 헤더 버튼 글자와 «이웃 설정» 창의 「다음」 뒤 화면, 하루 서로이웃 신청 한도에 걸렸을 때의 문구 — 처음 보는 화면은 건너뛰고 알림 [경고](`.claude/rules/commenter.md` 「이웃 글 댓글 · 공감」)
- 입력칸에 글자가 남은 채 그 글이 끝난 뒤(누르기 «전» 대조에 걸림 · 치는 도중 오류 등) 다음 글로 갈 때 «나가기 확인»(beforeunload) 창이 뜨는지 — 뜨면 확인창을 닫는(수락하지 않는) 처리로 이동이 취소되어 다음 글이 실패할 것으로 본다(추정, 이렇게 끝난 글은 아직 실제 화면에 없었다)
