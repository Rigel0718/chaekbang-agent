# Design

## Context

- 운영 방식은 `libraries.loan_mode`(검사 제약 `ck_libraries_loan_mode`, 값 `external`·`internal`, `app/library/models/library.py`의 `LoanMode`) 하나에서 시작해 여러 곳으로 퍼져 있다.
  - 서버: 대출·반납 409(`services/loans.py`의 `_library_for_circulation`), 연체 안내 409(`services/overdue_notices.py`), 안내의 `loan_mode`·`due_is_estimate`(`services/guide.py`), 검색 결과의 `status_synced_at`(`recommendation/search.py`가 사본의 `last_synced_at` 최솟값을 모음 → `cards.py`·`tools.py`·담은 책), 구매 후보의 `imported_status` 인기(`services/purchase_candidates.py`), 상태별 사본의 `last_synced_at`(`services/analytics.py`·`analytics_tools.py`의 "기준" 설명 줄).
  - 에이전트: `build_librarian_profiles`·`build_admin_profiles`가 `dict[LoanMode, Profile]`을 만들고, `app/main.py`가 `app.state.*_profiles`에 두며, 라우터가 `PreparedTurn.loan_mode`로 고른다. 두 프롬프트는 `BASE_PROMPT + LOAN_NOTES[mode] + 기능 문구`다. 운영 에이전트는 외부 대출이면 대출 tool 둘과 연체 목록 tool을 뺀다.
  - 화면: 이용자 `librarian/main.js`가 안내의 `loan_mode`로 [대출·반납]·시작 화면 셋째 카드·외부 대출 안내 줄을 정하고, `due_is_estimate`로 "예상" 문구를 붙인다. 관리자 `admin/main.js`가 `GET /library`로 한 번 읽어 `ui.mode()`로 `today.js`·`members.js`·`collection.js`·`chat.js`에 넘긴다.
  - 평가: 운영 에이전트 평가에 외부 대출 평가 기관 둘(분석·큐레이션)과 시나리오 5개, AI 사서 평가에 시나리오 1개(`loan-external`)와 운영 방식 바꾸기(`setup_loan_mode`), 대화 추천 평가가 실험 기관의 운영 방식으로 프로필을 고른다.
- `holdings.last_synced_at`을 쓰는 곳은 파일 등록(적용 시각 기록) 하나이고, 읽는 곳은 위 표시들뿐이다.
- 대출 행 없이 상태만 `on_loan`인 사본이 두 종류 있다: 예전 외부 대출 기관이 파일로 받은 사본(앞 change부터 새로 생기지 않음), 실험 장서(`app/seed/experiment.py`, 자체 대출 기관, 실험용 상태).
- 진행 중인 change의 delta도 평가 추적 검사(`tests/evals/test_librarian_eval.py`의 `_spec_scenarios`)가 읽는다. 지금은 `## REMOVED Requirements`를 모르고 본 스펙의 시나리오를 그대로 기대한다.
- OpenSpec은 MODIFIED 요구사항에서 시나리오를 뺄 수 없다. 그래서 시나리오가 빠지는 요구사항은 지우고 새 이름으로 더했다(스펙 delta). 그 요구사항을 추적하는 테스트 docstring과 평가 시나리오 추적은 새 이름으로 고친다.

## Goals / Non-Goals

**Goals:**
- 운영 방식 값과 갈래가 코드·화면·평가·문서 어디에도 남지 않는다. 모든 기관이 지금의 자체 대출 기관과 같게 동작한다
- LLM이 받는 프롬프트 글은 지금 자체 대출 프로필과 같다(프로필 버전 그대로, 평가를 다시 돌리지 않아도 됨)
- 마이그레이션 하나로 끝나고 개발 DB는 사용자가 정할 때 올린다

**Non-Goals:**
- 기존 대출 프로그램을 쓰던 기관의 대출 기록·대출 중 상태 옮기기(파일·API 모두)
- 기관 유형(`type`), 파일 등록 이름(`holding_imports`, 사본 출처 `imported`) 정리
- 프롬프트 다듬기, 평가 세트 늘리기, 화면 배치 바꾸기(빠지는 것만 뺀다)

