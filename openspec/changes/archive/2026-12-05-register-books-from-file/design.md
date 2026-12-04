# Design

## Context

- 파일 등록 service는 `app/library/services/holding_imports.py`다. 지금은 `_require_external_library`가 자체 대출 기관을 409로 막고, `_plan_row`가 행을 기존 사본과 비교해 `create`·`update`·`unchanged`·`skipped`로 나누며, `_holding_values`가 파일의 상태 열과 기존 값을 섞어 사본 값을 만든다. `_missing`이 파일에 없는 출처 `imported` 사본을 찾아 적용 때 제적하고, 절반 이상이면 `confirm_withdraw` 없이 409다.
- 행 해석은 `app/library/importing/`(`columns.py`의 열 정의·머리글 표기, `rows.py`의 `parse_rows`와 표기, `normalize.py`의 `parse_status`)다. 상태 열은 `columns.py`의 `status` 키 하나에서 시작한다.
- 기록은 `holding_imports`(`rows`·`summary`가 JSONB)다. 응답 스키마 `HoldingImportRead.summary`는 `dict[str, Any]`, `HoldingImportRow.outcome`은 `str`이라 결과 값을 바꿔도 DB와 스키마는 그대로 둘 수 있다. 행 목록 API의 `outcome` 거르기만 `Outcome` StrEnum이다.
- 화면은 `admin/index.html`에 창 둘(`register-dialog` 한 권, `import-dialog` 파일, 넓은 창)이 있고, `collection.js`가 운영 방식(`ui.mode()`)으로 둘 중 하나를 연다. 파일 칸은 `imports.js`(`createImports`)다. 요약은 `summary.update`·`unchanged`·`missing_count`를 읽고, [적용] 뒤 대량 제적 409를 `confirm_withdraw` 낱말로 알아본다.
- 한 권 등록(`POST /library-books`, `POST /holdings`)은 운영 방식을 보지 않는다. 그래서 외부 대출 기관도 화면만 열면 한 권 등록을 쓸 수 있다.
- 정해진 것(2026-12-05 사용자): 파일 등록은 도서 등록의 한 방법이다(외부·새 책 강조 없음). 이미 등록된 등록번호는 건너뛰고 수만 보임, 상태 열 무시, `holding_imports`와 지난 기록 그대로, [도서 등록] 창에 "한 권"·"파일", change id `register-books-from-file`. 메모리 `remove-loan-mode-plan`.

## Goals / Non-Goals

**Goals:**
- 두 운영 방식 모두 [도서 등록] 창 하나에서 한 권 또는 파일로 도서를 등록한다
- 파일 등록은 새 사본만 더하고, 있는 사본·파일에 없는 사본은 건드리지 않는다
- 기존 기록(지난 가져오기)은 그대로 읽힌다. DB 마이그레이션 없음

**Non-Goals:**
- 운영 방식 지우기, 대출·반납 409 갈래, [오늘]의 "마지막 가져오기" 줄, 마지막 갱신 시각 표시, CLAUDE.md 원칙 5(다음 change `remove-loan-mode`)
- 파일로 있는 사본 고치기·제적, 등록할 책 0권일 때 [등록] 끄기, 파일 끌어다 놓기
- API 경로(`/holding-imports`)·테이블·사본 출처 값(`imported`) 이름 바꾸기

## Decisions

### D1. 행 결과는 `create`·`existing`·`skipped`
- `Outcome`을 `CREATE`·`EXISTING`·`SKIPPED`로 바꾼다. `UPDATE`·`UNCHANGED`를 지운다.
- `_plan_row`: 건너뛸 사유가 있으면 `SKIPPED`(지금처럼 파일 표기만), 등록번호가 기관 사본(`snap.holdings`, 상태·출처 무관)에 있으면 `EXISTING`(표기 없음, 값 없음), 아니면 `CREATE`(표기는 파일 표기 + 입수 구분 표기).
- `EXISTING` 행의 표기를 비우는 까닭: 등록하지 않는 행의 `invalid_isbn` 같은 표기는 확인할 일이 아니다. 요약의 표기 수도 등록할 행과 건너뛴 행만 센다.
- 대안: 이미 있는 행을 `skipped`로 두고 사유만 다르게. 요약에서 "이미 등록됨"과 "읽지 못함"을 따로 세야 해서 결과 값을 나눴다.

