# Tasks

화면 파일만 바꾼다. 서버·API·DB 변경 없음. LLM·외부 API 호출 없음. 묶음마다 끝에서 멈추고 알린다.

## 1. 작은 창 공통 부품

- [x] 1.1 `tests/platform/test_web_ui.py`에 `platform/web-ui` delta "작은 창의 공통 동작"의 소스 검사 시나리오(창 요소, 닫는 길)를 먼저 더한다(docstring `[web-ui] 요구사항 / 시나리오`). 창 요소 시나리오는 창을 만드는 2.1·3.1에서 더한다. 확인: 새 검사가 실패 상태로 모인다
- [x] 1.2 `shared/dialog.js`를 새로 만든다(design D1·D2: `showModal`, `cancel` → 같은 닫기 함수, 바깥 누르기 코드 없음, 첫 입력칸 초점, 닫을 때 `onClose`와 초점 되돌리기). `shared/base.css`에 `.dialog`·`.dialog-wide`·`.dialog-head`·`::backdrop`과 새 색 토큰 `--scrim`(값 하나, 화면에 어두운 모드가 없음)을 더하고, 열기·닫기 투명도 움직임은 움직임 줄이기에서 끈다. 확인: 1.1 중 공통 부품 검사, 색 직접 값 없음·움직임이 있는 곳 검사 통과
- [x] 1.3 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 2. 관리자 화면: [책 목록]으로 모으기와 등록 창

- [x] 2.1 테스트를 먼저 고치거나 더한다: 탭과 운영 방식(여덟, `imports` 없음, 보이는 조건), 장서 가져오기 화면(창의 자리), 파일 고르기 모양, 장서 화면의 상태 바꾸기(방식에 따른 줄 행동), 책 등록(방식에 따른 창), 회원 화면(등록 창), [오늘] 할 일(`imports` 주소 없음), 도서 분류(한 곳). 기존 가져오기·책 등록·회원 등록 검사는 새 자리를 보게 고친다. 확인: 새 검사가 실패 상태로 모인다
- [x] 2.2 `admin/index.html`: [책 가져오기] 탭과 `panel-imports`를 지우고 그 내용을 [책 목록] 안 `import-dialog`(넓은 창, 제목 "파일로 넣기")로 옮긴다. `register-form`은 `register-dialog`(제목 "책 등록"), `member-form`은 `member-dialog`(제목 "회원 등록")로 옮긴다. `classify-imports` 묶음을 지운다. 확인: HTML 검사 통과
- [x] 2.3 `admin/main.js`(design D3: 두 방식 모두 [책 목록], `importsEnabled`·`tabs.imports` 없앰, `collection`에 `mode()` 넘김, [도서 분류] 하나), `admin/collection.js`(방식별 창, 외부 대출 줄은 상태 글자, 적용 뒤 닫으면 표 다시 읽기, 등록 성공·실패 때 창), `admin/imports.js`(창을 열 때 목록 읽기, 닫을 때 선택·오류·요약 비우기), `admin/members.js`(design D5), `admin/today.js`(design D4)를 고친다. 확인: 2.1 검사 통과
- [x] 2.4 `admin/admin.css`에서 쓰지 않는 끼어드는 칸 모양을 정리하고 창 안 배치(입력칸 두 줄, 넓은 창의 표 스크롤)를 더한다(공통 토큰만). `tests/platform/test_ui_copy.py`로 새 문구를 확인한다. 확인: 문구·색 검사 통과
- [x] 2.5 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 3. 키오스크 회원 로그인 창

- [x] 3.1 테스트를 먼저 고치거나 더한다: 이용자 화면의 회원 로그인(로그인 창), 입력칸 칸의 제목과 닫기(모드 표에 `login` 없음, 창 머리의 [닫기]), 회원번호 칸 없음·자동 완성 검사가 새 자리의 번호 칸을 보게. 확인: 새 검사가 실패 상태로 모인다
- [x] 3.2 `librarian/index.html`에 `login-dialog`를 새로 만들고 번호 칸을 옮긴다. `librarian/actions.js`(design D6: `MODES.login` 없앰, `openLogin`·`askLogin`이 창을 엶, 성공 뒤 `pending` 이어 하기, 닫으면 `pending` 버림), `librarian/main.js`(`resetAll`에서 창 닫기, 403 뒤 창 열기)를 고친다. 확인: 3.1 검사와 기존 이용자 화면 검사 통과
- [x] 3.3 `librarian/librarian.css`에서 로그인 모드 칸 모양을 정리한다. `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 4. 채팅 입력칸과 직원 로그인 카드

- [x] 4.1 테스트를 먼저 더하거나 고친다: 채팅 입력칸의 보내기 아이콘(이름·글자 없음·인라인 그림, 입력칸 줄 여백), 위 띠 버튼 위계, 직원 로그인 카드. 확인: 새 검사가 실패 상태로 모인다
- [x] 4.2 `librarian/index.html`·`librarian.css`, `admin/index.html`·`admin.css`(필요하면 `admin/chat.js`·`librarian/chat.js`의 버튼 글자 바꾸는 곳)를 design D7대로 고친다. `login/index.html`·`login.css`를 design D8대로 고친다. 확인: 4.1 검사 통과
- [x] 4.3 `app/web/README.md`(관리자 탭·배치, 책 가져오기·책 목록·회원, 회원 로그인, 버튼 높이, 로그인, 새 `shared/dialog.js`)를 고친다. `uv run pytest`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 5. 브라우저 확인 (헤드리스, 확인용 DB)

- [x] 5.1 `check-samples/polish-ui-dialogs.md`(git 제외)에 확인 항목을 적는다: delta의 "브라우저 확인" 시나리오마다 계정(자체 대출·외부 대출 관리자, 두 키오스크), 화면 크기(1920×1080·1536×864·1280×800, 700px 폭, 세로 키오스크 1080×1920), 할 일, 보여야 할 것, 페이지 가로 넘침 0. 확인용 DB `chaekbang_check`에 쓰는 것(책 등록, 상태 바꾸기·반납, 가져오기 미리 보기·적용·삭제, 회원 등록·수정, 회원 로그인, 빌리기)과 되돌리는 방법(확인 전 `pg_dump -Fc` 덤프, 끝나고 `pg_restore --clean`)을 함께 적는다. 비밀번호와 회원 휴대폰 번호는 항목·출력·스크린샷 이름에 남기지 않는다. 확인: 항목 수가 브라우저 확인 시나리오 수 이상
- [x] 5.2 서버·확인용 DB를 켜기 전에 무엇을 켜고 무엇을 쓰는지 알리고 승인받은 뒤, 덤프를 뜨고 확인을 돈다. AI 사서·AI 도우미 보내기는 응답을 가로채 LLM을 부르지 않는다. 개발 DB(`chaekbang`)는 쓰지 않는다. 확인: 항목마다 결과와 스크린샷, 넘침 0
- [x] 5.3 덤프로 확인용 DB를 되돌리고, 확인에서 고친 것을 반영해 `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 6. 확인에서 나온 고침

