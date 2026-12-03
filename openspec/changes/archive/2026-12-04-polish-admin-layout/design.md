# Design

## Context

- 관리자 화면은 `app/web/public/admin/`의 정적 파일이다. 한 페이지에 탭 여덟이고, `main.js`가 탭 모듈(`createChat`, `createApprovals` …)을 조립한다. 탭 모듈은 `{ show() }`를 돌려주고, `showTab`이 주소 hash로 고른 탭의 `show()`를 부른다. 기본 탭은 `DEFAULT_TAB = "chat"`이고, 숨긴 탭 주소도 기본 탭으로 간다.
- 운영 방식은 `main.js`의 `loadLibrary`가 `api.library()`의 `loan_mode`를 한 번 읽어 `overdueEnabled`·`collectionEnabled`·`importsEnabled`로 바꾼다. 테스트가 관리자 스크립트에서 `loan_mode`가 한 번만 나오는지 검사한다.
- 승인 대기 수는 `refreshPendingCount`가 종류마다 `approvalPending(kind)`(목록 전체, 쪽 나눔 없음)를 불러 더하고 탭 배지에 넣는다.
- 지금 상태(관찰, `check-samples/polish-admin-layout/now/`)
  - [AI 도우미] 빈 화면은 빈 `#chat-thread`(최소 높이 240px)와 그 아래 입력칸뿐이다. 기다림은 `.reply-status` 회색 글자("살펴보는 중…"), 실패는 `.reply-error` 빨간 글자다.
  - 오류는 모두 `.error-line`(빨간 글자) 14곳이다. HTML 7곳은 `role="alert"`가 있고, 스크립트가 만드는 `li.error-line`·`p.error-line`은 없다.
  - 빈 결과는 `.empty-note` 한 줄이고, 오늘의 연체 409는 서버 문구 뒤에 `NO_TEMPLATE_HELP` 글자를 붙인 `error-line`이다.
  - 기다림 표시는 오늘의 연체의 "불러오는 중…" 하나뿐이다. 다른 탭은 응답이 올 때까지 비어 있다.
  - 표 줄: [회원] `button("수정")`(보조)·`button("삭제", …, "btn danger")`(빨간 테두리), [휴관일] `btn danger`, [책 목록] "대출 중" 글자와 보조 [반납], 큰 `select`, [희망도서] `.member-row` 그리드라 [처리 완료]가 폭 전체다. [책 가져오기] 미리 보기 요약의 [삭제]도 `btn danger`다.
  - 파일 칸은 `<input type="file" required>`가 그대로 보이고 [올리기]는 늘 켜져 있다. 미리 보기가 생기면 `ui.form.reset()`으로 선택을 비운다.
  - 머리의 로그인 아이디는 기관 이름 옆에 있고 [로그아웃]은 보조 버튼이다.
- 오류 띠(`.alert`, `.alert-error`), 점 세 개(`.dots`, `@keyframes dots`), 카드 뼈대(`.skeleton`)는 B에서 `librarian.css`에 만들었다. 움직임 요구사항은 "점 세 개에만"이고 화면을 가리지 않는다.
- [오늘]에 필요한 값은 모두 기존 응답에 있다(탐색에서 확인).
  - 승인 대기: `GET /curations`·`/overdue-notice-templates`·`/purchase-requests`의 `?status=pending_approval`. 목록 전체라 길이가 곧 수다.
  - 희망도서: `GET /book-requests?offset=0&limit=1`의 `total`과 `items[0].created_at`. 최신순 정렬이다.
  - 연체: `GET /overdue-notices/today`의 `total`. 확정된 양식이 없으면 409 "승인한 연체 안내 양식이 없어요."
  - 가져오기: `GET /holding-imports?limit=1`의 `items[0]`(`filename`, `status`, `created_at`, `applied_at`)
  - 운영: `GET /library/guide`(관리자 토큰 가능)의 `registered`, `today`(`status` open·closed·unknown, `spans`, `open_now`, `closed_reason`), `next_days`(오늘부터 7일, `date`, `label`, `status`)

## Goals / Non-Goals

**Goals:**
- 첫 화면에서 할 일과 그 탭으로 가는 길이 보인다.
- 기존 API, 버튼 세 종류, 토큰, 문구 규칙 안에서 모양과 배치만 바꾼다. 동작(요청, 확인창, 상태 전이)은 그대로다.

