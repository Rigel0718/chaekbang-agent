# Tasks

## 1. 검사 테스트와 화면 스크립트 (Opus)

- [x] 1.1 `tests/platform/test_web_ui.py`에 이 change의 소스 검사를 먼저 더한다(design 결정 14). 처음에는 실패해도 된다. 확인: web-ui delta의 시나리오 가운데 브라우저 확인만이 아닌 것마다 테스트가 하나 이상 있고, docstring에 `[web-ui] 요구사항 / 시나리오`가 있다
  - `ALLOWED_CALLS`에 `"/librarian/curations": {"GET"}`을 한 줄 더한다
  - 시작 화면의 할 수 있는 일: "카드 셋", "셋째 카드를 고르는 곳"
  - 빈 대화의 예시 질문: "버튼 수와 문구", "바로 대화로"
  - 빈 대화의 이달의 추천: "읽는 필드"(`curation.` 필드가 `PublishedCuration`에 있음), "게시본이 없음"(실패 갈래에 문구 없음)
  - 빈 대화와 대화 중의 배치: "시작 거리는 한 곳에서 숨김"
  - 가운데 대화 칸: "한 폭 값"
  - 넓은 화면의 세 칸 배치: "넓은 화면 규칙", "버튼은 한 벌", "회원 칸의 안내"
  - 입력칸 칸의 제목과 닫기: "칸 제목", "닫기 버튼"
  - 기다림 표시: "AI 사서 답 기다림", "카드 뼈대"
  - 빈 결과의 다음 행동: "빈 결과 버튼"
  - 대화 줄의 오류 알림: "오류 띠", "보낸 글 되돌리기"
  - 입력칸 고정과 세로 화면: "스크롤하는 곳", "세로 화면 규칙"
  - 책 카드와 담은 책의 출판사: "카드와 담은 책이 읽는 값"(기존 카드 필드 계약 테스트의 대상에 `basket.js`를 더한다)
  - 외부 대출 안내: "처음 그린 화면", "보이는 조건"
  - 움직임 줄이기: "움직임이 있는 곳"
  - 기존 테스트 가운데 `loan_mode` 한 줄 검사는 고치지 않는다(design 결정 2). 위 띠 버튼 종류·높이 검사는 design 결정 12대로 헤더와 `.top .btn` 규칙을 두면 그대로 통과한다
- [x] 1.2 `shared/api.js`에 `publishedCurations()`(`GET /librarian/curations`)를 새로 만든다. 확인: "화면이 부르는 경로", "부르는 경로가 서버에 있음" 테스트 통과
- [x] 1.3 `librarian/actions.js`의 `MODES`에 `title`을 더하고 `render()`가 칸 제목에 넣는다(design 결정 7). 확인: "칸 제목" 테스트 통과
- [x] 1.4 `librarian/chat.js`를 고친다(design 결정 4·5·6·8). 확인: 예시 질문·이달의 추천·시작 거리·기다림·빈 결과·오류 테스트 통과
  - `EXAMPLE_QUESTIONS`(4개, design 결정 5의 처음 문구), `SKELETON_COUNT = 2`
  - `add`·`reset`에서 시작 거리 숨김·보임과 `is-empty` 클래스를 함께 바꾼다
  - 기다림: 점 세 개 + 진행 문구, 찾기·아래 단·모두 찾기의 카드 뼈대. `LOWER_WAITING` 없앰. 0권·실패로 대화로 넘어가면 뼈대를 지운다
  - 빈 결과: "찾은 책이 없어요." + [AI 사서에게 묻기](한 번) + [희망도서 신청]
  - 오류: `role="alert"` 띠, 대화 실패 때 `ui.restoreInput(userText)`(고른 책·`AbortError`·401·404는 빼고)
  - `showPicks(curation)`: 제목·소개·앞 3권 카드, 기존 `cardOptions`
- [x] 1.5 `librarian/main.js`를 고친다(design 결정 1·2·3·5·6). 확인: 시작 화면·예시 질문·외부 대출 안내 테스트와 기존 `loan_mode` 한 줄 테스트 통과
  - `loadGuide`: `internal` 한 줄로 [대출·반납], 셋째 카드, 외부 대출 안내를 정하고 `catch`에서 안내 숨김·희망도서 카드
  - 예시 질문 버튼 만들기(`busy`·`searching`이면 무시), `restoreInput`(입력칸이 빌 때만)
  - 이달의 추천 불러오기: `loadGuide`를 부르는 세 곳에서 함께, 실패는 조용히 숨김, 401은 로그인 화면
