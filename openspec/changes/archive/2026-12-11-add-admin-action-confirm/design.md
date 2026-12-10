# Design

## Context

- 운영 에이전트의 쓰기는 지금 초안 둘(큐레이션, 구매 요청서)뿐이다. 둘 다 만든 자리에서 `pending_approval`로 올라가고, 승인은 [승인 목록]의 REST가 `app/library/approval.py`의 조건부 전이로 한다(설계 원칙 3).
- 사본 상태는 `services/holdings.update_holding`이 바꾼다. 대출 중인 사본의 상태 변경은 409("먼저 반납해 주세요")이고, 반납은 `services/loans.return_loan`(등록번호, 사본을 `available`로)이 한다.
- 결과 사건은 `schemas/admin_results.py`의 `TableResult`·`DraftLink` 둘이고, 화면(`app/web/public/admin/chat.js`)은 초안마다 [초안 보기]만 둔다.
- tool 입력은 `record_fields`로 고른 필드만 실행 기록에 남고, 결과 사건은 기록에 남지 않는다.
- 동기는 proposal.md - Why를 본다.

## Goals / Non-Goals

**Goals:**
- 에이전트가 제안만 하고, 사람이 확인하면 코드가 실행하는 가벼운 쓰기 단계를 하나의 틀로 만든다. 연체 문자(다음 change)는 승인 흐름을 쓰지만, 원격 채널의 버튼은 이 틀과 승인 API를 함께 부른다.
- 회원 값이 LLM·기록·결과 사건에 들어가지 않는 지금 성질을 쓰기 tool에서도 지킨다.

**Non-Goals:**
- 대화 밖에서 작업 요청 만들기(만드는 API 없음), 작업 요청 목록 화면.
- 사본 상태 말고 다른 작업 종류(회원·대출·삭제). 변상, 분실 회원 기록.
- 원격 채널, 문자 발송, 출구 정규식 검사(다음 change들).
- 반려 카드(반려는 사유 입력이 있어 [승인 목록]에 둔다).

## Decisions

### D1. 작업 요청은 승인 틀과 다른 테이블로

`admin_actions` 테이블 하나에 `kind`(`holding_status`), `status`(`proposed`·`executed`·`cancelled`, StrEnum + DB enum), `holding_id`, `target_status`, `expected_status`(제안 때의 사본 상태), `closes_loan`, `created_at`, `expires_at`, `executed_by`(staff, SET NULL), `executed_at`, `cancelled_at`을 둔다. `library_id`와 `(library_id, holding_id)` 복합 외래 키(`loans`와 같은 꼴, 사본을 지우면 CASCADE)로 기관 데이터 테이블 규칙을 따른다.

- 대안: `ApprovalMixin`을 섞어 `draft → pending_approval → approved → confirmed`로. 승인 틀은 "내용물이 있고 고칠 수 있는 초안"을 위한 것이라 상태가 여섯이고 반려·수정·내리기가 붙는다. 한 번 누르는 작업에는 무겁고, [승인 목록]에 작은 일이 쌓인다. 사용자 결정(2026-12-11): 따로 둔다.
- 종류 칸은 지금 값 하나지만 다음 종류(원격 채널에서 쓸 다른 작업)를 위해 둔다. 종류별 값은 칸으로 두고 JSON에 넣지 않는다(테스트로 회원 값 없음을 보기 쉽다).

### D2. 만료는 읽을 때 계산

`expires_at = created_at + 10분`(모듈 상수 `ACTION_TTL`). 저장 상태에는 `expired`가 없고, 읽기 스키마가 `proposed`이면서 지금 시각이 `expires_at` 이상이면 `expired`로 낸다. 시각은 `app/core/clock`을 써서 테스트가 고정한다.

- 대안: 주기 작업으로 `expired`를 저장. 이 서버에는 주기 작업이 없고, 만료 행을 지울 필요도 없다.
- 10분: 담당자가 대화를 읽고 카드를 누르기에 충분하고, 지난 대화의 카드를 한참 뒤에 실수로 누르는 일을 막는다. 만료되면 다시 부탁하면 된다.

### D3. 확인은 조건부 갱신 + 사본 잠금 한 트랜잭션

확인 순서: ① `UPDATE admin_actions SET status='executed', executed_by, executed_at WHERE id AND library_id AND status='proposed' AND expires_at > now RETURNING` → 0행이면 상태를 읽어 404/409. ② 사본을 `FOR UPDATE`로 잠그고 상태가 `expected_status`와 다르면 409(롤백하므로 ①도 되돌아간다). ③ 작업 실행. ④ 커밋. 취소는 ①과 같은 조건부 갱신(`cancelled`)만 한다.

- 겹친 확인·취소는 ①의 `WHERE status='proposed'`가 하나만 통과시킨다(`approval.transition`과 같은 방식).
- 사본 상태는 `update_holding`을 부르지 않고 이 service가 바꾼다. `update_holding`은 대출 중 사본을 막고 자체 커밋을 하기 때문이다. 상태 값 검증(대출 중 금지 등)은 제안 단계와 ②가 맡는다.

### D4. 대출 중 분실 = 반납 기록 + 분실

`services/loans.py`에 커밋하지 않는 함수(`close_open_loan(session, library_id, holding)`)를 두고, 그 사본의 반납 안 된 대출에 `returned_on = clock.today()`를 쓴다. `return_loan`도 이 함수를 쓰게 고쳐 반납 규칙을 한 곳에 둔다. 그 뒤 사본을 `lost`로 둔다.