### D2. 새 사본 값은 파일 값만, 상태는 늘 `available`
- `_holding_values(row)`는 기존 사본을 받지 않는다. 상태 `available`, 출처 `imported`, 청구기호·자료실은 파일 값, 입수 구분은 `parse_rows`가 정한 값(없으면 `unknown`), 구입가·기증처는 입수 구분에 맞는 파일 값이다.
- `_apply_row`는 `CREATE` 행만 받는다. 기관 도서 찾기(`_find_book`: ISBN → ISBN 없는 서명·저자)와 빈 필드 채우기(`_fill_book`), 새 도서 만들기(`_new_book`), 공식 서지 연결, `last_synced_at` 기록은 지금 그대로다. `_find_book`의 "파일에 ISBN이 없으면 지금 사본의 도서를 유지" 갈래는 있는 사본이 없으므로 지운다.
- 훅 순서(새 도서의 `official_changed` → 행마다 `row_applied`)는 그대로다. `row_applied`는 등록한 행에만 부른다.

### D3. 상태 열은 인식하지 않는다
- `columns.py`의 `status` 열 정의와 머리글 표기(`대출상태`, `자료상태` …)를 지운다. 그러면 머리글 인식·열 직접 지정 모두 상태 열을 모르고(지정하면 지금처럼 모르는 열 422), `parse_rows`는 상태를 읽지 않는다. 인식하지 않는 열은 저장하지 않는다는 기존 규칙으로 값이 기록에 남지 않는다.
- `rows.py`의 `FLAG_UNKNOWN_STATUS`와 `ParsedRow.status`, `normalize.py`의 `parse_status`(다른 곳에서 안 쓰면)를 지운다.
- 행 응답 `HoldingImportRow.status`는 지난 기록 때문에 남긴다(새 행은 `None`). 스펙의 행 필드 목록도 그대로다.

### D4. 제적·대량 제적·운영 방식 검사를 지운다
- `_missing`, `confirm_withdraw` 매개변수(service·라우터), 대량 제적 문구를 지운다. FastAPI는 모르는 쿼리를 무시하므로 붙여 보내도 결과가 같다(스펙 시나리오).
- `_require_external_library`와 `INTERNAL_LIBRARY` 문구를 지우고, 기관 행 잠금만 남긴 `_lock_library(session, library_id)`로 바꾼다. 적용과 미리 보기 삭제가 겹치지 않게 하는 지금 잠금은 그대로다. 미리 보기 만들기는 잠그지 않는다(지금과 같음).
- 요약 `_summarize(rows)`는 `{total, create, existing, skipped, flags}`이고 `missing_count`·`compared_count`가 없다.

### D5. 적용 때 다시 비교
- 지금처럼 적용은 저장된 행으로 새 스냅숏을 만들어 `_plan_row`를 다시 돌린다. 그래서 미리 보기 뒤 한 권 등록으로 같은 등록번호가 생기면 그 행은 `EXISTING`이 되고 오류가 없다. 적용 뒤 기록의 `rows`·`summary`는 적용 때의 결과로 덮는다(지금과 같음).
- 같은 기관의 한 권 등록과 적용이 동시에 같은 등록번호를 넣으면 유일 제약 `IntegrityError` → 지금처럼 롤백하고 409 "다른 작업과 겹쳤어요. 다시 적용해 주세요."다. 화면 문구에 "적용"이 남는데, 서버 문구 하나라 "다시 등록해 주세요."로 고친다.

### D6. 지난 기록은 고치지 않는다
- 데이터 마이그레이션이 없다. 예전 기록의 행 결과 `update`·`unchanged`와 요약의 `update`·`unchanged`·`missing_count`는 그대로 남는다.
- 행 목록의 `outcome` 거르기는 새 `Outcome`만 받는다. 화면은 `skipped`와 표기로만 거르므로 예전 기록도 읽힌다. 예전 기록의 `unknown_status` 표기는 화면 표기 이름 표에 없으므로 확인할 행 단추가 생기지 않는다(표기 셋만 돈다).
- 예전 미리 보기(적용 전)를 적용하면 새 규칙으로 다시 비교하므로 안전하다.