- [x] 1.6 `shared/card.js`에 `metaLine(book)`을 새로 만들어 카드의 저자 줄을 "저자 · 출판사 …"로 바꾸고, `librarian/basket.js`의 담은 책 줄에 같은 줄을 더한다(design 결정 13). 확인: "카드와 담은 책이 읽는 값" 테스트와 기존 카드 필드 계약 테스트 통과
- [x] 1.7 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .`을 돌린다. 남은 실패가 HTML·CSS 작업(2번 묶음) 몫인지 확인하고 멈추고 알린다

## 2. HTML·CSS 배치와 문서 (Sonnet)

참고 시안: `check-samples/ui-direction/layout-responsive.html`(git 제외)과 `responsive-shots/`. 시안의 구조와 미디어 질의를 따르되, 실제 id·클래스·숨김 조건은 지금 `index.html`의 것을 지킨다.

- [x] 2.1 `librarian/index.html`을 고친다(design 결정 1·3·4·7·12). 확인: "카드 셋", "닫기 버튼", "처음 그린 화면"(외부 대출 안내), "버튼은 한 벌", "회원 칸의 안내", 기존 "버튼 종류" 테스트 통과
  - 위 띠: `<header class="top">` 안을 메뉴 묶음 `.menu`(표시·기관 이름·"AI 사서", `.top-info`, [대출·반납], [희망도서 신청], [새 대화], [직원 로그인])와 회원 묶음 `.member`("회원" 제목, 안내 "로그인하면 책을 담고 빌릴 수 있어요.", [회원 로그인], [담은 책], "로그인 중", [로그아웃])로 나눈다. 버튼 id·클래스·`hidden`은 그대로다
  - `.top-info`: `#due`와 그 아래 `#loan-note`(`hidden`, "대출·반납은 데스크에서 해 주세요.")
  - 시작 화면: 안내 위에 카드 셋(셋째 둘, 빌리기·반납은 `hidden`). 문구는 design 결정 1의 표. 시작 화면 안에 `<button>`·`<a>`를 두지 않는다
  - 칸 머리: `<h2 id="desk-title">`, 탭, [닫기](`btn btn-quiet`, 글자 "닫기"). `×`·`aria-label="닫기"` 없앰, 칸은 `aria-labelledby="desk-title"`
  - `#empty`: 제목, 예시 질문 줄, 이달의 추천 줄(`hidden`으로 시작). 설명 문단은 없앤다
- [x] 2.2 `librarian/librarian.css`를 고친다(design 결정 4·8·9·10·11·12). 시각 값은 `base.css` 토큰만, 채운 버튼은 영역마다 하나다. 확인: "색 직접 값 없음", "한 폭 값", "넓은 화면 규칙", "스크롤하는 곳", "세로 화면 규칙", "움직임이 있는 곳", 기존 "누르기 쉬운 크기" 테스트 통과
  - 높이: `.app` `height: 100dvh`, `body`는 스크롤하지 않음, 대화 줄·시작 거리·담은 책 목록만 `overflow-y: auto`, 입력칸과 개인정보 안내는 대화 칸 맨 아래
  - 가운데 칸: `--chat-w: 800px` 하나, `.chat-col`에 `max-width`와 `margin-inline: auto`, 옛 `max-width: 760px` 셋 없앰
  - 위 띠 배치(기본): `.menu { display: contents }`, [직원 로그인]은 `order`로 끝, `.top-info`는 운영 시간과 안내 두 줄
  - 세 칸 배치: `@media (min-width: 1440px) and (orientation: landscape)`에서 `.app` 그리드 `260px | 대화 | 300px`, `.top { display: contents }`, 왼쪽 메뉴 세로 줄(버튼 폭 100%, [직원 로그인] 맨 아래), 오른쪽 회원 칸과 담은 책(바탕 `--alt`), 로그인 전에는 회원 칸이 오른쪽 전체, "회원" 제목·안내는 이 배치의 로그인 전에만
  - 세로: `@media (max-width: 900px), (orientation: portrait)`
  - 시작 화면 카드: 세 칸 가로(세로 화면은 한 줄씩), `--card` 바탕·테두리·`--r-lg`
  - 빈 대화: `.chat-col.is-empty`에서 입력칸을 제목 아래로(`order`), 자동완성은 아래로 펼침
  - 예시 질문: 보조 버튼 줄(감싸기), 이달의 추천: 제목·소개·카드 줄
  - 칸 머리: 제목 왼쪽, [닫기] 오른쪽, 탭은 아래 줄
  - 기다림: `.dots` 점 세 개 `@keyframes`(투명도만, 1.2초), `.skeleton` 카드 뼈대(움직임 없음, `--alt`)
  - 오류: `.alert.alert-error`(`--danger` 왼쪽 테두리, `color-mix` 바탕)