**Non-Goals:**
- 서버·API·DB·스키마 변경, 새 집계 API
- [AI 도우미] 입력칸 고정(이용자 화면처럼 대화 줄만 스크롤). 관리자 대화는 지금처럼 페이지가 스크롤한다
- 탭 묶기, 화면 안 확인창, 줄 끝 "…" 메뉴, 파일 끌어다 놓기
- 승인 목록 상세의 [반려]·[게시 내리기] 모양(상세 안 버튼이고 목록 줄이 아님)

## Decisions

### 1. [오늘]은 탭 모듈 하나, 운영 방식은 넘겨받는다

- `today.js`(새로 만든다)의 `createToday(ui)`가 `{ show() }`를 돌려준다. `main.js`가 다른 탭처럼 조립하고, `DEFAULT_TAB = "today"`로 바꾼다. 숨긴 탭 주소의 세 줄은 그대로 `DEFAULT_TAB`으로 가므로 [오늘]이 열린다.
- 운영 방식은 `ui.mode()`(`"internal"` | `"external"` | `null`)로 넘긴다. `main.js`의 `loadLibrary`가 이미 정한 변수로 만든다. `today.js`는 `loan_mode`를 읽지 않는다(도서관 안내 응답에도 `loan_mode`가 있지만 쓰지 않는다).
- 승인 대기 종류는 승인 목록과 같은 `enabledKinds()`를 넘긴다.
- 줄 버튼은 `location.hash = "<탭>"`로 간다. 탭 이동은 `hashchange` → `showTab` 한 길이다.
- 다른 안: [오늘]에 묻기 입력칸을 두기(시안 A). 입력칸이 [AI 도우미]와 둘로 갈라져 뺐다(사용자 결정).

### 2. 할 일 줄은 따로 읽고, 채운 버튼은 첫 남은 일 하나

- 줄 셋의 요청과 도서관 안내는 `Promise.allSettled`로 함께 보내고, 줄마다 결과를 그린다. 한 줄이 실패하면 그 줄 자리에 오류 띠(`GENERIC_ERROR` 또는 서버 문구)를 둔다. 401이면 로그인 화면이다.
- 채운 버튼: 모든 줄의 수가 온 뒤 "수가 1 이상인 첫 줄"을 정해 그 버튼만 `primary`, 나머지는 `btn`이다. 마지막 가져오기 줄은 수가 없으므로 채우지 않는다. 연체 409 줄의 [AI 도우미]도 보조다.
- 0인 줄: 줄 머리 숫자 `0`과 흐린 글자 "승인할 초안이 없어요." / "처리 전 희망도서가 없어요." / "연체 중인 대출이 없어요."(지금 탭의 빈 문구와 같은 말). 버튼은 남긴다(보조).
- 줄 문구(☐ 화면을 보고 다듬는다)
  - 승인할 초안: 제목 "승인할 초안", 설명은 0이 아닌 종류만 "큐레이션 1 · 연체 안내 양식 1 · 구매 요청서 2"
  - 처리 전 희망도서: 설명 "최근 신청 11월 23일"(`items[0].created_at`)
  - 오늘 연체: 설명 없음. 409면 숫자 자리 없이 경고 띠(서버 문구 + [AI 도우미])
  - 마지막 가져오기: 숫자 자리에 "N일 전"(기록의 `applied_at`이 있으면 그것, 없으면 `created_at`, 브라우저 날짜로 셈), 제목 "마지막 가져오기 11월 6일", 설명 "export.xlsx · 적용함"(미리 보기면 "미리 보기"). 기록이 없으면 "아직 가져온 파일이 없어요."(지금 탭 문구)
- 승인 대기 합은 탭 배지와 같은 수다. [오늘]이 센 합을 `ui.onPendingCount(n)`으로 넘겨 `main.js`가 배지를 고친다. 배지를 넣는 곳은 `setPendingCount`(새로 만든다) 하나로 모으고 `refreshPendingCount`도 그것을 쓴다.
- 날짜 머리("12월 4일 금요일")는 도서관 안내의 `today.date`로 만들고, 안내를 못 읽으면 브라우저 날짜다.

### 3. 오늘 운영은 도서관 안내 하나로

