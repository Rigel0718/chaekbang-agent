# Proposal

## Why

도서를 여러 권 들여왔을 때 그 목록을 엑셀·CSV로 받아 그대로 올려 등록하는 것은 자연스러운 등록 방법이다. 그런데 지금 파일 등록은 외부 대출 기관만 쓰는 "장서 가져오기"라서 자체 대출 기관은 쓸 수 없다. 게다가 파일을 기관 장서 전체로 보고 기존 장서와 맞추기, 파일에 없는 책 제적, 대량 제적 확인, 대출 상태 반영까지 해서 20권을 더하려고 올린 파일 하나로 나머지 장서가 제적될 수 있다. 운영 방식(외부/자체 대출)을 없애는 다음 change(`remove-loan-mode`)의 앞 단계로, 파일 등록을 한 권 등록과 같은 "도서 등록"의 한 방법으로 바꾼다.

## What Changes

- **파일 등록은 도서 등록이다**: 파일의 각 행을 사본 한 권으로 등록한다. 새 사본은 모두 대출 가능이다. 등록번호가 이미 그 기관에 있는 행(제적 사본 포함)은 사본도 기관 도서도 고치지 않고 건너뛰며, 그 수를 알려 준다. 같은 파일 안의 중복 등록번호와 필수 값이 빈 행은 지금처럼 건너뛴다
- **없앰** (**BREAKING**)
  - 기존 장서와 맞추기: 행 결과 `update`·`unchanged`가 없어지고 `existing`(이미 등록됨)이 생긴다. 결과는 `create`·`existing`·`skipped` 셋이다
  - 파일에 없는 사본 제적, 미리 보기의 빠진 사본 수(`missing_count`·`compared_count`), 대량 제적 확인(`confirm_withdraw` 매개변수)
  - 파일의 대출 상태 열 인식과 `unknown_status` 표기. 상태 열은 인식하지 않는 열이 되어 저장하지 않는다
- **두 운영 방식 모두**: 자체 대출 기관의 파일 등록 409를 없앤다. 미리 보기 삭제도 같다
- **그대로**: 파일 형식(xlsx·CSV, CP949), 머리글 인식, 열 직접 지정, ISBN 정규화, 입수 구분, 도서 찾기와 공식 서지 연결, 빈 필드 채우기(새로 등록하는 행만), 파일 근거 어린이 분류 훅(`row_applied`), 외부 API 호출 없음, 등록 기록(`holding_imports` 테이블, `/holding-imports` 경로, 목록·단건·행 목록·미리 보기 삭제). DB 마이그레이션은 없다. 지난 기록은 고치지 않는다
- **관리자 화면**
  - [도서 목록]의 [도서 등록] 창 위에 "한 권"·"파일" 고르기를 새로 만든다. 두 운영 방식 모두 같은 창이고, 처음엔 "한 권"이 열린다. "한 권"은 지금의 직접 등록 그대로다
  - "파일"은 올리기 → 요약 한 줄("20권을 등록해요. 이미 등록된 등록번호 2권과 읽지 못한 행 1행은 건너뛰어요.") → "등록할 도서" 목록(20줄씩 [더 보기])을 새로 만든다 → [등록](확인 한 번). 확인할 행(건너뛴 행, 표기 셋)과 열 고르기, 미리 보기 [삭제]는 그대로다
  - [적용] → [등록], "적용함" → "등록함", "지난 가져오기" → "지난 파일 등록". 대량 제적 두 번째 확인을 없앤다
- **문서**: `docs/design.md`의 장서 입력 표와 `docs/glossary.md`의 등록번호·화면 용어, `app/library/README.md`, `app/web/README.md`에서 파일 등록을 도서 등록의 한 방법으로 고친다

하지 않는 것: 운영 방식(`loan_mode`) 지우기와 외부 대출 갈래 정리(대출·반납 409, [오늘]의 "마지막 가져오기" 줄, 마지막 갱신 시각 표시, CLAUDE.md 원칙 5)는 다음 change `remove-loan-mode`. 이미 있는 사본 고치기, 파일로 제적, 회원 파일 등록, 경로·테이블 이름 바꾸기.

## Capabilities

### New Capabilities
없음.

### Modified Capabilities
- `catalog/holdings-import`: 권한(두 운영 방식), 행 분류(`create`·`existing`·`skipped`), 미리 보기와 등록, 사본 값(새 사본은 대출 가능, 상태 열 안 읽음), 미리 보기 삭제를 고치고, 파일에서 빠진 사본의 제적과 대량 제적 확인을 없앤다
- `catalog/holdings`: 사본 상태에서 `on_loan`이 파일로 바뀌는 길을 뺀다
- `platform/web-ui`: 탭과 운영 방식([도서 등록] 창이 두 방식 같음), 장서 화면의 책 등록("한 권"·"파일" 고르기), 파일 등록 화면·[등록]·파일 선택과 기록 정리·파일 고르기 모양을 고치고 이름을 "파일 등록"으로 바꾼다

## Impact

- 서버: `app/library/services/holding_imports.py`(운영 방식 검사 없앰, 행 결과 셋, 제적·대량 제적 없앰, 새 사본 대출 가능), `app/library/api/holding_imports.py`(`confirm_withdraw` 없앰), `app/library/importing/columns.py`·`rows.py`·`normalize.py`(상태 열·`unknown_status` 없앰)
- 화면: `app/web/public/admin/index.html`(두 창을 [도서 등록] 창 하나로), `collection.js`(고르기), `imports.js`(요약·등록할 도서·[등록])
- 테스트: `tests/catalog/test_holding_imports_api.py`, `test_holding_imports_apply.py`, `import_helpers.py`, `tests/importing/test_normalize.py`, `tests/platform/test_web_ui.py`, `test_ui_copy.py`, `tests/catalog/test_holdings_api.py`(필요하면)
- 문서: `docs/design.md`, `docs/glossary.md`, `app/library/README.md`, `app/web/README.md`. `docs/roadmap.md`와 `catalog/holdings-import`의 Purpose는 archive 때
- DB 스키마·마이그레이션 없음, LLM·외부 API 호출 없음, 개발 DB(`chaekbang`)는 건드리지 않는다
