# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 이 change에는 서버 코드·API·DB 변경과 마이그레이션이 없다. 사용자가 손으로 하는 단계는 명령을 줄이지 않고, 어느 창(내 PC의 WSL 터미널·저장소 폴더 `/home/pollux/chaekbang-agent`, 브라우저)에서 하는지 함께 준다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다. 테스트 docstring에 요구사항 이름을 적는다.

## 1. 관리자 탭 깜박임 원인 찾기 (먼저, 범위 확인)

- [x] 1.1 개발 서버와 브라우저로 햇살 관리자 화면에서 여덟 탭을 차례로 눌러 깜박임을 재현하고(필요하면 성능 기록·느린 CPU), 원인과 고칠 곳을 design D4에 적는다. 확인: D4에 "원인: …, 고친 곳: …"이 있다. 원인이 서버 쪽이거나 이 change 범위를 넘으면 멈추고 알린다
- [x] 1.2 D4대로 고친다. 정적 검사로 막을 수 있는 원인이면 `tests/platform/test_web_ui.py`에 그 검사를 쓴다(예: 탭 `show()`가 뼈대 전에 상자를 비우지 않음). 확인: 새 테스트 통과, 브라우저에서 여덟 탭을 두 번씩 눌러 깜박임 없음(스펙 "관리자 탭 바꾸기의 깜박임 없음")

## 2. 운영자 화면

- [x] 2.1 `tests/platform/test_web_ui.py`에 "운영자 로그인 카드"의 "같은 카드 규칙", "운영자 현황판 표 정렬"의 "머리와 칸의 맞춤"·"같은 머리의 표", "에이전트 칸의 기관 고르기"의 "글자로만", 고친 "운영자 현황판 내용"의 "쓰기 버튼 없음"(기관 고르기 포함) 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 2.2 design D1대로 로그인 카드 규칙을 `shared/base.css`로 옮기고 `login/login.css`·`operator/operator.css`·`operator/index.html`을 고친다. 확인: 2.1의 카드 테스트 통과, `tests/platform/test_web_ui.py`의 기존 "직원 로그인 카드" 테스트 통과
- [x] 2.3 design D2·D3대로 `operator/main.js`의 `table()`·`drawAgents`와 `operator.css`, `index.html`의 에이전트 칸 머리(기관 고르기)를 고친다. 확인: 2.1 전부 통과

## 3. 이용자 화면: 로그인 중 뒤 4자리

- [x] 3.1 `tests/platform/test_web_ui.py`에 "이용자 화면의 번호 로그인"의 "익명의 띠"(로그인 중 표시 숨김 시작)·"뒤 4자리의 출처"(응답에서 읽지 않음, 브라우저 저장소 없음, 로그아웃에서 지움) 테스트를 쓰고, 지금 "로그인 중"만 검사하는 기존 테스트가 있으면 새 문구에 맞게 고친다. 확인: 새 테스트가 실패한다
- [x] 3.2 design D6대로 `librarian/member.js`·`main.js`(·`index.html` 필요하면)를 고친다. 확인: 3.1 통과, `tests/platform/test_ui_copy.py` 통과

## 4. 이용자 화면: 대출·반납·희망도서 창

- [x] 4.1 `tests/platform/test_web_ui.py`에 "입력칸 칸의 제목과 닫기"의 "창 요소와 제목"·"닫기 버튼", "작은 창의 공통 동작"의 "창 요소", "대출·반납 창의 여러 권 처리"의 "똑같은 등록번호만"·"보내는 경로", "기존 API만 사용"의 경로 테스트(이용자 화면의 `GET /holdings`)를 쓰거나 고친다. 지금 `#desk`·`MODES`를 검사하는 기존 테스트를 새 구조에 맞게 고친다. 확인: 새·고친 테스트가 실패한다
- [x] 4.2 `shared/api.js`에 키오스크의 사본 찾기 함수(`GET /holdings?q=`)를 더하고, `librarian/index.html`에 대출·반납 창과 희망도서 창을 두고 `#desk`를 없앤다. design D5대로 `actions.js`를 로그인·희망도서 창과 새 대출·반납 창 파일로 나누고 `main.js` 조립과 `librarian.css`를 고친다. 확인: 4.1 통과, `tests/platform/test_web_ui.py`·`tests/platform/test_ui_copy.py` 전체 통과

## 6. 브라우저 확인에서 나온 고침(2026-12-10 사용자 확인)

- [x] 6.1 `tests/platform/test_web_ui.py`에 "화면 파일은 매번 확인"의 헤더·바뀌지 않은 파일 테스트를 쓰고, `app/main.py`의 `/ui` 마운트가 `Cache-Control: no-cache`를 붙이게 한다(운영자 로그인이 예전 `base.css` 캐시로 꾸밈 없이 보인 원인). 확인: 새 테스트 통과
- [x] 6.2 "가운데 대화 칸"(고침)과 "스크롤 막대 모양" 테스트를 쓰거나 고치고, `librarian.css`(대화 칸은 꽉 채우고 글은 안쪽 여백으로 가운데)와 `base.css`(스크롤 막대 색)를 고친다. 확인: 테스트 통과, headless로 1280×800·1920×1080에서 막대 자리 확인

## 5. 문서와 전체 확인

- [x] 5.1 `CLAUDE.md` 설계 원칙 8("이용자 화면에는 이름·번호를 보이지 않는다" → 번호 뒤 4자리만)과 도메인 용어의 회원 로그인 줄, `app/web/README.md`(구성 표의 운영자·이용자 파일, 운영자 화면 규칙, 회원 토큰·로그인 중 표시, 대출·반납·희망도서 입력칸 규칙과 입력 비우기, 기존 API 목록의 사본 찾기)를 고치고, `docs/roadmap.md` 개선 사항에 "키오스크의 사본 찾기 응답 축소(MVP 뒤)"를 적는다. 확인: 바뀐 줄을 알린다
- [x] 5.2 전체 `uv run pytest`와 `uv run ruff check . && uv run ruff format --check .`가 통과하고 `openspec validate polish-screens-feedback`이 통과한다. 확인: 통과 수를 알린다
- [x] 5.3 브라우저 확인(스펙의 "브라우저 확인" 시나리오 전부: 운영자 카드·표·기관 고르기, 관리자 탭, 키오스크 창 셋·여러 권 빌리기·반납하기·일부 실패·로그인 전 빌리기·겹친 창·뒤 4자리·700px 폭). 사용자가 서버를 띄운다(내 PC의 WSL 터미널, 저장소 폴더):
  ```bash
  cd /home/pollux/chaekbang-agent && docker compose up -d db && uv run uvicorn app.main:app --reload
  ```
  확인: 시나리오마다 결과를 표로 알린다
- [x] 5.4 **멈춘다.** 한 일을 요약하고 커밋할지 묻는다. PR 제목·본문 텍스트를 준다(push와 gh는 쓰지 않는다)

## Workflow follow-up

- 사람이 확인한 뒤 archive하고, `CLAUDE.md`의 "현재 단계"와 `docs/roadmap.md` 상태를 고친다.
