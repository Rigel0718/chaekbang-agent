# Tasks

테스트를 먼저 고치고 코드를 고친다. DB 마이그레이션 없음. LLM·외부 API 호출 없음. 개발 DB(`chaekbang`)는 건드리지 않는다. 묶음마다 끝에서 멈추고 알린다.

## 1. 서버: 파일 등록 규칙

- [x] 1.1 `tests/catalog/test_holding_imports_api.py`·`test_holding_imports_apply.py`·`import_helpers.py`를 먼저 고친다(`catalog/holdings-import` delta의 시나리오마다 하나 이상, docstring `[holdings-import] 요구사항 / 시나리오`): 자체 대출 기관의 가져오기(201, 적용 성공)·외부 대출 기관의 파일 등록, 행 분류(이미 등록된 등록번호는 `existing`·표기 없음·값 그대로, 제적 사본의 등록번호, 다른 기관의 같은 등록번호는 `create`), 미리 보기(요약에 `existing`, `missing_count` 없음), 미리 보기 뒤에 먼저 등록된 등록번호, 파일에 없는 사본은 그대로, `confirm_withdraw`를 붙여도 같음, 사본 값(대출 상태 반영 → `available`·열 매핑에 없음, 없는 열의 기존 값 유지 → `existing`, 알 수 없는 상태 표기 없음, 파일 값 반영), 미리 보기 삭제(키오스크 403, 다른 기관 404, 자체 대출 기관 204). 제적·대량 제적·`unknown_status`·다시 가져오기 변경 수 테스트(`test_reimport_counts_only_changes`, `test_absent_acquisition_keeps_existing`, `test_withdrawn_restored*`, `test_mass_withdraw_*`, `test_small_withdraw_no_confirm`, `test_missing_row_withdrawn`, `test_manual_holding_kept`, `test_other_library_not_withdrawn`, `test_unknown_status_keeps_state`)는 새 시나리오로 바꾸거나 지운다. `test_mass_withdraw_message_has_screen_mark`는 지우고 2.1의 화면 검사로 바꾼다. 확인: 새 검사가 실패 상태로 모인다
- [x] 1.2 `tests/catalog/test_holdings_api.py`에 "파일 등록은 대출 중을 만들지 않음"(`catalog/holdings` delta)을 더한다. `tests/importing/`에서 상태 열·`parse_status` 검사를 지운다
- [x] 1.3 `app/library/importing/`: `columns.py`의 `status` 열 정의·머리글 표기, `rows.py`의 `FLAG_UNKNOWN_STATUS`·상태 읽기, `normalize.py`의 `parse_status`(쓰는 곳이 없으면)를 지운다(design D3)
- [x] 1.4 `app/library/services/holding_imports.py`: `Outcome` 셋(D1), `_plan_row`·`_holding_values`·`_find_book`(D2), `_missing`·대량 제적·`_require_external_library` 지우고 `_lock_library`(D4), `_summarize`, 겹침 409 문구 "다시 등록해 주세요."(D5), 모듈 설명을 고친다. `app/library/api/holding_imports.py`에서 `confirm_withdraw`를 지운다. 확인: 1.1·1.2 통과
- [x] 1.5 `uv run pytest tests/catalog tests/importing tests/features`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다(어린이 분류 훅 `row_applied` 테스트가 그대로 통과하는지 함께 본다)

## 2. 관리자 화면: [도서 등록] 창 하나

- [x] 2.1 `tests/platform/test_web_ui.py`·`test_ui_copy.py`를 먼저 고친다(`platform/web-ui` delta): 탭과 운영 방식(창은 방식을 보지 않음), 장서 화면의 책 등록(운영 방식에 따른 창 → 같은 창 하나·"한 권"·"파일" 고르기·열 때 "한 권", `import-dialog` 없음), 파일로 도서 등록 화면(화면이 읽는 값, 열과 표기의 이름 — `status` 열 없음·표기 셋, 창의 자리, 요약 문구 — `create`·`existing`·`skipped`·없는 값 0·"제적"·"빠진"·`missing_count` 없음), 등록 버튼(대량 제적 응답의 구분 → 확인창 하나 "까요?"·`confirm_withdraw` 없음), 파일 선택과 기록 정리(삭제 버튼의 자리), 파일 고르기 모양, 관리자 표의 줄 행동, 기다림 표시(등록할 도서 뼈대). 화면 문구 검사에 "적용"·"가져오기"가 관리자 파일 칸에 없는지 더한다. 확인: 새 검사가 실패 상태로 모인다
- [x] 2.2 `app/web/public/admin/index.html`: `import-dialog`를 지우고 `register-dialog` 안에 "한 권"·"파일" 고르기와 두 칸을 둔다(design D7). 필요하면 `admin/admin.css`에 고르기 모양(공통 토큰만)을 더한다
- [x] 2.3 `app/web/public/admin/collection.js`: 운영 방식 갈래와 `importer` 창을 지우고 고르기·넓은 창·닫을 때 두 칸 지우기를 만든다(design D7). `admin/main.js`의 `createImports` ui 요소 id를 맞춘다
- [x] 2.4 `app/web/public/admin/imports.js`: 요약 한 줄, "등록할 도서"/"등록한 도서" 목록, [등록]·"등록함"·"지난 파일 등록", 확인창 하나, 대량 제적·`status`·`unknown_status` 지우기(design D8). 확인: 2.1 통과
- [x] 2.5 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 3. 문서

- [x] 3.1 `docs/design.md`(장서 입력 표의 "가져오기 (기본)" 줄: 다시 가져오기·제적·대출 상태 → 파일로 여러 권 등록, 가져오기 문단, tool 표의 `import_holdings`·`register_books` 설명, 테이블 표의 `holdings` 출처·`holding_imports` 설명), `docs/glossary.md`(등록번호 설명, 화면 용어의 [책 가져오기])를 파일 등록이 도서 등록의 한 방법이라는 틀로 고친다. 원칙 5와 운영 방식 설명은 건드리지 않는다(change 2)
- [x] 3.2 `app/library/README.md`(하는 일 목록의 "엑셀·CSV 장서 가져오기", 훅 표의 `row_applied` 설명), `app/web/README.md`(관리자 화면 파일 표의 `imports.js`·`collection.js`, [도서 등록] 창 설명)를 고친다
- [x] 3.3 `openspec validate register-books-from-file --strict`와 `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 바뀐 것을 요약하고 멈춘다. 브라우저 확인 시나리오(두 운영 방식, 테스트 DB나 사용자 확인)는 목록으로 알린다
- [x] 3.4 (archive 때) `catalog/holdings-import` 본 스펙의 Purpose를 "엑셀·CSV 목록으로 도서 여러 권을 한 번에 등록한다"로 고치고, `docs/roadmap.md`의 change 표·확정된 기본값("장서 가져오기 화면" 줄)·미룰 일을 고친다
