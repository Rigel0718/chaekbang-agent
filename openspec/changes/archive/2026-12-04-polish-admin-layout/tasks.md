# Tasks

## 1. 검사 테스트와 화면 스크립트 (Opus)

- [x] 1.1 `tests/platform/test_web_ui.py`에 이 change의 소스 검사를 먼저 더하고 바뀌는 기존 검사를 고친다(design 결정 9). 처음에는 실패해도 된다. 확인: web-ui delta의 시나리오 가운데 브라우저 확인만이 아닌 것마다 테스트가 하나 이상 있고, docstring에 `[web-ui] 요구사항 / 시나리오`가 있다
  - 관리자 화면의 탭과 운영 방식: "처음 그린 화면"(첫 탭 `tab-today`), "기본 탭"(`DEFAULT_TAB = "today"`로 기존 검사 고침), "보이는 조건"(그대로)
  - 관리자 화면의 회원 값: "회원 값을 읽는 곳"(그대로), "[오늘]이 읽는 값", 연체 409 안내 한 번 검사를 버튼 검사로 고침
  - 관리자 화면의 [오늘] 할 일: "줄과 버튼", "채운 버튼 하나", "운영 방식은 한 곳에서"(읽는 필드가 응답 스키마에 있는지도)
  - 관리자 화면의 [오늘] 운영: "안내를 읽는 곳"
  - 운영 대화의 빈 화면과 예시 질문: "예시 질문 상수", "보이고 숨는 곳", "누르면 보냄"
  - 관리자 표의 줄 행동: "줄 버튼 종류", "처리 완료 자리", "대출 중 배지"
  - 장서 가져오기의 파일 고르기 모양: "기본 파일 칸 숨김", "올리기 켜기"
  - 관리자 화면의 기다림 표시: "뼈대 줄", "답 기다림"
  - 관리자 화면의 빈 결과와 알림 띠: "오류는 알림 띠", "공통 모양"(B의 점 세 개·오류 띠 위치 검사를 `base.css`로 고침)
  - 관리자 화면 머리와 상태 배지: "머리 버튼", "상태 배지"
  - 기존 API만 사용: 경로 목록은 그대로라 `ALLOWED_CALLS`를 고치지 않는다
- [x] 1.2 `admin/ui.js`를 새로 만든다(design 결정 5): `SKELETON_ROWS = 3`, `skeletonItems()`(목록)·`skeletonTable(columns)`(표), `alertBox(text, { warn, action, tag })`, `emptyLine(text, tag)`. 확인: "뼈대 줄" 상수 검사 통과
- [x] 1.3 `admin/today.js`를 새로 만든다(design 결정 1·2·3). 확인: [오늘] 할 일·운영의 네 검사와 "[오늘]이 읽는 값" 통과
  - 줄 셋과 안내를 `Promise.allSettled`로 함께 읽고, 줄마다 숫자·제목·설명·버튼, 0이면 흐린 빈 문구, 실패하면 그 줄에 오류 띠, 401은 로그인 화면
  - 채운 버튼은 수가 1 이상인 첫 줄 하나, 연체 409는 경고 띠 + [AI 도우미]
  - 오늘 운영: 시간·운영 중 배지·7일 날 띠·휴관일 줄, 등록 안 함 문구
  - 승인 대기 합은 `ui.onPendingCount(n)`
- [x] 1.4 `admin/main.js`를 고친다(design 결정 1·2·4). 확인: 탭 검사와 기존 `loan_mode` 한 번 검사 통과
  - `createToday` 조립(`mode()`, `enabledKinds()`, `onPendingCount`), `DEFAULT_TAB = "today"`
  - `setPendingCount`를 새로 만들어 `refreshPendingCount`와 [오늘]이 함께 쓴다
  - `createChat`에 `examples()`(`overdueEnabled ? "internal" : "other"`)
- [x] 1.5 `admin/chat.js`를 고친다(design 결정 4·5). 확인: 예시 질문 세 검사와 "답 기다림" 통과
  - `EXAMPLE_QUESTIONS` 두 벌(design 결정 4의 처음 문구), 처음 `show()` 때 보조 버튼을 만들고 누르면 `send(text)`(`busy`면 무시)
  - `add`·`reset`에서 `#chat-empty` 숨김·보임과 패널의 `is-empty` 클래스를 함께 바꾼다
  - 기다림은 `.dots` + 진행 문구(`status` 사건은 문구만 바꿈), 실패는 `alertBox`