- [x] 2.3 `app/web/README.md`와 `docs/ui-ux.md`를 고친다. 확인: README 규칙에 아래 줄들이 있고 `docs/ui-ux.md`의 B 몫 ☐가 정리돼 있다
  - README 기존 API 목록에 게시된 큐레이션 `/librarian/curations`
  - README 규칙: 두 배치(1440px 이상 가로는 세 칸, 그 밖은 위 띠, 세로는 한 칸)와 HTML 한 벌, 가운데 대화 칸(`--chat-w`), 입력칸 고정, 시작 화면 카드, 빈 대화의 시작 거리(예시 질문은 `chat.js` 상수, 이달의 추천은 최근 게시본 하나·3권), 칸 제목과 [닫기], 기다림·빈 결과·오류의 모양, 출판사 이름표(`metaLine`), 외부 대출 안내, 움직임(점 세 개만)
  - README 운영 안내: 키오스크 PC의 화면 배율은 100~125%를 권한다(세 칸 배치)
  - `docs/ui-ux.md`: 상태 줄의 ☐ 1·2·5, 6절 칸, 7절 이용자 배치(세 칸 배치 그림 더함)와 예시 질문 ☐를 이 change 결과로 고친다. 미룬 것은 9절에 남긴다
- [x] 2.4 `uv run pytest`와 `uv run ruff check . && uv run ruff format .`이 통과하면 멈추고 알린다

## 3. 브라우저 확인 (Opus)

- [x] 3.1 확인 준비. 서버·DB를 켜기 전에 알린다. 확인: 확인용 DB에 햇살 기관의 게시된 큐레이션이 하나 이상 있다
  - 확인용 DB `chaekbang_check`에서 `select id, title from curations where library_id=1 and status='published'`로 게시본이 있는지 먼저 본다
  - 없으면 LLM 없이 기존 REST 승인 흐름으로 하나 만든다: `sunny-admin`으로 `POST /curations`(책 3~10권) → `POST /curations/{id}/submit` → `POST /curations/{id}/approve`. 쓸 명령을 먼저 보여 준다
- [x] 3.2 헤드리스 스크린샷을 네 크기(1920×1080, 1536×864, 1280×800, 세로 1080×1920)와 로그인 전·후로 `check-samples/polish-librarian-layout/`에 찍고, `check-samples/polish-librarian-layout.md`를 새로 만든다(B1…: 계정, 순서, 누를 것, 보여야 할 것, 스크린샷 이름). 이 단계에서는 LLM을 부르지 않는다. 확인: 문서와 스크린샷이 있고 네 크기 모두 가로 스크롤이 없다
  - 배치: 1920·1536은 세 칸(오른쪽 칸이 로그인 상태에 따라 바뀜), 1280은 위 띠, 세로는 한 칸과 [담은 책]
  - 가운데 대화 칸: 알림·칸·결과·입력칸이 같은 폭 안에 있음
  - 입력칸 고정: 긴 대화를 맨 위까지 올려도 입력칸과 개인정보 안내가 그 자리에 있음(높이 800 포함)
  - 햇살·푸른숲 시작 화면 카드 셋(셋째 카드 다름)
  - 빈 대화: 제목 아래 입력칸, 예시 질문, 이달의 추천(햇살), 게시본 없는 기관은 줄이 없음
  - 푸른숲 운영 시간 아래 외부 대출 안내(위 띠와 왼쪽 메뉴 둘 다)
  - 칸 머리: 회원 로그인·대출·반납·희망도서 신청 제목과 [닫기]
  - 출판사: 카드와 담은 책 줄의 "저자 · 출판사 …", 출판사 없는 책은 저자만
  - 기다림: 찾기 카드 뼈대(느린 연결 흉내), 빈 결과("모두 찾기"로 없는 말), 오류 띠(서버를 잠시 끄거나 요청 막기)
  - 움직임 줄이기에서 점 세 개가 멈춤
  - (확인 중 더함) 1280×800 빈 대화에서 [희망도서 신청] 칸을 열면 페이지가 넘쳐 입력칸이 잘렸다. `librarian.css`에서 칸이 열린 동안 빈 대화 제목을 숨겨 고쳤다
- [x] 3.3 예시 질문 확인. **LLM을 부르기 전에 횟수(약 4회: 예시 질문 하나씩)와 계정을 알리고 승인을 받는다.** 승인 뒤 각 예시 질문의 답을 적는다. 확인: `check-samples/polish-librarian-layout.md`에 문구별 답 요약과 고칠 문구 제안이 있다
  - 볼 것: 대화가 시작되면 시작 거리가 사라지고 입력칸이 아래에 붙음, 점 세 개 기다림, 추천 카드가 소장 도서
  - 빈 결과의 [AI 사서에게 묻기]·두 단계의 [AI 사서에게 묻기]는 이 횟수에 넣지 않는다. 누르게 되면 다시 묻는다