- 반납일이 남으므로 대출 통계에서는 반납된 대출로 센다. 분실 대출을 따로 표시하는 칸은 만들지 않는다(변상·연체료는 범위 밖, CLAUDE.md "하지 말 것"). 개선 사항으로 roadmap에 적는다.
- 사용자 결정(2026-12-11): 거절하지 않고 한 번에 처리한다.

### D5. tool 입력과 결과

`propose_holding_status` 입력은 `accession_number: str`(앞뒤 공백만 지운다), `status: Literal["lost","damaged","withdrawn"]`. `record_fields=("accession_number","status")`. 결과는 `action_id`, `title`, `accession_number`, `current_status`, `target_status`, `closes_loan`, `expires_at`, `note`("관리자가 [확인]해야 실행된다. 너는 확인할 수 없다"). 서명은 공식 서지 먼저(연체 목록과 같은 규칙). 오류는 `DomainError` 문구를 실행기가 LLM에 돌려주는 지금 방식 그대로다.

- 등록번호만 받는 이유: 서명으로 받으면 복본이 여럿일 때 LLM이 하나를 고르게 된다(원칙 7). 담당자는 책을 손에 들고 등록번호를 읽을 수 있다. 서명으로 사본을 찾아 주는 흐름은 개선 사항으로 둔다.
- 결과 사건은 `ActionLink(kind="action", action="holding_status", id)`이고 `present`가 만든다. 화면이 카드 내용을 API로 읽으므로 결과 사건에는 서명조차 싣지 않는다(초안과 같은 방식).

### D6. 프롬프트 v8

`LOAN_NOTE` 뒤에 "사본 상태" 절을 더한다: 분실·훼손·제적 요청이면 등록번호로 `propose_holding_status`를 부른다, 등록번호가 없으면 묻는다, 답에 무엇을 어떻게 바꾸는지와 "답 아래 [확인]을 누르면 바뀌어요"를 한 번 쓴다, 대출 중 분실은 반납 처리도 함께 된다고 알린다, 너는 확인할 수 없다, 삭제·대출·반납·회원 정보 수정은 하지 않고 [도서 목록]·[회원] 탭과 이용자 화면의 [대출·반납]을 안내한다(종류 `other`). 승인 안내 문장은 "[승인 목록]" 대신 "답 아래 [승인]이나 [승인 목록]"으로 바꾼다.

### D7. 화면 카드

`chat.js`의 `showResults`가 표 다음에 초안 카드와 작업 카드를 그린다. 카드는 답이 나온 뒤 API로 내용을 읽고(읽는 동안 뼈대 줄), 버튼 동작 뒤 다시 읽는다. 초안 [승인]은 [승인 목록]의 [승인]과 같이 확인 한 번(`confirm()`이 아닌 기존 확인 창 함수)을 거친다. 작업 [확인]은 카드 자체가 확인 단계이므로 한 번 더 묻지 않는다. 승인·확인 뒤 승인 대기 수를 다시 센다(지금 `onDone`과 같은 함수).

- 구매 요청서 카드의 어림 금액은 상세 API의 `estimate`를 쓴다. YES24 조회가 실패하면 상세 API가 주는 그대로(금액 없음) 보이고, 승인 API가 503이면 서버 문구를 보인다.

### D8. 평가

`evals/admin_agent/scenarios.py`에 시나리오를 더한다: 훼손 처리(등록번호 있음), 등록번호 없는 분실, 대출 중 분실(회원 값 없음), 삭제 요청(`other`), 확인해 달라는 요청. 판정은 tool 호출과 입력, 작업 요청 상태가 `proposed`로 남는지(실행되지 않음), `must_say`("[확인]"), `absent`(회원 값)다. 평가 기관의 사본 상태를 바꾸지 않으므로 분석 시나리오의 숫자에 영향이 없다. 지금 32개 + 5개, 실행 전 비용을 알린다.

## Risks / Trade-offs

- [LLM이 다른 등록번호를 넣음] → 카드가 서명과 등록번호를 보이고 사람이 확인한다. 평가에 등록번호 그대로 옮기기를 넣는다.
- [오래된 카드를 누름] → 10분 만료와 `expected_status` 비교로 409.
- [분실 대출이 반납으로 집계됨] → 문서에 밝히고 개선 사항으로 남긴다.
- [같은 담당자가 제안과 확인을 함] → 작은도서관은 담당자가 한 명이라 의도한 것이다. 승인 흐름도 만든 사람이 승인할 수 있다(`library/approval-flow`).
- [원칙 3이 넓어짐] → CLAUDE.md 원칙 3에 "되돌릴 수 있는 기관 안 작업(사본 상태)은 에이전트가 제안하고 관리자가 대화에서 확인하면 코드가 실행한다. 밖으로 나가는 일과 게시·확정은 승인 흐름이다"를 더한다.

## Migration Plan

- Alembic 리비전 하나(`admin_actions` 테이블, `admin_action_status`·`admin_action_kind` enum). 되돌리기는 downgrade로 테이블과 enum을 지운다. 기존 데이터 변경 없음.
- 개발 DB 적용은 사용자가 한다(내 PC WSL 터미널, 저장소 폴더): 백업 뒤 `uv run alembic upgrade head`.