- [x] 1.6 탭 스크립트의 기다림·오류·줄 행동을 고친다(design 결정 5·6·8). 확인: "줄 버튼 종류", "처리 완료 자리", "대출 중 배지", "오류는 알림 띠", "뼈대 줄", "상태 배지" 통과
  - `approvals.js`: 목록 읽기 전에 뼈대, 오류는 `alertBox`, 상태 배지 클래스. 상세의 [반려]·[게시 내리기]는 그대로
  - `requests.js`: 뼈대, `.req-row`와 보조 [처리 완료], 오류 띠
  - `overdue.js`: "불러오는 중…" 대신 뼈대, 409는 경고 띠 + [AI 도우미], `NO_TEMPLATE_HELP` 지움
  - `collection.js`: 뼈대, 조용한 [반납], "대출 중" `status` 배지, 오류 띠
  - `members.js`: 뼈대, 조용한 [수정]·[취소], `btn btn-quiet danger` [삭제], 오류 띠
  - `closures.js`: 뼈대, `btn btn-quiet danger` [삭제], 오류 띠
  - `imports.js`: 지난 가져오기 뼈대, 미리 보기 [삭제]는 `btn btn-quiet danger`, 오류 띠, `syncFile()`(design 결정 7)
- [x] 1.7 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .`을 돌린다. 남은 실패가 HTML·CSS 작업(2번 묶음) 몫인지 확인하고 멈추고 알린다

## 2. HTML·CSS 배치와 문서 (Sonnet)

참고 시안: `check-samples/polish-admin-layout/mock.html`(git 제외)의 `#today-b`, `#today-b-forest`, `#chat`, `#rows`, `#import`, `#states`와 `shots/`. 시안의 모양을 따르되, 실제 id·클래스·숨김 조건은 지금 `admin/index.html`의 것을 지킨다.

- [x] 2.1 `admin/index.html`을 고친다(design 결정 1·4·5·7·8). 확인: "처음 그린 화면", "기본 파일 칸 숨김", "머리 버튼", "오류는 알림 띠"(HTML 쪽) 통과
  - 탭 맨 앞에 `tab-today`, 패널 `panel-today`(할 일 목록과 옆 칸 자리, 날짜 머리)
  - 머리: `.who`와 `.me`(로그인 아이디 + `btn btn-quiet` [로그아웃])
  - [AI 도우미]: `#chat-empty`(제목 "무엇을 도와드릴까요?", 안내 "회원 이름·번호는 적지 마세요.", 예시 질문 줄), [새 대화]는 조용한 버튼
  - 파일 칸: `.pick`, `visually-hidden` 입력칸, `label for="import-file" class="btn"` "파일 고르기", `#import-file-name` "고른 파일이 없어요", 받는 파일 안내, `disabled` [올리기]
  - `.error-line` 7곳을 `alert alert-error`(`role="alert"` 그대로)로
- [x] 2.2 `shared/base.css`, `admin/admin.css`, `librarian/librarian.css`를 고친다(design 결정 2·3·5·6·7·8). 시각 값은 토큰만, 채운 버튼은 영역마다 하나다. 확인: "색 직접 값 없음", "공통 모양", "움직임이 있는 곳", "상태 배지", 기존 이용자 화면 검사 통과
  - `base.css`로 옮김·새로: `.alert`·`.alert-error`·`.alert-warn`(`:empty`면 숨김), `.dots`와 `@keyframes dots`, `.skeleton-line`, `.visually-hidden`. `librarian.css`의 같은 규칙 지움
  - [오늘]: 두 칸 그리드(할 일 | 300px), 할 일 줄(숫자 `--t-xl`, 0인 줄 흐림), 옆 칸 상자, 날 띠, 운영 중 배지. 좁은 창(720px 이하)은 한 칸
  - [AI 도우미] 빈 화면: `is-empty`에서 제목 → 입력칸 → 안내 → 예시 질문(`order`), 대화 중에는 입력칸이 대화 아래
  - 표: `table.grid td` 높이 48px, 고르기 칸 작게, `.btn-quiet.danger`, `.detail .btn.danger`로 좁힘, `.req-row`
  - 파일 칸: `.pick`(점선 테두리), `.pick.has-file`(주색 테두리), `.pick input:focus-visible + label` 초점 테두리(입력칸에 초점이 있을 때만. [올리기] 초점에는 켜지 않는다)
  - 머리 `.me`, 상태 배지(`.status-badge.is-wait`·`.is-ok`·`.is-rejected`, 가져오기 배지 색 맞춤)
  - `.error-line`·`.reply-error`·`.reply-status` 기울임 등 옛 규칙 지움
