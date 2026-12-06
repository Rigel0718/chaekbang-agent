# Tasks

테스트를 먼저 고치고 코드를 고친다. 마이그레이션은 테스트 DB에만 적용하고 개발 DB(`chaekbang`)는 건드리지 않는다. LLM·외부 API 호출 없음(평가 실행은 사용자 승인 뒤에만). 묶음마다 끝에서 멈추고 알린다. 테스트 docstring은 `[capability] 요구사항 / 시나리오`로 쓰고, 이름이 바뀐 요구사항(스펙 delta의 REMOVED)을 추적하던 docstring은 새 이름으로 고친다.

## 0. 준비

- [x] 0.1 지금 자체 대출 프로필의 시스템 프롬프트 둘(AI 사서·운영 에이전트, 기관 개별 기능 끼움)을 scratchpad 파일로 떠 둔다(design D2). 확인: 두 파일이 있고 비어 있지 않다

## 1. DB와 기관 정보

- [x] 1.1 테스트를 먼저 고친다: `tests/library/test_library_api.py`(기관 정보 — `loan_mode` 키 없음, `PATCH`의 `loan_mode` 무시 200, 옛 422 시나리오 지움), `tests/library/test_library_setup.py`·`scripts` 테스트(새 기관 만들기 — `--loan-mode` 없음·모르는 옵션 오류), `tests/platform/test_database_schema.py`(두 칸 없음), 마이그레이션 값 정리 테스트를 새로 만든다(design D8: 예전 외부 대출 기관의 대출 행 없는 `on_loan` → `available`, 대출 행 있는 사본·자체 대출 기관 사본은 그대로). `tests/conftest.py`·`tests/helpers.py`에서 `loan_mode`를 지운다. 확인: 새 검사가 실패 상태로 모인다
- [x] 1.2 마이그레이션을 새로 만든다(design D1: 값 정리 → 제약·`libraries.loan_mode` 지움 → `holdings.last_synced_at` 지움, downgrade는 `internal` 기본값). `LoanMode`, `Library.loan_mode`, `Holding.last_synced_at`, `LibraryRead`·`LibraryUpdate`의 `loan_mode`, `services/setup.py`·`scripts/create_library.py`의 운영 방식 인자, `holding_imports.py`의 `last_synced_at` 기록을 지운다. 확인: 테스트 DB에서 `alembic upgrade head`·`downgrade -1`·`upgrade head`가 통과하고 1.1 통과
- [x] 1.3 시드(design D5): `app/seed/library.py`의 `loan_mode`, `circulation.py`의 대출 시드를 기관마다로, `experiment.py`의 운영 방식 인자. `tests/platform/test_seed.py`·`test_experiment_collection.py`를 스펙(`platform/dev-seed-data`, `platform/experiment-collection`)에 맞춘다. 확인: 두 테스트 통과(테스트 DB)

## 2. 서버: 대출·연체·안내·검색·구매 후보·분석

- [x] 2.1 테스트를 먼저 고친다: `tests/circulation/test_loans_api.py`(회원 세션으로 대출하기, 예전 외부 대출 기관의 대출과 반납 — 409 테스트 지움), `tests/library/test_overdue_notices.py`(외부 대출 409 지움), `test_library_guide.py`(응답 키 `loan_mode`·`due_is_estimate` 없음), `test_collection_search.py`·`tests/catalog/`의 찾기·`test_related_books_api.py`·`tests/circulation/test_member_basket.py`(`status_synced_at` 없음, 대출 상태 시각 테스트 지움), `test_purchase_candidates.py`·`test_purchase_requests_api.py`(대출 수 인기 후보, 대출 없는 기관, 외부 대출 갈래 지움), `test_analytics.py`(상태별 사본에 `last_synced_at` 없음), `tests/catalog/test_holding_imports_*.py`(파일 등록 권한·등록 전 기록 삭제·사본 값), `tests/circulation/test_members_api.py`·`test_book_requests_api.py`(외부 대출 시나리오 지움). 확인: 새 검사가 실패 상태로 모인다
- [x] 2.2 `services/loans.py`의 409 갈래·`DESK_ONLY`, `services/overdue_notices.py`의 409 갈래·`EXTERNAL_LOANS`, `api/overdue_notices.py` 설명을 지운다(design D4). 확인: 대출·연체 테스트 통과
- [x] 2.3 (안내 부분은 1.2에서 앞당겨 끝냄: 모델 칸을 지우자 기관 만들기 테스트가 안내 코드에서 멈췄다) `services/guide.py`·`schemas/guide.py`의 `loan_mode`·`due_is_estimate`, `recommendation/search.py`·`cards.py`·`related.py`·`schemas/catalog.py`·담은 책 스키마의 `status_synced_at`·`last_synced_at`을 지운다(design D3). 확인: 안내·검색·담은 책 테스트 통과
- [x] 2.4 `services/purchase_candidates.py`·`schemas/purchase_candidates.py`(`ImportedPopular`·`IMPORTED_STATUS` 지움, `loans`·`period` 늘 값), `api/purchase_requests.py` 설명, `services/analytics.py`·`schemas/analytics.py`의 `last_synced_at`을 지운다. 확인: 구매 후보·분석 테스트 통과
- [x] 2.5 `uv run pytest tests/library tests/circulation tests/catalog tests/platform`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다
  - 2026-12-05 실행: 2번 묶음 대상 테스트와 ruff는 통과. 남은 실패 79건·수집 오류 1건은 뒤 묶음 몫이라 3·4·5를 끝낸 뒤 이 명령을 다시 돌려 체크한다: 에이전트(`services/chat.py`·`admin_chat.py`·프로필의 `loan_mode`, `test_purchase_tools.py`의 `ImportedPopular`) → 3, 카드 필드(`shared/card.js`의 `status_synced_at`) → 4, 임베딩 스크립트 테스트가 쓰는 `evals/librarian/catalog.py`의 `loan_mode` → 5
  - 2026-12-05 다시 실행: 5번 묶음 뒤 `uv run pytest` 전체 2468개 통과(7개는 임베딩 서버 없어 건너뜀), ruff 통과.

