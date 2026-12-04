# Proposal

## Why

도서관 안내(대표 연락처, 운영 시간, 이용 안내)를 고치는 일과 채움 뒤 어린이 도서 구분을 다시 맞추는 일은 지금 Swagger(`/docs`)에서 관리자 토큰을 넣어야만 된다. 데모 준비(`docs/demo.md` 5)와 운영 절차(`deploy/README.md` 6·7)가 이 경로를 쓰고, 다음 VM 배포에서는 바깥에 열린 서버의 `/docs`에 토큰을 붙여 넣게 된다. 서버 API는 이미 있으므로 관리자 화면만 채운다. Swagger 끄기를 미룬 이유도 이 두 기능이었다(`add-deploy` 미룬 일).

## What Changes

- **[휴관일] 탭을 [도서관 안내] 탭으로 넓힌다.** 위에 안내 고치기, 아래에 지금의 임시 휴관일을 둔다.
  - 기본 정보: 대표 연락처(기관 대표 번호만 넣으라는 안내), 빌릴 수 있는 권수, 공휴일 휴관, 반납일이 휴관일일 때(다음 개관일로 / 그대로)
  - 운영 시간: 요일마다 구간(하루 최대 4개). 구간이 없는 요일은 쉬는 날
  - 이용 안내 항목: 종류(시설·이용 규칙·알림), 제목, 내용(최대 50개)
  - [저장]은 지금 안내를 모두 읽어 채운 양식 전체를 `PUT /library/guide`로 보낸다. 서버는 보내지 않은 운영 시간과 항목을 지우므로 일부만 보내지 않는다.
- **[오늘]의 운영 칸에 [수정]** 버튼을 두어 [도서관 안내] 탭으로 넘어간다.
- **[도서 분류] 버튼을 새로 만든다.** [책 가져오기](외부 대출)와 [책 목록](자체 대출)에 둔다. 이름은 특정 분류에 묶지 않고, 지금 끼우는 분류는 어린이 도서 구분 하나(`POST /children/refresh`)다. 결과로 바뀐 권수를 보인다.
- 데모·운영 문서의 Swagger 절차(안내 고치기, 어린이 구분 갱신)를 화면 절차로 바꾼다.
- 서버 코드, API, DB, 스키마는 바꾸지 않는다.

뺀 것(design의 미룬 일과 `docs/roadmap.md`에 적는다): Swagger 끄기(VM 배포 change), 대출 기간(`PATCH /library`) 고치기, 책 하나의 어린이 구분 손으로 고치기, 분류 기능 여러 개를 한 버튼으로 부르는 구조, 직원 계정 화면.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `platform/web-ui`: 도서관 안내 고치기·저장과 [도서 분류] 요구사항을 더한다. "기존 API만 사용"(부르는 경로에 안내 바꾸기·`/children/refresh`), "관리자 화면의 탭과 운영 방식"과 "화면 용어"(탭 [휴관일] → [도서관 안내]), "휴관일 화면"(새 탭 아래 칸), "관리자 화면의 [오늘] 운영"([수정])을 고친다.

## Impact

- 화면: `app/web/public/admin/`(`index.html`, `admin.css`, `main.js`, `today.js`, `closures.js`, `imports.js`, `collection.js`, 새 `guide.js`·`classify.js`), `app/web/public/shared/api.js`(안내 바꾸기, 도서 분류)
- 테스트: `tests/platform/test_web_ui.py`(탭 이름·id, 부르는 경로·메서드, 보내는 값이 `GuideUpdate`에 있음, 전체 보내기, 도서 분류 결과), `tests/platform/test_ui_copy.py`(탭 이름, 버튼 이름)
- 문서: `app/web/README.md`, `docs/ui-ux.md`(탭 표), `docs/demo.md`, `deploy/README.md`, archive 때 `docs/roadmap.md`
- 확인 자료: `check-samples/add-admin-guide-ui.md`(git 제외). 헤드리스 확인은 확인용 DB에서 하고 LLM·외부 API 호출 없음
- 서버·DB·API·의존성: 바뀌지 않음