### D7. [도서 등록] 창 하나에 "한 권"·"파일"
- `index.html`: `import-dialog`를 지우고 `register-dialog` 안 머리 아래에 고르기(`role="tablist"`의 버튼 둘 "한 권"·"파일", `aria-selected`)와 두 칸(`register-single`에 지금 `register-form`, `register-file`에 지금 파일 칸 내용)을 둔다. 창 제목은 "도서 등록" 하나다.
- "파일"을 고르면 창에 `dialog-wide` 클래스를 붙이고 `imports.show()`(지난 파일 등록 다시 읽기)를 부른다. "한 권"으로 돌아가면 클래스를 뗀다. 고르기는 입력을 지우지 않는다.
- `collection.js`: `internal` 갈래와 `importer` 창을 지우고, 열 때 `resetEntry()`·`imports.reset()`·"한 권" 고르기 → `registerDialog.open()`. 닫을 때(`onClose`) 두 칸을 다 지우고 표를 다시 읽는다. 줄의 [반납] 갈래(`internal`)는 그대로다.
- 대안: 창 둘을 그대로 두고 [도서 등록] 옆에 [파일로 등록] 버튼을 따로. 사용자 결정(창 하나에서 고르기)대로 하지 않는다.

### D8. 파일 칸의 요약과 "등록할 도서"
- 요약 한 줄: 미리 보기면 "{create}권을 등록해요.", 등록한 기록이면 "{create}권을 등록했어요." 뒤에 건너뛴 것이 있으면 " 이미 등록된 등록번호 {existing}권과 읽지 못한 행 {skipped}행은 건너뛰어요."(없는 쪽은 빼고, 등록한 기록은 "건너뛰었어요."). 없는 값은 0으로 본다.
- "등록할 도서"(등록한 기록은 "등록한 도서") 목록은 `GET /holding-imports/{id}/rows?outcome=create`를 20줄씩 [더 보기]로 읽고 등록번호·도서명·저자를 보인다. 확인할 행 목록과 같은 표 부품을 쓴다. 예전 기록도 `create` 행은 같은 값이라 그대로 보인다.
- 확인할 행: 건너뜀(`outcome=skipped`)과 표기 셋. `FLAG_LABELS`에서 `unknown_status`를, `FIELD_LABELS`에서 `status`를 지운다.
- 이름 바꾸기: [적용] → [등록], 상태 "적용함" → "등록함", 목록 제목 "지난 가져오기" → "지난 파일 등록", 빈 목록 "아직 가져온 파일이 없어요." → "아직 파일로 등록한 적이 없어요.", 지난 기록 줄 "새로 n · 바뀜 n · 건너뜀 n" → "등록 n · 이미 등록됨 n · 건너뜀 n".
- 확인창: [등록]은 "{create}권을 등록할까요?" 하나. `APPLY_CONFIRM`의 "이 파일대로 도서 목록을 바꿀까요?"와 `MASS_WITHDRAW_*`를 지운다. [삭제] 확인창은 그대로다.

## Risks / Trade-offs

- [외부 대출 기관이 파일로 대출 상태를 갱신하던 기능이 사라짐] → 다음 change `remove-loan-mode`에서 운영 방식을 없애고 모든 기관이 이 시스템에서 대출·반납한다. 그 사이(이 change ~ change 2) 외부 대출 기관의 기존 `on_loan` 사본은 대출 행 없이 대출 중으로 남고, 반납(409)도 상태 고르기(대출 중 줄은 고르기 없음)도 안 된다. change 2의 마이그레이션이 이 사본을 대출 가능으로 바꾼다(메모리 결정 대기 ②). 두 change를 이어서 배포하고, 그 사이에는 데모만 한다.
- [파일로 이미 있는 사본을 고칠 수 없음] → 한 권씩 [도서 목록]에서 상태를, 기관 도서 값은 기존 API로 고친다. 파일 고치기는 미룬다.
- [같은 파일을 두 번 올리면] → 두 번째는 모든 행이 "이미 등록됨"이라 아무것도 바뀌지 않는다. 지금의 제적 위험보다 안전하다.
- [지난 기록과 새 기록의 요약 모양이 다름] → 화면은 없는 값을 0으로 본다. 예전 기록의 "바뀜"·"빠진 책"은 보이지 않는다(이력으로는 남음).
- [외부 대출 기관의 [오늘] "마지막 가져오기" 줄이 남음] → 운영 방식을 없애는 change 2에서 줄째 정리한다.

## 미룰 일

- 등록할 책이 0권인 미리 보기의 [등록] 끄기, 미리 보기 요약에 "이미 등록됨" 목록 펼치기.
- API·테이블·코드 이름(`holding_imports`, `HoldingSource.IMPORTED`, `imports.js`)을 "파일 등록"으로 바꾸기.
- 파일로 기존 사본 값 고치기(청구기호 일괄 수정 등).
