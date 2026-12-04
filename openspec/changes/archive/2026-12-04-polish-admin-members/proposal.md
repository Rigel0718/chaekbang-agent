# Proposal

## Why

VM 배포를 GCP 문제로 미루면서, 데모 리허설과 `add-admin-guide-ui` 확인에서 남은 관리자 화면의 회원 일을 먼저 끝낸다. 지금은 회원번호를 사람이 매번 정해 넣어야 하고, 회원 한 명이 지금 무엇을 빌렸는지 보려면 [오늘의 연체]나 Swagger를 뒤져야 하며, 대출 기간은 Swagger(`PATCH /library`)로만 바꾸고, [오늘]의 연체 수는 연체 안내 양식이 없으면 보이지 않는다. 사서 없는 작은도서관의 담당자가 Swagger 없이 회원을 다루게 하는 것이 목표다.

## What Changes

- **회원번호 자동 매기기**: `POST /members`에서 회원번호를 빼거나 비우면 서버가 다음 번호를 매긴다. 그 기관 회원번호 끝의 숫자가 가장 큰 번호의 앞 글자와 자릿수를 따라 1을 더한다(`M0041` → `M0042`). 숫자로 끝나는 번호가 없으면 `M0001`이다. 동시에 자동으로 등록해도 번호가 겹치지 않게 서버가 막는다. 회원번호를 넣으면 지금처럼 그 값을 쓴다
- **회원 한 명의 지금 이용**: 새 경로 `GET /members/{id}/activity`(관리자만, 기관 범위)를 새로 만든다. 지금 대출 중인 책(도서명·등록번호·반납 예정일·연체 일수)과 처리 전 희망도서(도서명·저자·신청 시각)만 돌려준다. 반납한 기록과 닫힌 신청은 돌려주지 않는다
- **회원 목록의 대출 현황과 정렬**: `GET /members`의 줄마다 대출 중 권수와 연체 권수를 더하고, `sort`(회원번호 순 `number` / 최근 등록 순 `recent` / 연체 먼저 `overdue`)로 정렬한다. 기본은 지금과 같은 회원번호 순이다
- **관리자 [회원] 화면**: 회원번호 칸은 비워 둘 수 있고(안내 문구), 등록하면 최근 등록 순으로 다시 읽어 새 회원이 첫 줄에 보인다. 열에 등록일과(자체 대출 기관만) 대출 중 권수·연체 배지를 더하고, 정렬을 고른다. 줄을 누르면 그 아래에 회원 한 명의 지금 이용이 펼쳐진다
- **대출 기간 고치기**: [도서관 안내] 기본 정보에 "대출 기간(일)" 칸을 더한다. [저장] 하나가 안내(`PUT /library/guide`)를 먼저 보내고, 대출 기간이 바뀌었을 때만 `PATCH /library {default_loan_days}`를 보낸다. 한쪽만 저장되면 무엇이 저장됐는지 알린다
- **[오늘]의 연체 수**: 연체 줄의 수를 `GET /loans?status=overdue`의 `total`로 센다. 연체 안내 양식이 없어도 수가 보이고, 양식 없음 경고와 [AI 도우미]는 연체가 있을 때 그 아래 따로 보인다

하지 않는 것: 회원 파일(엑셀) 가져오기, 책 하나의 어린이 구분 손으로 고치기, 지난(반납한) 대출 기록 보기, DB 스키마 변경, LLM 호출.

## Capabilities

### New Capabilities
없음.

### Modified Capabilities
- `circulation/members`: 회원번호를 필수에서 선택으로 바꾸고(비우면 자동), 자동 매기기 규칙, 목록의 대출 현황·정렬, 회원 한 명의 지금 이용 요구사항을 더한다
- `platform/web-ui`: 관리자 화면이 부르는 경로(대출 목록의 연체 수, 기관 정보 바꾸기, 회원 이용), 관리자 화면의 회원 값, [회원] 화면, [오늘] 할 일을 고치고, [도서관 안내]의 대출 기간 요구사항을 더한다

## Impact

- 서버: `app/library/schemas/circulation.py`(`MemberCreate` 회원번호 선택, 새 `MemberListRead`·`MemberActivity`·`MemberSort`), `services/members.py`(번호 매기기와 기관 행 잠금, 목록 집계·정렬, 지금 이용), `api/members.py`(`sort`, `GET /members/{id}/activity`). `PATCH /library`, `GET /loans`는 그대로 쓴다
- 화면: `app/web/public/admin/members.js`, `today.js`, `guide.js`, `main.js`(운영 방식 넘기기), `index.html`, `admin.css`, `shared/api.js`(`memberActivity`, `updateLibrary`, `overdueLoanCount`)
- 테스트: `tests/circulation/test_members_api.py`(번호 매기기·동시 등록·목록·이용·기관 분리), `tests/platform/test_web_ui.py`(`ALLOWED_CALLS`, PATCH 목록, 회원·[오늘]·도서관 안내 검사), `tests/platform/test_ui_copy.py`(새 문구)
- 문서: `app/library/README.md`(회원 절), `app/web/README.md`(회원·[오늘]·도서관 안내), `docs/roadmap.md`(archive 때)
- DB 스키마·마이그레이션·LLM·외부 API 변경 없음. API는 더하기만 한다(`member_number` 선택, 목록 필드 추가, 새 경로 하나)