## Decisions

### D1. 마이그레이션 하나: 값 정리 → 칸 지우기
- 순서: (1) 예전 외부 대출 기관(`libraries.loan_mode = 'external'`)의 `on_loan` 사본 중 반납 안 된 대출 행(`loans.returned_on IS NULL`)이 없는 것을 `available`로 바꾸고 `updated_at`을 지금으로 (2) `ck_libraries_loan_mode` 제약과 `libraries.loan_mode` 칸 지우기 (3) `holdings.last_synced_at` 칸 지우기.
- (1)을 예전 외부 대출 기관으로 좁히는 까닭: 실험 장서(자체 대출)의 대출 행 없는 `on_loan` 사본은 추천 실험의 상태 표본이라 바꾸면 평가 결과가 달라진다. 칸이 아직 있을 때 걸러야 하므로 (1)이 먼저다.
- 되돌리기(downgrade): `loan_mode`를 `NOT NULL DEFAULT 'internal'`과 제약으로 다시 만들고 `last_synced_at`을 빈 값으로 다시 만든다. 바꾼 사본 상태와 기관별 방식은 되돌리지 않는다(되돌린 기관은 모두 `internal`).
- 대안: 칸을 남기고 코드만 안 읽기. 남은 칸이 새 코드에서 다시 갈래를 만들 수 있고 `create_library`·시드·테스트 도우미가 값을 계속 넣어야 해서 지운다. `last_synced_at`도 읽는 곳이 없어 같은 까닭으로 지운다.

### D2. 프로필은 하나, 프롬프트 글은 그대로
- `build_librarian_profiles` → `build_librarian_profile`, `build_admin_profiles` → `build_admin_profile`이 `Profile` 하나를 돌려준다. `app.state.librarian_profile`·`admin_profile`에 두고 라우터는 그대로 쓴다. `PreparedTurn.loan_mode`, `open_session`의 운영 방식 읽기, 답 사건의 `loan_mode`를 지운다.
- 프롬프트는 `BASE_PROMPT + LOAN_NOTE + 기능 문구`이고 `LOAN_NOTE`는 지금 `LOAN_NOTES[INTERNAL]` 글을 한 글자도 바꾸지 않고 옮긴다. 구현 첫 단계에서 지금 자체 대출 프로필의 시스템 프롬프트(기능 끼움)를 파일로 떠 두고, 바꾼 뒤 같은지 한 번 비교한다(테스트로 남기지 않음).
- 그래서 프로필 버전은 AI 사서 v9, 운영 에이전트 v7 그대로다. tool 목록도 지금 자체 대출 프로필과 같고, `analytics_tools`의 `loans` 매개변수를 지운다.
- 대안: 버전을 올리고 평가를 다시 돌리기. LLM이 받는 글·tool이 같으니 필요 없다. 사용자가 원하면 승인 뒤 운영 에이전트 평가 한 번(32개)을 돌린다.

### D3. 응답에서 빠지는 값
- `LibraryRead`·`LibraryUpdate`의 `loan_mode`. `PatchModel`은 모르는 키를 무시하므로 옛 화면이나 스크립트가 `loan_mode`를 보내도 200이다(스펙 시나리오).
- `GuideRead`의 `loan_mode`·`due_is_estimate`, `GuideRules.loan_mode`, 안내 tool 결과의 `due_is_estimate`.
- 검색 후보·카드·찾기·비슷한 책·담은 책의 `status_synced_at`, `HoldingRead`·상태별 사본 줄의 `last_synced_at`. `search.py`의 갱신 시각 모음(`synced_missing`·`min(last_synced_at)`)과 `_loan_mode`를 지운다.
- 구매 후보: `PopularBasis`는 `LOAN_COUNT` 하나만 남기고 `ImportedPopular` 줄 모양과 `synced_at`을 지운다. 인기 줄의 `loans`·결과의 `period`는 늘 값이 있다(타입에서 `None`을 뺀다). `basis` 칸은 남긴다(tool 결과에서 근거를 밝히는 값).