- `api.guide()`는 이미 `api.js`에 있다(이용자 화면). 관리자 화면 호출로 쓰므로 경로 목록은 그대로이고, 요구사항 "기존 API만 사용"의 관리자 목록에 "도서관 안내"를 더한다.
- `registered`가 false: "운영 시간을 등록하지 않았어요."
- `today.status` open: `spans`를 "10:00–18:00"(여러 개면 쉼표)으로, `open_now`가 true면 "운영 중" 배지(`--ok`). closed: "오늘은 휴관이에요."와 `closed_reason`. unknown: 등록 안 함과 같은 문구.
- 날 띠: `next_days` 7칸에 요일 한 글자, 오늘 칸은 주색 테두리, 휴관(`closed`)은 `--wait-bg`. 아래 한 줄에 휴관일 `label`을 쉼표로("휴관: 12월 7일(일), 12월 8일(월)"). 휴관이 없으면 그 줄을 두지 않는다.
- 다른 안: `GET /library/closures`로 90일 안의 다음 임시 휴관일. 정기 휴관(요일)은 빠지고 요청이 하나 늘어 뺐다.

### 4. [AI 도우미] 빈 화면은 B와 같은 방식

- `#chat-empty`(새로 만든다) 안에 제목 "무엇을 도와드릴까요?", 개인정보 안내, 예시 질문 줄을 둔다. 입력칸 폼은 HTML 자리 그대로이고, 패널에 `is-empty` 클래스와 CSS `order`로 빈 화면에서는 제목 아래, 대화 중에는 대화 아래에 둔다(B 결정 4와 같다. `#chat-empty`는 `display: contents`).
- 숨기고 보이는 곳은 `chat.js`의 `add`(숨김)와 `reset`(보임) 두 곳이다.
- `EXAMPLE_QUESTIONS = { internal: [...4], other: [...4] }`(새로 만든다). `createChat`은 `ui.exampleSet()`으로 고를 벌 이름을 받는다(`main.js`가 `overdueEnabled ? "internal" : "other"`). 버튼은 처음 `show()` 때 만든다(운영 방식을 읽은 뒤라서).
- 처음 문구(3번 묶음 확인에서 실제 답을 보고 고친다. B처럼 사용자가 정한다)
  - internal: 이번 달 대출이 많았던 분야 알려 주세요 / 1년 동안 한 번도 안 빌린 책 알려 주세요 / 어린이 책으로 큐레이션 만들어 주세요 / 희망도서로 구매 요청서 만들어 주세요
  - other: 어린이 책이랑 일반 책은 각각 몇 권이에요? / 분실되거나 훼손된 책 보여 주세요 / 어린이 책으로 큐레이션 만들어 주세요 / 희망도서로 구매 요청서 만들어 주세요
  - 근거: 운영 평가 시나리오(`evals/admin_agent/scenarios.py`)에서 맞게 답한 질문 꼴(`month-field`, `unborrowed-year`, `by-audience`, `lost-damaged`, `curation-*`, 구매 요청서). 외부 대출 기관은 대출 분석이 못 하는 분석(`external-loans`)이다.
- 누르면 `send(text)`를 바로 부른다. `busy`면 무시한다. 입력칸 글은 건드리지 않는다.
- 개인정보 안내 "회원 이름·번호는 적지 마세요."는 마침표가 있는 안내 문장이다.

### 5. 상태 부품을 공통 CSS로 옮긴다

- `base.css`로 옮김: `.alert`, `.alert-error`, `.alert-warn`(새로 만든다, `--wait`·`--wait-bg`), `.dots`와 `@keyframes dots`, `.skeleton-line`(새로 만든다, 표·목록용 한 줄 뼈대, `--alt` 바탕). `librarian.css`의 같은 규칙은 지운다. 이용자 화면 모양은 바뀌지 않는다.
- 관리자 도우미 `admin/ui.js`(새로 만든다)
  - `SKELETON_ROWS = 3`, `skeletonItems()`: 목록(`ul`)의 `li` 셋, `skeletonTable(columns)`: 표 자리의 줄 셋인 표
  - `alertBox(text, { warn, action })`: `role="alert"`인 띠. `action`은 보조 버튼 하나
  - `emptyLine(text)`: `.empty-note` 한 줄