## 3. 에이전트: 프로필 하나

- [x] 3.1 테스트를 먼저 고친다: `tests/library/test_librarian.py`·`test_librarian_api.py`·`librarian_helpers.py`(AI 사서 프로필 하나, 대화로는 쓰지 않음, 화면 기능 안내, 카드와 답 사건), `test_admin_agent.py`·`test_admin_results_present.py`(운영 에이전트 tool, 예전 외부 대출 기관, 외부 대출 문장 없음, 상태별 사본·안 빌린 책 표의 설명 줄), `test_curation_tools.py`·`test_purchase_tools.py`·`test_overdue_tools.py`(구매 후보 조회 tool), `tests/features/children/`(운영 에이전트 프로필의 어린이 tool·문구), `tests/agent/test_runner.py`, `tests/platform/test_ui_copy.py`의 진행 문구 검사. 확인: 새 검사가 실패 상태로 모인다
- [x] 3.2 `librarian.py`·`admin_agent.py`를 프로필 하나로(design D2: `LOAN_NOTE`는 옛 자체 대출 글 그대로, 버전 그대로), `analytics_tools.py`의 `loans` 매개변수("기준" 설명 줄은 2.4에서 앞당겨 지움: 분석 스키마 칸을 지우자 같은 칸을 읽었다), `tools.py`의 `status_synced_at`·`due_is_estimate`, `purchase_tools.py`·`overdue_tools.py` 설명, `services/chat.py`·`admin_chat.py`의 `loan_mode`, `api/librarian.py`·`api/admin_agent.py`, `app/main.py`의 `app.state`를 고친다. 확인: 3.1 통과, 0.1의 두 프롬프트와 새 프롬프트가 글자까지 같다(한 번 비교, 테스트로 남기지 않음)
- [x] 3.3 `uv run pytest tests/library tests/features tests/agent tests/platform`과 ruff 통과 뒤 멈추고 알린다
  - 2026-12-05 비교: 0.1의 파일이 임시 폴더 정리로 사라져서 HEAD 코드로 옛 자체 대출 프로필을 다시 만들어 비교했다(크기 6845·10532바이트로 0.1과 같음). 두 시스템 프롬프트와 tool 이름·입력은 같고, 구매 후보 tool 설명 두 곳만 외부 대출 문장을 뺐다
  - 스펙 delta 고침: `agent/librarian`의 "프로필 하나"·"안내 문구" 판정을 "대출 데스크" 전체 금지에서 빌리기·반납을 데스크로 보내는 외부 대출 문장 금지로 좁혔다. 공통 프롬프트의 본인 대출 기록 안내("대출 데스크나 대표 연락처")는 원래 있던 글이라 프롬프트를 그대로 두기 위해서다
  - 2026-12-05 실행: 남은 실패는 화면 2건(4번 묶음)과 `evals`를 불러오는 수집 오류 2건(5번 묶음). 2.5와 함께 뒤에서 다시 돌려 체크한다
  - 2026-12-05 다시 실행: 5번 묶음 뒤 `uv run pytest` 전체 2468개 통과(7개는 임베딩 서버 없어 건너뜀), ruff 통과.

## 4. 화면

