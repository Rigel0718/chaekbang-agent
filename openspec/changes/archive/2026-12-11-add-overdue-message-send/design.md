# Design

## Context

- 승인 틀(`app/library/approval.py`)의 승인은 승인과 실행을 한 트랜잭션에서 끝낸다. DB 안의 일(게시, 금액 기록)이라 실행이 실패하면 승인도 되돌릴 수 있어서다. 문자는 되돌릴 수 없다.
- 작업 요청(`admin_actions`)은 사본 한 권 전용이다(`holding_id`가 비어 있을 수 없고 만료 10분).
- 연체 안내 목록(`services/overdue_notices.py`)은 요청할 때마다 계산하고 저장하지 않는다. 회원 값은 이 목록 응답에만 있다.
- `loans`에는 `(library_id, id)` 유일 제약이 없어 복합 외래 키로 가리킬 수 없다.
- 회원을 지우면 반납된 대출의 `member_id`가 NULL이 된다(`delete_member`).
- 바깥 서비스 접점은 `Protocol`과 `Depends`로 주입한 예가 있다(`ListPriceLookup`).
- 기본 양식은 예시 한 건이 cp949로 117바이트라 SMS 한도(90바이트)를 넘는다. 진짜 업체에서는 LMS 요금이 된다.
- 동기는 proposal.md - Why를 본다.

## Goals / Non-Goals

**Goals:**
- 승인 전에는 한 건도 나가지 않고, 승인이 겹치거나 서버가 중간에 꺼져도 같은 건이 두 번 나가지 않는다.
- 회원 값이 LLM, 기록, 묶음 API, 서버 로그에 들어갈 길이 없다.
- 진짜 업체로 바꿀 때 발송기 구현과 주입만 바꾸면 된다.

**Non-Goals:**
- 진짜 업체의 도착 확인, 업체 메시지 번호, 요금 기록.
- 백그라운드 작업기. 보내기는 승인 요청 안에서 끝난다.
- 묶음 취소와 반려. 승인하지 않으면 나가지 않고, 날이 지나면 승인할 수 없다.

## Decisions

### D1. 승인 틀을 쓰되 승인을 먼저 커밋한다

묶음 테이블에 `ApprovalMixin`을 섞고 `CONFIRMING`의 상태를 쓴다. 뜻은 이렇다.

```
pending_approval --[승인]--> approved ------------> confirmed
  대상 고정        커밋      보내는 중 또는 멈춤     남은 건 없음
                               ^      |
                               +------+ 이어서 보내기
```

승인은 `transition`(조건부 갱신)과 커밋이 전부이고, 보내기는 그 뒤에 한다. 남은 건이 없으면 `mark_executed`로 `confirmed`가 된다.

- 대안: `admin_actions`에 종류를 더하기. 사본 전용 칸을 모두 비울 수 있게 바꿔야 하고, 원칙 3이 밖으로 나가는 일은 승인 흐름이라고 정한다.
- 대안: 지금처럼 한 트랜잭션. 보낸 뒤 커밋이 실패하면 이미 나간 문자의 기록이 사라지고 다시 승인할 수 있게 된다.

### D2. 테이블 둘

`overdue_message_batches`: `id`, `library_id`, 승인 칸(`ApprovalMixin`), `body`(양식 문장 300자), `target_date`, `sender`(발송기 이름), `opted_out_count`·`no_phone_count`·`not_mobile_count`·`recently_sent_count`, `created_at`, `updated_at`. `(library_id, id)` 유일.

`overdue_messages`: `id`, `library_id`, `batch_id`, `loan_id`, `status`(`queued`·`sending`·`sent`·`failed`·`skipped`·`unknown`), `reason`(아래, 비어 있을 수 있음), `attempted_at`. `(batch_id, loan_id)` 유일, 묶음과 대출을 `(library_id, …)` 복합 외래 키로 가리키고 둘 다 CASCADE. 이를 위해 `loans`에 `uq_loans_library_id_id`를 더한다.

`reason` 값: `returned`(연체가 아니게 됨), `opted_out`, `no_phone`, `not_mobile`, `rejected`(발송기가 거절), `expired`(날이 지남).

- 이름, 회원번호, 전화번호, 채운 문안, `member_id`를 두지 않는다. 누구에게 보냈는지는 대출을 통해서만 알 수 있고, 회원을 지우면 연결이 끊긴다. 따라서 보관 기간과 지우기 작업이 필요 없다.
- 잃는 것: 번호를 바꾼 회원에게 예전 어느 번호로 보냈는지는 알 수 없다(2026-12-11 사용자 확정).

### D3. 만들기: 대상은 코드가 고른다