- 오류: HTML의 `.error-line` 7곳은 클래스를 `alert alert-error`로 바꾸고 `:empty`면 숨긴다(지금의 `.error-line:empty`와 같은 방식). 스크립트가 만드는 오류 14곳은 `alertBox`로 바꾼다. `.reply-error`도 `alertBox`다. `.error-line`·`.reply-error` 규칙은 `admin.css`에서 지운다.
- 기다림: 각 탭의 읽기 함수 처음에 목록·표 자리를 `skeleton`으로 바꾸고, 결과를 그릴 때 `replaceChildren`으로 바꾼다. 이미 `replaceChildren`을 쓰는 곳이 대부분이라 바꿀 곳이 작다. [더 보기]로 덧붙이는 읽기에는 뼈대를 넣지 않고 [더 보기]만 끈다(지금 그대로).
- 오늘의 연체의 "불러오는 중…" 글자는 뼈대로 바꾼다. 409는 `alertBox(서버 문구, { warn: true, action: [AI 도우미] })`이고 `NO_TEMPLATE_HELP`는 지운다(요구사항 "관리자 화면의 회원 값" 수정).
- [AI 도우미] 기다림: `.reply-status` 안에 `.dots`(span 셋)와 진행 문구. `status` 사건이 오면 문구 글자만 바꾼다(점은 남김).
- 다른 안: 관리자 화면에만 다른 기다림 모양(글자). 5절이 "기다림·빈 결과·오류를 모양으로 구분"하라고 해서 이용자 화면과 같은 부품을 쓴다.

### 6. 표 줄 행동

- `button(text, onClick, "btn btn-quiet")`로 [수정]·[반납]·[취소], `"btn btn-quiet danger"`로 [삭제](회원·휴관일·가져오기 미리 보기). `admin.css`에서 `.btn.danger`를 `.btn-quiet.danger { color: var(--danger) }`로 바꾸고, 테두리 있는 위험 버튼 규칙은 승인 상세가 계속 쓰므로 `.detail .btn.danger`로 좁힌다.
- `table.grid td`는 높이 48px, 세로 여백 0. 줄 안의 버튼과 고르기 칸은 최소 높이 40px(관리자 버튼 높이)라 줄 높이 안에 들어간다. 고르기 칸은 글자 크기를 본문으로, 좌우 여백을 줄인다.
- "대출 중"은 `el("span", { className: "status", text: "대출 중" })`(공통 대출 상태 배지)로 바꾼다.
- [희망도서] 줄: `.member-row` 그리드 대신 `.req-row`(새로 만든다, flex: 글 묶음 + 오른쪽 버튼). 오류는 줄 아래에 띠로.
- 확인창 문구와 동작은 그대로다.

### 7. 파일 고르기

- HTML: `<form id="import-form" class="pick">` 안에 `<input id="import-file" class="visually-hidden" type="file" …>`, `<label for="import-file" class="btn">파일 고르기</label>`, `<div class="file-name"><p id="import-file-name">고른 파일이 없어요</p><p class="muted">대출 프로그램에서 내보낸 엑셀이나 CSV 파일</p></div>`, `[올리기]`(`primary`, `disabled`로 시작).
- `.visually-hidden`(새로 만든다, `base.css`): 1px 잘라 숨김. `display: none`이 아니라 Tab으로 초점이 가고, 입력칸에 초점이 있으면 이름표에 초점 테두리(`.pick input:focus-visible + label`)를 보인다.
- `imports.js`의 `syncFile()`(새로 만든다): 파일 이름·크기(KB, 반올림)와 [올리기] 꺼짐, 칸의 `has-file` 클래스를 정한다. 파일 선택이 바뀔 때(`change`)와 선택을 비우는 곳(`form.reset()` 뒤) 두 곳에서 부른다. 올리는 동안 꺼짐은 지금의 `setBusy`가 하고, 끝나면 `syncFile()`이 다시 정한다.
- 이름표는 `<button>`이 아니라 `<label>`이다(파일 선택 창을 여는 표준 방법). 문구 검사의 버튼 목록에는 들어가지 않지만, 문구는 버튼 규칙(명사형, 마침표 없음)을 따른다. "고른 파일이 없어요"는 한 줄 표시라 마침표가 없다.
- 다른 안: 숨긴 입력칸을 스크립트로 `click()`하는 [파일 고르기] 버튼. 레이블 방식이 스크립트 없이 키보드·화면 읽기 프로그램에서 동작해서 골랐다.

### 8. 머리와 상태 배지