- [x] 4.1 테스트를 먼저 고친다: `tests/platform/test_web_ui.py`(대출·반납 버튼, 관리자 화면의 탭, 이용자 화면의 번호 로그인, 담은 책 칸의 기준 시각 없음, 도서 목록 찾기·상태 바꾸기와 반납·도서 등록 창, 시작 화면 카드 셋, [오늘]의 할 일 줄, 회원 화면, 운영 대화의 예시 질문 한 벌, 관리자 표의 줄 행동, 연체 안내 양식 칸 — 외부 대출 안내 검사 지움), `test_ui_copy.py`의 `today.js` 예외 지움. 확인: 새 검사가 실패 상태로 모인다
- [x] 4.2 이용자 화면(design D6): `librarian/index.html`·`main.js`·`actions.js`·`basket.js`·`librarian.css`, `shared/card.js`. 확인: 4.1의 이용자 화면 검사 통과
- [x] 4.3 관리자 화면(design D6): `admin/index.html`·`main.js`·`today.js`·`members.js`·`collection.js`·`chat.js`·`overdue-template.js`·`guide.js`·`imports.js` 주석, `shared/api.js` 주석. 확인: 4.1 통과
- [x] 4.4 `uv run pytest tests/platform`과 ruff 통과 뒤 멈추고, 브라우저 확인 목록(햇살·푸른숲 두 계정: 키오스크 [대출·반납]·시작 카드·대출과 반납, 관리자 여덟 탭·[오늘] 세 줄·[회원] 연체 순·[도서 목록] [반납]·연체 안내 양식 칸·예시 질문)을 알린다. 브라우저 확인은 테스트 DB 복사본이나 사용자 확인으로 하고 개발 DB는 쓰지 않는다
  - 메모: 화면 테스트와 ruff는 통과(332개). `tests/platform`의 `test_experiment_collection.py`·`test_embedding_scripts.py`는 평가 코드가 지운 `LoanMode`를 불러와 수집 오류라 5번 묶음 뒤 다시 돌려 체크한다.
  - 2026-12-05 다시 실행: 5번 묶음 뒤 `uv run pytest` 전체 2468개 통과(7개는 임베딩 서버 없어 건너뜀), ruff 통과.

## 5. 평가

- [x] 5.1 테스트를 먼저 고친다: `tests/evals/test_librarian_eval.py`의 추적 검사가 진행 중 change의 REMOVED 요구사항을 기대에서 빼게 하고 그 동작 테스트를 하나 더한다(design D7), `test_admin_agent_eval.py`(시나리오 라벨 — `external` 시나리오 없음·스펙 추적 새 이름, 평가 기관 — 큐레이션 평가 기관 하나), `test_conversation_eval.py`·`tests/samples/test_sample_catalog.py`. 확인: 새 검사가 실패 상태로 모인다
  - 2026-12-05: REMOVED 요구사항을 기대에서 빼는 검사와 그 동작 테스트 `test_removed_requirement_leaves_expectations`를 새로 만들었다. 평가 기관 필드 이름은 `analysis_id`·`curation_id`로 바꿨다.
- [x] 5.2 `evals/admin_agent/`(시나리오 5개·외부 대출 기관 둘·`loan_mode` 지움, 남은 추적 새 이름, `README.md`), `evals/librarian/`(`loan-external`·`setup_loan_mode`·`loan_mode` 지움, 추적 새 이름), `evals/conversation/`의 `loan_mode`를 지운다. 확인: `uv run pytest tests/evals` 통과, 운영 에이전트 시나리오가 32개
  - 2026-12-05: `uv run pytest tests/evals tests/samples` 233개 통과, 운영 에이전트 시나리오 32개·AI 사서 시나리오 37개. 추적 개수는 운영 에이전트 21 → 17(외부 대출 4개), 어린이 2 → 1.
- [x] 5.3 평가 실행은 하지 않고 사용자에게 묻는다(프롬프트 그대로라 기본은 안 돌림). 승인하면 `uv run python -m evals.admin_agent` 한 번(LLM 32회)과 결과 요약. 확인: 사용자 답을 tasks에 적는다
  - 2026-12-05 사용자 답: 평가는 돌리지 않는다(프롬프트가 옛 자체 대출 프로필과 같고 구매 후보 tool 설명 두 곳만 바뀜).

## 6. 문서

- [x] 6.1 CLAUDE.md 원칙 5·포지션 문단·용어·하지 말 것(design D9 초안), `docs/design.md`·`docs/glossary.md`·`docs/ui-ux.md`·`docs/demo.md`, `README.md`, `app/library/README.md`·`app/web/README.md`·`app/features/README.md`·`app/central/README.md`(운영 방식 말이 있는 곳만)를 고친다. 확인: `grep -rnE "loan_mode|운영 방식|외부 대출|자체 대출|due_is_estimate|status_synced_at" CLAUDE.md README.md docs/design.md docs/glossary.md docs/ui-ux.md docs/demo.md app evals scripts tests`에 남는 것이 마이그레이션·과거 기록 설명뿐이다
  - 2026-12-05: grep에 남는 것은 과거 기록·마이그레이션 설명, `app/web/README.md`의 "화면은 운영 방식을 읽지 않는다" 두 줄, 부정 확인 테스트, CLAUDE.md '현재 단계'(archive 때 고침)뿐이다. `app/central/README.md`에는 고칠 말이 없었다
- [x] 6.2 `openspec validate remove-loan-mode --strict`, `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 바뀐 것을 요약하고 멈춘다
  - 2026-12-05: validate valid, ruff 통과, pytest 2468 passed·7 skipped(임베딩 서버)

## Workflow follow-up

- 사용자 확인 뒤 archive. archive 때 `docs/roadmap.md`의 change 표·확정된 기본값(운영 방식이 든 줄들)·미룰 일(외부 대출 기관 전제 항목)을 고치고, CLAUDE.md "현재 단계"를 다음 change(VM 배포)로 고친다
- 개발 DB 올리기(백업 → `alembic upgrade head`)는 사용자가 정한다