- [x] 3.4 사용자 확인 결과를 design에 "확인 결과와 미룬 일"로 적는다. 고칠 것은 tasks에 더해 알리고, 이 change 밖의 일은 `docs/ui-ux.md` 9절로 보낸다

## 4. 확인 뒤 추가 수정 (Opus)

사용자 요청(2026-12-04): 카드 버튼 이름과 비슷한 책 보이는 방식, 세 칸 배치의 넓은 대화 칸, 한 줄 카드 1~3장. 스펙 delta를 먼저 고쳤다("가운데 대화 칸" 고침, "책 카드 줄"·"카드의 비슷한 책 찾기" 새로 만듦).

- [x] 4.1 `tests/platform/test_web_ui.py`에 소스 검사를 먼저 더하고 고친다. 확인: 새 시나리오마다 테스트가 있고 docstring에 `[web-ui] 요구사항 / 시나리오`가 있다
  - 가운데 대화 칸: "한 폭 값"(대화 칸과 말풍선이 `--chat-w`를 가리킴), "세 칸 배치의 넓은 대화 칸"
  - 책 카드 줄: "한 줄 최대 3장"
  - 카드의 비슷한 책 찾기: "버튼 이름과 부르는 곳", "카드 안 펼치기 없음", "대화 줄에 더함"
- [x] 4.2 `shared/card.js`: 버튼을 [비슷한 책 찾기](`options.onSimilar(book)`)로 바꾸고, 카드 안 펼치기(`.similar` 자리, 카드 본문 누르기, `card.expand`, `loadSimilar`)를 없앤다. `shared/base.css`에서 쓰지 않게 된 `.similar`·`.similar-note`·카드 본문 누르기 모양을 지운다
- [x] 4.3 `librarian/chat.js`: 비슷한 책 결과 블록(뼈대 → 카드 / "비슷한 책이 없어요." / 오류 띠)을 새로 만든다. 버튼은 이용자 말풍선 "『제목』과(와) 비슷한 책" + 블록을 대화 줄 끝에, 찾은 책이 한 권이면 그 카드 아래에 제목 붙은 블록. 요청은 `pending`에 넣어 [새 대화]·비우기가 끊는다. LLM·서버 세션 없음
- [x] 4.4 `librarian/librarian.css`: 세 칸 배치에서 `.chat-col { max-width: none }`, 말풍선 `max-width: var(--chat-w)`, 카드 줄 `minmax(max(320px, (100% - 2칸 간격) / 3), 1fr)`
- [x] 4.5 `uv run pytest`와 `uv run ruff check . && uv run ruff format .` 통과
- [x] 4.6 문서: design 결정 15·16 새로 쓰고 "확인 결과와 미룬 일"에 이 수정을 적는다. `app/web/README.md`(대화 칸 폭, 카드 줄, 비슷한 책 찾기), `docs/ui-ux.md` 9절("[비슷한 책] 버튼"은 B에서 함), `check-samples/polish-librarian-layout.md`에 B17~ 확인 항목
- [x] 4.7 헤드리스 스크린샷 다시 찍기(네 크기, 서버 켜기 전에 알림, LLM 없음). 확인: 가로 넘침 0, 1920은 카드 3장, 비슷한 책이 대화 줄에 더해짐

## Workflow follow-up

- 사용자 확인 뒤 `/opsx:archive`. `docs/roadmap.md`에 적을 것
  - B 줄의 이름(`polish-librarian-layout`)과 상태
  - 확정된 기본값: 이용자 화면 배치(1440px 이상 가로는 세 칸·그 밖은 위 띠·세로는 한 칸, 가운데 대화 칸 800px, 입력칸 고정, 시작 카드, 시작 거리, 칸 제목, 기다림·빈 결과·오류 모양, 출판사 이름표), 근거 `docs/ui-ux.md`와 `app/web/README.md`
  - 미룬 일: design의 "미룬 일"(카드 누르기 = 담기·[비슷한 책], 위 띠 운영 시간, 숫자 패드, 화면 안 확인창, [다시 하기], 예시 질문 관리, 이달의 추천 기간 규칙, 세 칸 배치의 로그인 전 오른쪽 칸 내용)
  - 다음 change: C 관리자 화면
- `CLAUDE.md` 현재 단계
- 커밋은 요청할 때만, PR은 제목·본문 텍스트만