- [x] 6.1 `admin/collection.js`의 같은 이름 두 번 선언(`register` 함수와 창)으로 관리자 화면 스크립트가 읽히지 않던 것을 고친다(창은 `registerDialog`). 소스 검사가 못 잡아 `tests/platform/test_web_ui.py`에 화면 스크립트 문법 검사(`node --check`)를 더한다
- [x] 6.2 작은 창에서 마지막 칸 다음 Tab이 브라우저 주소 칸으로 나가던 것을 `shared/dialog.js`가 양 끝에서 돌리게 고치고, 키오스크 로그인 실패 뒤 꺼졌던 [로그인]에서 빠진 초점을 번호 칸으로 돌린다(`librarian/actions.js`). 소스 검사 `test_dialog_keeps_tab_inside`를 더한다

## 7. 확인 뒤 더한 것: 용어와 대화 폭 (2026-12-04 사용자 확인)

- [x] 7.1 테스트를 먼저 고치거나 더한다: 화면 용어(탭 목록 [도서 목록], 관리자 이름표에 "책 목록"·"책 등록"·"책 가져오기" 없음), 채팅 입력칸의 폭과 가운데 대화 칸(공통 `--chat-w` 720px 하나, 입력칸 줄·말풍선), 기존 "책 목록"·"책 등록"을 찾는 검사를 새 이름으로. 확인: 새 검사가 실패 상태로 모인다
- [x] 7.2 design D11대로 관리자 HTML·스크립트의 이름표와 탭을 가리키는 확인창 문장을 고친다. design D10대로 `base.css`에 `--chat-w`를 두고 이용자·관리자 CSS의 말풍선·입력칸 줄 폭을 맞춘다. 확인: 7.1 검사와 문구·색 검사 통과
- [x] 7.3 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 8. 확인 뒤 더한 것: [도서 목록] 줄 행동과 [회원]

- [x] 8.1 테스트를 먼저 고치거나 더한다: 장서 화면의 상태 바꾸기(두 방식 모두 상태 고르기, [반납]은 `internal`만), 회원 화면(칸 머리 순서, "연체 순", 줄에 버튼 없음, 회원 정보 창), 작은 창의 공통 동작(회원 정보 창 요소), 관리자 표의 줄 행동. 확인: 새 검사가 실패 상태로 모인다
- [x] 8.2 `collection.js`를 design D12대로, `index.html`·`members.js`·`admin.css`를 design D13대로 고친다(줄 펼침을 없애고 회원 정보 창, 수정·삭제를 창으로). 확인: 8.1 검사 통과
- [x] 8.3 `app/web/README.md`(용어, 대화 폭, 도서 목록 줄 행동, 회원 정보 창)를 고친다. `uv run pytest`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 9. 다시 브라우저 확인

- [x] 9.1 `check-samples/polish-ui-dialogs.md`에 새 항목(대화 폭 720px, 관리자 이름표, 푸른숲 상태 고르기, [회원] 칸 머리·"연체 순"·회원 정보 창의 보기·수정·삭제 실패)을 더하고, 서버·확인용 DB를 켜기 전에 알리고 승인받는다
- [x] 9.2 덤프를 다시 뜨고 헤드리스 확인을 돈다(쓰는 것: 묶음 5와 같고, 푸른숲 상태 바꾸기·회원 정보 창 수정이 더해짐). 끝나면 덤프로 되돌리고 `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## Workflow follow-up

- 사람이 확인한 뒤 archive한다. archive 전에 `docs/roadmap.md`에 이 change의 줄(상태·확인)을 더하고 design "미룰 일"을 적는다. CLAUDE.md "현재 단계"의 다음은 연체 안내 기본 양식(change A), 그 뒤 운영 방식 없애기와 [도서 등록] 창 통합(새 change)이다.
- 커밋은 사용자가 요청할 때만, PR은 제목·본문 텍스트만 준다.
