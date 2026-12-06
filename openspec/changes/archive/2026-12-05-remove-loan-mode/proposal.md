# Proposal

## Why

기관마다 운영 방식(`loan_mode`: 외부 대출/자체 대출)을 두고 화면·서버·에이전트·평가를 두 갈래로 나눠 왔다. 그런데 두 갈래의 화면 차이(탭·버튼·문구가 기관마다 다름)가 쓰는 사람에게 헷갈리고, 앞 change(`register-books-from-file`)로 파일 등록이 "도서 등록의 한 방법"이 되면서 외부 대출 갈래를 받치던 "파일로 대출 상태 맞추기"도 없어졌다. 2026-12-04 사용자 결정대로 운영 방식을 없애고 모든 기관을 지금의 자체 대출 기관처럼 동작하게 한다.

## What Changes

- **DB** (**BREAKING**): `libraries.loan_mode` 칸과 그 검사 제약을 지운다. 대출 상태 갱신 시각 칸 `holdings.last_synced_at`도 읽는 곳이 없어지므로 함께 지운다. 마이그레이션은 대출 중(`on_loan`)인데 반납 안 된 대출 행이 없는 사본(지금까지 외부 대출 기관이 파일로 받은 대출 중 사본)을 대출 가능(`available`)으로 바꾼다
- **서버 API** (**BREAKING**)
  - `GET /library`·`PATCH /library`에서 `loan_mode`를 없앤다(PATCH 본문의 `loan_mode`는 다른 모르는 키처럼 무시)
  - 대출·반납의 외부 대출 409 갈래, 연체 안내 양식·목록의 외부 대출 409 갈래를 없앤다. 모든 기관이 대출·반납·연체 안내를 쓴다
  - 도서관 안내(`GET /library/guide`)에서 `loan_mode`와 `due_is_estimate`를 없앤다
  - 검색·찾기·추천 카드·비슷한 책·담은 책의 `status_synced_at`, 사본 목록(`HoldingRead`)과 상태별 사본 목록의 `last_synced_at`을 없앤다
  - 구매 후보의 인기 근거 `imported_status`와 그 줄 모양을 없앤다. 인기는 늘 기간 대출 수(`loan_count`)이고 기간은 모든 기관에 쓴다
  - AI 사서 `answer` 사건의 `loan_mode`를 없앤다
- **에이전트**: AI 사서 프로필과 운영 에이전트 프로필을 운영 방식별 둘에서 하나씩으로 줄인다. 프롬프트는 지금 자체 대출 프로필의 글을 그대로 쓰므로 LLM이 받는 글은 바뀌지 않고, 프로필 버전도 그대로다(AI 사서 v9, 운영 에이전트 v7). 운영 에이전트는 모든 기관에서 대출 통계·안 빌린 책·연체 목록 tool을 가진다
- **운영자 스크립트·시드**: `create_library.py`의 `--loan-mode`를 없앤다. 시드의 푸른숲(forest)도 대출을 하는 기관이 되어 대출 시드가 두 기관에 생긴다. 도서관 안내 시드는 지금처럼 햇살만(푸른숲은 처음 쓰는 기관처럼 비워 둠)
- **이용자 화면**: 운영 방식 판단 한 곳을 없앤다. [대출·반납]은 늘 보이고, 시작 화면 셋째 카드는 늘 "빌리기·반납"이며, 외부 대출 안내 줄("대출·반납은 데스크에서 해 주세요.")과 반납 예정일 "예상" 문구, 카드·담은 책의 "대출 상태 … 기준" 시각을 없앤다
- **관리자 화면**: 기관 정보로 운영 방식을 읽는 곳(`ui.mode()`)과 숨김 갈래를 없앤다. [오늘의 연체] 탭, [도서관 안내]의 연체 안내 양식 칸, [도서 목록]의 [반납], [회원]의 대출 중 열·"연체 순"은 늘 보인다. [오늘]의 셋째 줄은 늘 오늘 연체이고 "마지막 가져오기" 줄과 `today.js` 문구를 없앤다. [AI 도우미] 예시 질문은 한 벌(지금의 자체 대출 벌)이다
- **평가**: 외부 대출 시나리오(운영 에이전트 5개, AI 사서 1개)와 외부 대출 평가 기관을 지운다. 프롬프트가 바뀌지 않으므로 평가는 다시 돌리지 않는 것이 기본이고, 돌린다면 사용자 승인 뒤 한 번이다
- **문서**: CLAUDE.md 원칙 5("기존 시스템 위에 얹는다"의 외부 대출 문장과 "대출 상태 마지막 갱신 시각" 표시)·포지션 문단·용어(운영 방식, 외부/자체 대출 기관), `docs/design.md`·`docs/glossary.md`·`docs/ui-ux.md`·`docs/demo.md`, `README.md`, `app/*/README.md`, `evals/admin_agent/README.md`를 고친다