`create_batch(session, library_id, sender)`:
1. 기관 행을 `FOR UPDATE`로 잠근다(회원번호 자동 매기기와 같은 방식).
2. `approved`인 묶음이 있으면: 오늘 것이면 409, 지난 날 것이면 남은 건을 닫고(D5) 계속한다.
3. 승인 대기 묶음이 있으면 지운다(건별 행은 CASCADE). 아직 아무것도 나가지 않은 행이라 기록을 잃지 않는다.
4. 연체 대출마다 빼는 까닭을 하나 정한다. 순서는 수신 거부 → 번호 없음 → 휴대폰 아님 → 최근에 보냄이다.
5. 보낼 대출이 없으면 409(까닭별 건수를 문구에 넣음). 있으면 묶음(`pending_approval`)과 `queued` 행을 저장한다.

`library_id`의 부분 유일 인덱스(`status IN ('pending_approval','approved')`)가 기관마다 진행 중인 묶음 하나를 저장 계층에서도 지킨다.

- 빼는 까닭을 정하는 함수는 하나(`services/overdue_exclusion.py`의 `exclusion_of`)이고 연체 안내 목록도 같은 함수를 쓴다. 화면의 줄 표시와 실제 묶음이 어긋나지 않는다.
- 휴대폰은 `01[016789]`로 시작하는 10~11자리다.
- 최근에 보냄: 같은 발송기의 묶음에서 `sent`나 `unknown`이고 묶음 날짜가 `오늘 − 7일`보다 뒤인 대출(`RESEND_AFTER_DAYS = 7`, 코드값). 12월 1일에 보냈으면 7일까지 빼고 8일부터 다시 넣는다. 발송기 이름으로 나누므로 가짜 기록이 진짜 업체의 계산에 들어가지 않는다.

### D4. 보내기: 건마다 잡고, 보내고, 적는다

`_deliver(session, batch, sender)`는 `queued` 행을 id 순으로 하나씩 처리한다.
1. 조건부 갱신으로 `queued → sending`. 바뀐 행이 없으면 다음 건으로 간다.
2. 같은 트랜잭션에서 대출과 회원을 읽는다. 연체가 아니면 `skipped/returned`, 수신 거부·번호 없음·휴대폰 아님이면 `skipped`와 그 까닭. 커밋한다.
3. 트랜잭션 밖에서 문안을 채워 발송기를 부른다. 문안은 묶음의 `body`, 연체 일수는 `target_date` 기준이다.
4. 결과를 커밋한다.

| 발송기의 답 | 건의 상태 | 다음 |
| --- | --- | --- |
| 받음 | `sent` | 계속 |
| 거절(번호 문제) | `failed/rejected` | 계속 |
| `SenderUnavailable`(보내지 않은 것이 확실) | `queued`로 되돌림 | 멈춤 |
| 그 밖의 예외(보냈는지 모름) | `unknown` | 멈춤 |

끝에 `queued`·`sending`이 없으면 `confirmed`로 둔다. 멈추면 `approved`로 남고 응답은 200이며 건수로 알린다.

- 4번 전에 서버가 꺼지면 행이 `sending`으로 남는다. 보냈는지 알 수 없으므로 다시 보내지 않는다(중복보다 빠뜨림을 고른다. 담당자가 직접 연락할 수 있다).
- 문안과 번호는 지역 변수로만 있고 로그에 쓰지 않는다. 발송기 예외는 종류 이름만 남긴다.

### D5. 이어서 보내기와 지난 날의 묶음

`resume`은 `approved`이고 `target_date`가 오늘일 때만 된다. 남은 `sending`을 `unknown`으로 바꾸고 D4를 다시 돈다. 건마다 조건부로 잡으므로 원래 보내기가 아직 돌고 있어도 두 번 나가지 않는다. 원래 보내기가 나중에 결과를 적으면 `unknown`을 `sent`나 `failed`로 고친다.

날이 바뀌면 연체 일수가 달라져 승인한 문안이 사실과 어긋난다. 그래서 지난 날의 `approved` 묶음은 다음 묶음을 만들 때 `queued → skipped/expired`, `sending → unknown`으로 닫고 `confirmed`로 둔다. 주기 작업은 두지 않는다.

### D6. 발송기 접점

`app/library/messaging.py`:
- `MessageSender`(Protocol): `name: str`, `async send(phone, text) -> SendResult`(`accepted`·`rejected`), `SenderUnavailable`.
- `is_practice(발송기 이름)`: 묶음에 저장된 이름으로 정한다. 업체를 바꾼 뒤에도 지난 묶음이 연습용이었는지 맞게 답한다.
- `FakeSender`: `name="fake"`, 늘 `accepted`. 저장·출력·외부 호출이 없다.
- `current_sender()`가 지금 발송기를 주고 API는 `Depends`로 받는다. tool은 묶음을 만들 때 이름만 쓴다.

실패는 테스트가 답을 정한 발송기를 주입해 확인한다. 특정 번호면 실패하는 규칙은 제품 코드에 넣지 않는다. `.env`에 발송기 설정을 두지 않는다. 진짜 업체를 붙이는 change가 정한다.

### D7. API와 응답