- 머리: `<div class="who">`(표시, 기관 이름, "AI 사서")와 `<div class="me">`(새로 만든다, 로그인 아이디 + [로그아웃] `btn btn-quiet`).
- 상태 배지: 승인 목록 `statusLabel`과 함께 상태 클래스(`is-wait`, `is-ok`, `is-rejected`, 그 밖은 없음)를 붙이고, `admin.css`의 `.status-badge`를 바탕 + 글자 배지로 바꾼다. 지난 가져오기의 `record-applied`·`record-preview` 배지도 같은 색 규칙(`--ok`·`--wait` 계열)으로 맞춘다. 카드 바탕색 구분(적용함 채움, 미리 보기 점선)은 그대로다.

### 9. 테스트

- 소스 검사(`tests/platform/test_web_ui.py`, 1번 묶음에서 먼저 쓴다). docstring에 `[web-ui] 요구사항 / 시나리오`를 적는다.
  - 탭: 첫 탭이 `tab-today`, 숨기지 않음, `DEFAULT_TAB = "today"`(지금 `"chat"` 검사를 고침)
  - [오늘]: `today.js`가 부르는 `api.` 함수 목록, `loan_mode` 없음, 읽는 필드(`total`, `created_at`, `filename`, `status`, `applied_at`, 안내 필드)가 응답 스키마에 있음, `member_number`·`phone`·`name`·`lines`·`message`를 읽지 않음, 채운 버튼을 정하는 곳이 하나
  - 예시 질문: 상수 두 벌 × 4, other에 "대출" 없음, 클릭이 `send`를 부르고 `busy`면 돌아감, 숨김·보임이 `add`·`reset` 두 곳
  - 줄 행동: 관리자 스크립트에 `"btn danger"` 없음(승인 상세 제외), [삭제]는 `btn-quiet danger`, "대출 중"은 `status` 클래스, [처리 완료]는 `btn`
  - 파일: 입력칸 `visually-hidden`, `label for="import-file"`, [올리기] `disabled`, `syncFile`이 `change`와 `reset` 뒤에서 불림
  - 상태: `SKELETON_ROWS = 3`, 오류 요소가 모두 `role="alert"`, `admin.css`에 `.error-line`·`.reply-error` 색 규칙 없음, `.alert`·`.dots`·`@keyframes`가 `base.css`에만, 409 갈래에 `NO_TEMPLATE_HELP` 없음
  - 머리: [로그아웃] `btn btn-quiet`
- 기존 검사 중 바뀌는 것: 기본 탭 `"chat"`, 연체 409 안내 한 번, 점 세 개·오류 띠가 `librarian.css`에 있다는 검사(있으면 `base.css`로).
- `test_ui_copy.py`는 고치지 않는다. 새 문구(줄 제목, 빈 문구, 예시 질문, 파일 안내)가 해요체·마침표 규칙을 지키는지는 이 테스트가 본다.
- 나머지는 브라우저 확인(3번 묶음, `check-samples/polish-admin-layout.md`, 세 크기 1920×1080·1536×864·1280×800).

## Risks / Trade-offs

- [[오늘]을 열 때마다 요청 5~6개(승인 대기 2~3, 희망도서, 연체 또는 가져오기, 안내)] → 모두 작은 목록이고 관리자 한 명이 가끔 연다. 함께 보내 기다림을 줄인다.
- [연체 수는 양식이 있어야 보인다] → 양식이 없으면 경고 띠와 [AI 도우미]로 양식을 만들게 한다(4절 흐름). 다른 안 `GET /loans?status=overdue&limit=1`은 화면 경로가 하나 늘고, 탭에서는 어차피 양식이 필요해 뺐다.
- [희망도서·연체 응답에 회원 값이 들어온다] → 읽는 필드를 소스 검사로 고정한다. 화면에 넣지 않고 콘솔에 쓰지 않는다.
- [예시 질문이 LLM을 부르고, 초안 질문은 승인 대기 초안을 만든다] → 초안은 승인 전에는 아무것도 바꾸지 않는다(승인 흐름). 확인할 때 부르는 횟수(8회)와 기관을 미리 승인받는다. 확인용 DB에 생긴 초안은 반려해 둔다.
- [브라우저 날짜로 "N일 전"을 센다] → 기관 시간대와 하루 어긋날 수 있다. 대략의 경과를 보이는 값이라 받아들인다.
- [숨긴 파일 입력칸] → `visually-hidden`이라 초점·화면 읽기가 남는다. 브라우저 확인에서 Tab으로 고르는지 본다.
- [공통 CSS로 옮긴 부품이 이용자 화면을 바꿀 수 있음] → 규칙을 그대로 옮기고, B의 확인 스크린샷 몇 장(빈 대화·오류 띠)과 다시 비교한다.