### D4. 서버의 409 갈래와 문구
- `services/loans.py`의 `_library_for_circulation`은 운영 방식 검사 없이 기관만 읽는다(반납 예정일 계산에 기관이 필요). `DESK_ONLY` 문구를 지운다.
- `services/overdue_notices.py`의 외부 대출 검사·`EXTERNAL_LOANS` 문구를 지운다. 기관 범위 검사는 그대로다.
- `ConflictError` 자체와 다른 409(겹친 등록번호 등)는 그대로다.

### D5. 운영자 스크립트와 시드
- `create_library.py`는 `--loan-mode`를 받지 않는다(argparse 모르는 옵션 오류). `create_library` service에서 매개변수를 지운다.
- 시드: `SeedLibrary.loan_mode`를 지우고, `seed_loans`는 기관마다(대출이 하나도 없는 기관만) 반납 5·대출 중 5·연체 3을 만든다. 도서관 안내 시드는 지금처럼 햇살만이다(빈 안내 기관 확인용). 실험 장서 시드는 운영 방식 인자만 지운다.

### D6. 화면은 갈래를 지우기만 한다
- 이용자: `index.html`에서 [대출·반납]·"빌리기·반납" 카드의 `hidden`을 지우고 "희망도서 신청" 시작 카드와 외부 대출 안내 줄을 지운다. `main.js`의 운영 방식 판단·`setStartCard`·"예상" 문구, `actions.js`의 `setLoanAvailable`, `card.js`·`basket.js`의 `formatSynced`와 기준 시각 줄을 지운다. 관련 CSS도 지운다.
- 관리자: `main.js`는 `GET /library`를 부르지 않고 `libraryMode`·`overdueEnabled`·`ui.mode`를 지운다. `index.html`의 탭·연체 양식 칸 `hidden`을 지운다. `today.js`는 셋째 줄이 늘 연체이고 `importsRow`와 가져오기 문구를 지운다. `members.js`는 대출 열·연체 순을 늘 둔다. `collection.js`는 [반납]을 늘 둔다. `chat.js`의 예시 질문은 지금 `internal` 벌 하나다.
- `api.library()`는 [도서관 안내]의 대출 기간이 쓰므로 남긴다.
- 문구 검사(`tests/platform/test_ui_copy.py`)의 `today.js` 예외(앞 change에서 둠)를 지운다.

### D7. 평가와 추적 검사
- 운영 에이전트: 시나리오 `external-loans`·`curation-external`·`curation-children-external`·`overdue-notice-external`·`purchase-external`, 평가 기관의 외부 대출 기관 둘(`external_id`·`curation_external_id`), `Scenario.loan_mode`를 지운다. 실행기는 `curation` 값으로만 기관을 고른다. 남은 시나리오(32개)의 추적은 새 요구사항 이름으로 고친다.
- AI 사서: `loan-external`, `Scenario.loan_mode`, `setup_loan_mode`, `SampleCatalog.loan_mode`를 지우고 `loan-how`·`loan-member-number`의 추적을 "대출 요청에 [대출·반납]을 안내함"으로 고친다. 대화 추천 평가의 `ExperimentCatalog.loan_mode`도 지운다.
- 추적 검사: `_spec_scenarios`가 진행 중 change delta의 `## REMOVED Requirements` 아래 요구사항 이름을 모아 같은 capability의 본 스펙 시나리오를 기대에서 뺀다. 그래야 archive 전에도 지운 평가 시나리오 때문에 검사가 실패하지 않는다. 이 동작을 확인하는 작은 테스트를 하나 더한다(tmp 경로의 REMOVED delta).
- 지난 실행 결과(`evals/*/data/runs/`)는 저장소 밖 자료라 그대로 둔다.