- [x] 2.3 `app/web/README.md`와 `docs/ui-ux.md`를 고친다. 확인: README에 아래 줄들이 있고 `docs/ui-ux.md`의 C 몫이 정리돼 있다
  - README 구성: `admin/today.js`, `admin/ui.js`, 탭 아홉
  - README 규칙: 관리자 화면 배치([오늘] 줄 셋과 채운 버튼 하나, 수만 읽음, 오늘 운영), [AI 도우미] 빈 화면과 예시 질문(`chat.js` 상수 두 벌), 줄 행동(조용한 버튼, 오류 색 [삭제]), 파일 고르기, 상태 부품이 `base.css`에 있음, 머리
  - `docs/ui-ux.md`: 7절 [오늘] 그림을 후보 B로 바꾸고 ☐(목록 API의 전체 수)를 확인 결과로 고친다. 6절 표·확인창 줄, 9절 C 줄과 미룬 일
- [x] 2.4 `uv run pytest`와 `uv run ruff check . && uv run ruff format .`이 통과하면 멈추고 알린다

## 3. 브라우저 확인 (Opus)

- [x] 3.1 헤드리스 스크린샷을 세 크기(1920×1080, 1536×864, 1280×800)로 `sunny-admin`·`forest-admin` 모든 탭과 [오늘]·빈 [AI 도우미]·상태 장면을 `check-samples/polish-admin-layout/`에 찍고, `check-samples/polish-admin-layout.md`를 새로 만든다(C1…: 계정, 순서, 누를 것, 보여야 할 것, 스크린샷 이름). 서버를 켜기 전에 알린다. 이 단계에서는 LLM을 부르지 않는다(`/admin-agent/messages`는 브라우저 안에서 막는다). 확인: 문서와 스크린샷이 있고 세 크기 모두 가로 스크롤이 없다
  - [오늘]: 햇살(승인 대기·희망도서·연체 또는 양식 없음), 푸른숲(마지막 가져오기), 운영 안내 없는 기관 문구. 운영 시간이 있는 모습은 `/library/guide` 응답을 브라우저 안에서 바꿔 찍는다(DB 그대로)
  - 채운 버튼이 [오늘] 할 일 안에 하나뿐, 줄 버튼으로 탭 이동과 주소
  - [AI 도우미] 빈 화면: 제목·입력칸·안내·예시 질문 4개, 두 방식의 문구가 다름
  - 표: [회원]·[책 목록]·[휴관일]·[희망도서] 줄 행동, [삭제] 확인창 취소
  - 파일 칸: 고르기 전 [올리기] 꺼짐, 고른 뒤 이름·크기, Tab으로 [파일 고르기]에 초점
  - 상태: 느린 연결(경로 지연)의 뼈대 줄, 빈 희망도서, 서버 오류(경로 500)의 오류 띠, 양식 없는 연체의 경고 띠와 [AI 도우미]
  - 머리와 상태 배지: [로그아웃] 조용한 버튼, 승인 목록 [전체]의 배지 색
  - 이용자 화면 회귀: 빈 대화와 오류 띠·점 세 개가 B 스크린샷과 같다
- [x] 3.2 [오늘]의 다시 읽기를 확인한다. 쓰는 요청 전에 알린다. 확인: "다시 읽음" 시나리오대로 수가 바뀐다
  - 확인용 DB의 승인 대기 초안 하나를 [승인 목록]에서 승인(또는 반려)하고 [오늘]로 돌아온다
  - 실제로는 사용자 승인 뒤 햇살의 처리 전 희망도서 1건을 [처리 완료]하고 [오늘]로 돌아와 1 → 0을 봤다(승인 대기 초안은 그대로 둠)
- [x] 3.3 예시 질문을 확인한다. **LLM 8회(두 방식 × 4개), 계정 `sunny-admin`·`forest-admin`, 부르기 전에 승인을 받는다.** 확인: 각 질문이 한 번만 가고 못 하는 분석 표시 없이 답이 온다. 초안 질문에는 [초안 보기]가 붙는다
  - 답과 결과를 `check-samples/polish-admin-layout.md`에 적고, 생긴 승인 대기 초안은 확인 뒤 반려한다
  - 맞지 않는 문구는 사용자와 정해 `EXAMPLE_QUESTIONS`를 고친다(design 결정 4에 적음)
  - 결과(사용자 결정: 화면만 확인하고 마무리): 8개 모두 한 번만 가고 못 하는 분석 표시·오류 없이 답이 왔다. 초안 질문 4개는 초안을 만들지 않아 [초안 보기]는 보지 못했다(버튼은 `add-admin-analytics-ui`의 검사가 본다). 문구는 고치지 않았고 답 내용 문제는 design.md 끝에 미룬 일로 적었다
- [x] 3.4 확인 결과와 미룬 일을 design.md 끝에 적고, 사용자 확인을 받은 뒤 archive 준비(`docs/roadmap.md` 상태·미룬 일)를 한다