## Migration Plan

- 정적 파일만 바뀐다. 서버를 다시 켜면 반영되고 되돌리기는 커밋 되돌리기다.
- 관리자 PC 브라우저는 새로 고침(캐시가 남으면 Ctrl+F5).

## 미룬 일

- 화면 안 확인창, 줄 끝 "…" 메뉴(위험 행동 모으기), 파일 끌어다 놓기
- 탭 묶기(A3), 양식 제목의 `{이름}` 자리표시 다듬기(A4)
- 예시 질문을 관리자가 정하기, 관리자 무입력 자동 로그아웃
- [AI 도우미] 입력칸 고정(대화 줄만 스크롤)
- [오늘]의 연체 수를 양식 없이도 보이기(`GET /loans?status=overdue`)
- 3번 묶음 확인에서 나온 일(고치지 않음)
  - [AI 도우미] 입력칸 안내 "예: 이번 달 대출이 많은 분야 알려줘"는 예전 문구라 해요체가 아니고 외부 대출 기관에도 대출 질문이 보인다
  - [오늘]의 한 줄 실패 띠에 어느 줄인지가 없다("잠시 뒤 다시 해 주세요."만)
  - 지난 가져오기의 적용함 배지(`--ok-bg`)가 같은 초록 계열 카드 바탕(`--accent-soft`) 위라 대비가 약하다
  - 예시 질문 "이번 달 대출이 많았던 분야"는 달 초에 빈 답이 나온다("지난달"로 바꿀지)
  - 운영 에이전트 답 품질(확인용 DB): 어린이 도서가 있는데 큐레이션 초안을 만들지 못함, 햇살 "1년 동안 안 빌린 책" 0권, 답 말투가 "~입니다"와 "~해요"로 섞임. 운영 에이전트 프롬프트·tool 다듬기 때 본다

## 확인 결과(2026-12-04)

- 테스트: `uv run pytest` 2357 통과·7 건너뜀, `ruff check`·`ruff format --check` 통과, `openspec validate --strict` 통과. `tests/platform/test_ui_copy.py`는 사용자 허락으로 탭 이름 목록에 "오늘" 한 줄만 더했다(다른 검사는 그대로).
- 헤드리스(확인용 DB `chaekbang_check`, `check-samples/polish-admin-layout.md` C1~C14, 스크린샷 `check-samples/polish-admin-layout/after/`)
  - 세 크기(1920×1080, 1536×864, 1280×800) × 두 계정의 모든 탭과 상태 장면 61장, 가로 넘침 없음
  - [오늘]: 햇살은 승인할 초안 줄만 채운 버튼, 양식이 없는 연체는 경고 띠 + [AI 도우미]. 푸른숲은 마지막 가져오기 "28일 전", 수가 모두 0이라 채운 버튼 없음. 운영 시간·날 띠·휴관일은 안내 응답을 브라우저 안에서 바꿔 확인. 한 줄 실패는 그 줄만 오류 띠
  - 다시 읽음(3.2): 희망도서 [처리 완료] 뒤 [오늘]로 돌아오면 1 → 0 (확인용 DB에 쓰기 1회)
  - [AI 도우미] 빈 화면과 예시 질문: 운영 방식별로 다른 4개, 누르면 빈 화면이 사라지고 점 세 개
  - 줄 행동·대출 중 배지·[처리 완료] 자리·상태 배지·뼈대 줄·오류 띠가 설계대로
  - 파일 고르기: 고르기 전 [올리기] 꺼짐, 고른 뒤 켜짐, Tab 초점이 숨긴 입력칸으로 감
  - 숨긴 탭 주소(푸른숲 `#collection`)는 [오늘]
- 예시 질문(3.3, LLM 8회, 사용자 승인): 8개 모두 요청 한 번, 못 하는 분석 표시·오류 없음, 표는 답 아래에 그려짐. 초안 질문 4개는 초안을 만들지 않아 [초안 보기]는 보지 못했다(사용자 결정: 화면만 확인하고 마무리). 새 승인 대기 초안이 없어 반려한 것도 없다.
- 이용자 화면은 다시 찍지 않았다. 공통 CSS로 옮긴 `.alert`·`.dots`는 같은 값이고 이용자 화면 소스 검사는 통과했다.