### D8. 테스트 정리
- `tests/conftest.py`의 B 기관(외부 대출)은 운영 방식 없이 그대로 두 번째 기관이다(기관 분리 테스트용). `tests/helpers.py`의 `add_library` 기본값에서 `loan_mode`를 지운다.
- 외부 대출 갈래만 보는 테스트는 지우고, 두 방식을 비교하던 테스트는 하나로 합친다. 스펙 시나리오가 새로 생긴 곳(예전 외부 대출 기관의 대출·반납, `PATCH /library`의 `loan_mode` 무시, 안내 응답 키, 프로필 하나, 외부 대출 문장 없음, 마이그레이션 값 정리)은 테스트를 더한다.
- 마이그레이션 값 정리는 테스트 DB에서 마이그레이션 함수의 SQL을 바로 돌려 확인한다: 예전 외부 대출 기관의 대출 행 없는 `on_loan` 사본은 `available`, 대출 행 있는 사본과 자체 대출 기관의 사본은 그대로.

### D9. 문서의 새 원칙 5 (초안, 사용자 확인)
- CLAUDE.md 원칙 5: "**대출은 이 시스템에서 한다.** 모든 기관이 이용자 화면에서 빌리고 반납한다(화면의 [대출·반납]이 REST로 처리하고 AI 사서에는 쓰기 tool이 없다). 도서는 한 권씩 또는 엑셀·CSV 파일로 등록하고, 담당자가 같은 정보를 두 번 입력하게 만들지 않는다."
- 포지션 문단: "기존 대출 프로그램의 내보내기를 가져오는 것이 기본"을 "도서는 한 권 또는 엑셀·CSV 목록으로 등록하고 대출·반납은 이 시스템에서 한다"로. 용어의 "운영 방식"을 지운다. 하지 말 것의 "파일 가져오기까지만"은 "파일 등록까지만"으로.
- glossary·design·ui-ux·demo·README도 같은 틀로 고친다. 사용자가 원칙 5 글을 바꾸라고 하면 그 글로 맞춘다.

## Risks / Trade-offs

- [예전 외부 대출 기관에서 기존 프로그램과 이 시스템을 같이 쓰면 대출 상태가 두 곳에 갈림] → MVP 대상은 이 시스템만 쓰는 작은도서관이다. 대출 기록 옮기기는 '미룰 일'에 적는다.
- [마이그레이션이 대출 중 사본을 대출 가능으로 바꿔 실제로 빠진 책이 대출 가능으로 보임] → 대상은 대출 행이 없어 이 시스템으로는 반납할 수 없던 사본뿐이다. 개발 DB의 푸른숲만 해당하고 실제 운영 기관은 아직 없다.
- [downgrade가 사본 상태를 되돌리지 못함] → 되돌릴 때 바뀐 사본은 대출 가능으로 남는다고 마이그레이션 설명에 적는다.
- [요구사항 이름이 바뀌어 테스트 docstring 추적이 옛 이름에 남음] → 이름 바뀐 요구사항 목록(스펙 delta의 REMOVED)으로 `tests/`를 찾아 고치는 작업을 tasks에 둔다.
- [테스트 약 55개 파일을 고쳐 리뷰가 큼] → 묶음(서버·에이전트·화면·평가·문서)마다 멈추고 알린다.

## Migration Plan

1. 테스트 DB에만 `alembic upgrade head`를 적용해 테스트를 돌린다.
2. 개발 DB(`chaekbang`)는 건드리지 않는다. 사용자가 확인한 뒤 직접 올린다: 백업 → `uv run alembic upgrade head` → 필요하면 `uv run python scripts/seed.py`(푸른숲 대출 시드는 대출이 없을 때만 생김).
3. 되돌리기: `uv run alembic downgrade -1`. 모든 기관이 `internal`로 돌아오고 바꾼 사본 상태는 그대로다.

## 미룰 일

- 기존 대출 프로그램을 쓰던 기관의 대출 중 상태·대출 기록 옮기기
- 시작 화면에 "희망도서 신청" 카드를 넷째로 다시 두기(지금은 셋째가 늘 빌리기·반납)
- roadmap의 '미룰 일' 중 외부 대출 기관 전제 항목(연체 목록 파일, 대출 기록 파일, 회원 명부 파일) 다시 보기 — archive 때 정리