하지 않는 것: 기존 대출 프로그램과의 연동이나 대출 기록 파일 가져오기, 기관 유형(`type`) 정리, `holding_imports` 테이블·사본 출처 `imported` 이름 바꾸기, 프롬프트 다듬기, 평가 세트 늘리기. 개선할 점은 design의 '미룰 일'에만 적는다.

## Capabilities

### New Capabilities
없음.

### Modified Capabilities
- `library/libraries`: 기관 정보에서 운영 방식을 없앤다
- `circulation/loans`: 대출 차단 요구사항과 외부 대출 시나리오를 없앤다
- `library/overdue-notices`: 외부 대출 기관의 409 요구사항과 "자체 대출 기관" 한정 문장을 없앤다
- `library/library-guide`: 안내 응답에서 운영 방식을 뺀다
- `library/purchase-requests`: 인기 후보를 기간 대출 수 하나로, 요청서 만들기의 외부 대출 시나리오를 없앤다
- `library/collection-analytics`: 상태별 사본 목록의 마지막 갱신 시각을 뺀다
- `catalog/collection-search`: 대출 상태 시각 요구사항을 없앤다
- `catalog/book-lookup`: 찾기 결과 항목에서 갱신 시각을 뺀다
- `catalog/holdings-import`: 권한·사본 값·미리 보기 삭제에서 운영 방식과 마지막 갱신 시각을 뺀다
- `circulation/member-basket`, `circulation/members`, `circulation/book-requests`: 외부 대출 갈래 문장과 시나리오를 없앤다
- `agent/librarian`: 운영 방식별 안내·프로필을 하나로, 화면 기능 안내와 대출 요청 안내를 [대출·반납] 하나로
- `agent/admin`: 운영 방식별 tool을 프로필 하나의 tool로, 외부 대출 시나리오를 없앤다
- `features/children`: 두 운영 방식 문장과 외부 대출 어린이 큐레이션 시나리오를 없앤다
- `platform/admin-agent-evals`: 외부 대출 평가 기관과 시나리오를 없앤다
- `platform/library-setup`: 기관 만들기에서 운영 방식을 뺀다
- `platform/dev-seed-data`: 두 기관 모두 대출 시드를 둔다
- `platform/web-ui`: 운영 방식에 따른 버튼·탭·카드·안내·줄 행동·[오늘] 셋째 줄·예시 질문 갈래를 하나로

## Impact

- DB: 마이그레이션 하나(`libraries.loan_mode`·제약, `holdings.last_synced_at` 지움, 갈 곳 없는 대출 중 사본 → 대출 가능). 테스트 DB에서만 적용하고 개발 DB(`chaekbang`)는 사용자가 정할 때까지 건드리지 않는다
- 서버: `app/library/models/library.py`(`LoanMode`), `models/catalog.py`, `schemas/library.py`·`guide.py`·`catalog.py`·`librarian.py`·`analytics.py`·`purchase_candidates.py`, `services/loans.py`·`overdue_notices.py`·`guide.py`·`setup.py`·`purchase_candidates.py`·`analytics.py`·`holding_imports.py`·`chat.py`·`admin_chat.py`, `recommendation/search.py`·`cards.py`, `tools.py`·`analytics_tools.py`·`purchase_tools.py`·`overdue_tools.py`, `librarian.py`·`admin_agent.py`, `api/librarian.py`·`admin_agent.py`·`overdue_notices.py`·`purchase_requests.py`, `app/main.py`, `app/seed/`, `scripts/create_library.py`
- 화면: `app/web/public/librarian/`(`main.js`·`actions.js`·`basket.js`·`index.html`·`librarian.css`), `shared/card.js`·`api.js`, `admin/`(`main.js`·`today.js`·`members.js`·`collection.js`·`chat.js`·`index.html`·주석)
- 평가: `evals/admin_agent/`(시나리오·기관·실행기·README), `evals/librarian/`(시나리오·실행기·기관), `evals/conversation/`
- 테스트: 약 55개 파일에서 외부 대출 갈래 검사를 지우거나 하나로 합친다
- 문서: CLAUDE.md, `docs/design.md`·`glossary.md`·`ui-ux.md`·`demo.md`, README들. `docs/roadmap.md`는 archive 때
- LLM·외부 API 호출 없음(평가를 다시 돌릴 때만 승인 뒤)