| 경로 | 하는 일 |
| --- | --- |
| `POST /overdue-messages` | 묶음 만들기(201) |
| `GET /overdue-messages?limit=` | 최근 묶음부터(1~20, 기본 1) |
| `GET /overdue-messages/{id}` | 묶음 하나 |
| `POST /overdue-messages/{id}/approve` | 승인하고 보내기 |
| `POST /overdue-messages/{id}/resume` | 이어서 보내기 |

응답은 하나의 모양이다: id, 상태, 묶음 날짜, `can_approve`, `can_resume`, `is_practice`, 양식 문장, 받을 건수, 까닭별 제외 건수, 상태별 건수, 만든·승인·끝난 시각. 회원 값과 대출 id는 없다. 다음 change의 원격 채널이 이 응답을 그대로 써도 회원 값이 나가지 않는다.

연체 안내 목록의 줄에는 `exclusion`(빼는 까닭 또는 null)과 `last_message`(날짜와 결과, 없으면 null)를 더한다. 같은 발송기의 `sent`·`failed`·`unknown`만 본다.

### D8. 운영 에이전트

- tool `prepare_overdue_messages`(입력 없음)는 `create_batch`만 부른다. 결과는 묶음 id, 받을 건수, 까닭별 제외 건수, 연습용인지, "관리자가 [승인]해야 나간다. 너는 승인할 수 없다"다. 입력이 없으므로 LLM이 회원을 가리킬 방법이 없다.
- 결과 사건은 `ActionLink(action="overdue_messages", id)`다. 화면의 작업 카드 갈래를 함께 쓴다.
- 프롬프트 v10의 "연체 안내" 절: "문자 보내 줘"는 tool을 부르고 건수, 답 아래 [승인], 연습용임을 한 번씩 말한다. 한 명만·일부만 보내기는 tool을 부르지 않고 아직 못 한다고 답하며 [오늘의 연체]를 알린다(`other`). 대신 승인하지 않는다. "안내문 만들어 줘"는 지금처럼 tool 없이 양식을 안내한다. "이 시스템은 문자를 보내지 않아" 문장은 지운다.

### D9. 화면

- 대화 카드와 [오늘의 연체]의 작은 창이 같은 그리기 함수를 쓴다: 받을 건수, 제외 건수, 양식 문장, 연습용 안내, [승인] 또는 [이어서 보내기].
- [문자 보내기]는 묶음을 만들고 작은 창을 연다. 창의 [승인]이 승인이다. 창을 닫으면 묶음은 승인 대기로 남지만 나가지 않는다.
- 카드의 [받을 사람 보기]는 [오늘의 연체]로 간다. [승인 목록]과 [오늘]의 승인 대기 수에는 넣지 않는다. [승인 목록]은 회원 값을 보일 수 없는 탭이고, 그날만 유효한 묶음이 쌓이는 일도 피한다.

### D10. 평가

평가 기관의 연체 회원에게 가짜 휴대폰 번호(`0100000…`)를 준다. 지금은 번호가 없어 받을 사람이 0명이다. 시나리오 넷을 더하고(37 → 41), 초안 충실도 열에서 "묶음을 기대하면 성공한 tool이 하나이고 턴 뒤에도 `pending_approval`", "기대하지 않으면 없음"을 본다.

## Risks / Trade-offs

- [담당자가 실제로 보냈다고 믿음] → 카드, 창, 에이전트 답이 모두 연습용임을 알린다. `is_practice`는 발송기가 정하므로 진짜 업체로 바꾸면 함께 사라진다.
- [세 권 연체한 회원은 세 통을 받음] → 화면에 보이는 문안 그대로 보내는 쪽을 골랐다. 진짜 업체 전에 회원별로 묶는다. 건별 행이 대출 단위라 그때도 중복 계산을 그대로 쓸 수 있다.
- [승인 요청이 길어짐] → 가짜 발송기는 즉시 답하고 작은도서관의 하루 연체는 수십 건이다. 진짜 업체 때 백그라운드 실행을 다시 본다.
- [새 묶음이 예전 카드를 없앰] → 예전 카드를 누르면 404 문구가 보인다. 같은 날 둘을 승인하는 일보다 낫다.
- [`unknown`인 회원은 문자를 못 받았을 수 있음] → [오늘의 연체] 줄에 "확인 필요"로 보여 담당자가 직접 연락한다.
- [야간에도 보낼 수 있음] → 사람이 눌러야 나가고 지금은 가짜다. 진짜 업체를 붙이기 전에 수신 동의, 야간 규정, 발신번호 등록과 함께 확인한다.

## Migration Plan

- Alembic 리비전 하나: 테이블 둘, `members.message_opt_out`(NOT NULL, 기본 false), `uq_loans_library_id_id`. 기존 행의 값은 바뀌지 않는다.
- 되돌리기는 downgrade로 셋을 지운다. 발송 기록과 수신 거부 표시가 사라지므로 먼저 백업한다.
- 개발 DB 적용은 사용자가 한다(내 PC WSL 터미널, 저장소 폴더): 백업 뒤 `uv run alembic upgrade head`.
