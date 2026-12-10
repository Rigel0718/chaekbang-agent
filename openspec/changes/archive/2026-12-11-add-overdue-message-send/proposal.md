# Proposal

## Why

담당자는 [오늘의 연체]의 문안을 보고 회원에게 한 사람씩 직접 연락하고, 누구에게 언제 연락했는지는 시스템에 남지 않는다. 관리자가 그날의 연체를 한 번 승인하면 코드가 보내고 기록하게 한다. 운영 에이전트가 관여하는 일 가운데 도서관 밖으로 나가는 첫 작업이라, 실제 문자 업체를 붙이기 전에 승인·중복 방지·실패 처리의 틀을 **가짜 발송기**로 먼저 만든다. 외부 호출과 비용은 없다.

## What Changes

- **연체 문자 묶음**: 그날의 연체 대출 전체를 한 묶음으로 만들고 관리자가 한 번 승인한다. 대상 대출과 양식 문장은 만들 때 고정하고 그날만 승인할 수 있다. 새로 만들면 승인 대기 중이던 묶음을 대신한다. 한 권에 한 통이고 문안은 지금의 연체 안내 양식으로 코드가 채운다.
- **승인 뒤 보내기**: 승인을 먼저 저장한 뒤 한 건씩 보낸다. 보내기 직전에 반납·수신 거부·번호를 다시 본다. 같은 건은 한 번만 보낸다.
- **빼는 대출**: 수신 거부, 번호 없음, 휴대폰이 아닌 번호, 최근 7일 안에 보낸 대출을 빼고 까닭별 건수를 보인다.
- **실패**: 자동으로 다시 보내지 않는다. 발송기를 쓸 수 없으면 멈추고 [이어서 보내기]로 남은 건만 보낸다. 결과를 모르는 건은 "확인 필요"로 두고 다시 보내지 않는다.
- **발송 기록**: 대출 id, 상태, 까닭, 시각만 남긴다. 이름, 회원번호, 전화번호, 채운 문안은 저장하지 않는다.
- **발송기 접점과 가짜 발송기**: 가짜 발송기는 아무 데도 보내지 않고 성공을 돌려준다. 화면과 에이전트 답은 연습용이라 실제 문자가 나가지 않는다고 알린다.
- **회원의 문자 수신 거부**: 회원에 표시 하나를 더하고 회원 정보 창에서 켜고 끈다.
- **시작은 둘**: 운영 에이전트의 새 tool(묶음 만들기만, 답 아래 카드에서 [승인])과 [오늘의 연체]의 [문자 보내기].
- **프롬프트 v10과 평가**: 연체 문자 요청을 다루는 규칙, 시나리오 넷을 더한다.
- **승인 흐름의 예외**: 밖으로 보내는 종류는 승인을 저장한 뒤 실행한다(지금은 승인과 실행이 한 트랜잭션).

## Capabilities

### New Capabilities

- `library/overdue-messages`: 연체 문자 묶음의 대상 고르기, 승인, 한 건씩 보내기, 이어서 보내기, 발송 기록과 개인정보, 발송기 접점, API.

### Modified Capabilities

- `library/approval-flow`: 밖으로 보내는 종류의 승인과 실행 순서, 연체 문자 묶음의 전이(반려 없음, 새 묶음이 승인 대기를 대신함).
- `library/overdue-notices`: 연체 안내 목록의 줄에 빼는 까닭과 마지막 문자를 더함.
- `circulation/members`: 회원의 문자 수신 거부 표시.
- `agent/admin`: 연체 문자 묶음 tool, 결과 사건, 프로필 tool 목록과 버전, 연체 문자 요청에 답하기, 회원 값 금지.
- `platform/web-ui`: 연체 문자 카드, [오늘의 연체]의 [문자 보내기]와 줄 표시, 연습용 안내, 회원 정보 창의 수신 거부, 부르는 경로.
- `platform/database-schema`: 테이블 둘과 회원 칸 하나.
- `platform/admin-agent-evals`: 연체 문자 시나리오의 판정과 평가 기관의 전화번호.

## Impact

- 서버: 새 테이블 `overdue_message_batches`·`overdue_messages`, 새 칸 `members.message_opt_out`, `loans`의 `(library_id, id)` 유일 제약(마이그레이션 하나). `app/library/`의 모델·스키마·service·API·tool, 발송기 접점 `messaging.py`, `admin_agent.py`(프롬프트 v10), `app/main.py`, `app/models.py`.
- 화면: `app/web/public/admin/`의 `cards.js`·`chat.js`·`overdue.js`·`members.js`·`index.html`·`admin.css`, `shared/api.js`.
- API 더하기: `POST`·`GET /overdue-messages`, `GET /overdue-messages/{id}`, `POST /overdue-messages/{id}/approve`, `POST /overdue-messages/{id}/resume`. 기존 응답에는 필드만 더한다(BREAKING 없음).
- 평가: `evals/admin_agent/` 시나리오 37 → 41개. LLM 호출이라 실행 전 비용을 알리고 승인받는다.
- 문서: `CLAUDE.md` 설계 원칙 3, `app/library/README.md`, `docs/glossary.md`, `docs/design.md`, `docs/roadmap.md`(archive 때).
- 새 의존성과 `.env` 값은 없다.
- 하지 않는 것: 실제 업체 연결, 도착 확인, 예약 발송, 야간 제한, 한 명만 보내기, 연체 일수로 고르기, 회원별로 묶은 문안, 알림톡.
