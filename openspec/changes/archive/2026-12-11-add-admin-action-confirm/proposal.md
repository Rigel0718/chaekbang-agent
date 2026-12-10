# Proposal

## Why

운영 에이전트는 분석과 초안까지만 하고, 실제 업무는 담당자가 화면을 옮겨 다니며 한다. 책이 훼손되거나 분실되면 [도서 목록]에서 사본을 찾아 상태를 바꾸고, 빌려 간 분이 잃어버렸으면 이용자 화면에서 먼저 반납한 뒤 다시 바꿔야 한다. 에이전트가 만든 큐레이션·구매 요청서 초안도 [승인 목록]으로 가서 승인한다. 대화 하나로 이 기본 업무를 끝내되, 되돌리기 어려운 쓰기는 사람이 한 번 확인한 뒤 코드가 실행하게 한다. 원격 채널(디스코드·MCP)과 연체 문자 발송의 바탕이 되는 첫 쓰기 단계다.

## What Changes

- **작업 요청(확인 후 실행)**: 승인 흐름(초안 → 승인 대기 → 승인)보다 가벼운 쓰기 단계를 새로 둔다. 운영 에이전트가 작업을 제안하면 작업 요청 행(`proposed`)이 생기고, 같은 기관의 관리자가 [확인]하면 코드가 실행(`executed`), [취소]하면 `cancelled`, 10분이 지나면 확인할 수 없다(`expired`). 실행은 한 번만 된다(겹친 확인은 하나만 반영). 에이전트에는 확인·실행 tool이 없다.
- **사본 상태 작업**: 첫 작업 종류는 사본 상태 바꾸기(분실·훼손·제적)다. 등록번호로 사본을 가리킨다. 대출 중인 책을 분실로 바꾸면 그 대출을 반납 처리하고 사본을 분실로 두는 일을 한 트랜잭션에서 한다(변상·회원 후속 조치는 없다). 대출 중인 책의 훼손·제적은 제안 단계에서 거부한다. 제안 뒤 사본 상태가 바뀌었으면 확인은 409다.
- **운영 에이전트 tool `propose_holding_status`**: 등록번호와 바꿀 상태를 받아 작업 요청을 만든다. 결과는 작업 id, 서명, 등록번호, 지금 상태, 바꿀 상태, 대출을 닫는지, 만료 시각이다. 회원 값은 없다. 결과 사건에 새 모양 `kind = action`(작업 id)을 더한다.
- **작업 요청 API**: `GET /admin-actions/{id}`, `POST /admin-actions/{id}/confirm`, `POST /admin-actions/{id}/cancel`. 관리자 토큰만, 기관 범위 안에서만.
- **대화 안 카드**: [AI 도우미]는 작업 결과 아래에 확인 카드(무엇을 어떻게 바꾸는지, [확인]·[취소])를, 초안 결과 아래에 승인 카드(큐레이션: 제목·권수, 구매 요청서: 항목 수·어림 금액, [승인]·[초안 보기])를 보인다. 승인 카드는 기존 승인 API를 부른다. 반려는 [승인 목록]에서 한다.
- **프롬프트 v8**: 사본 상태 요청을 다루는 규칙(등록번호가 없으면 묻는다, 확인 카드를 안내한다), 승인 요청 안내를 "답 아래 [승인] 또는 [승인 목록]"으로 고친다. 회원 삭제·사본 삭제·대출·반납 요청은 하지 않는다고 안내한다.
- **평가**: 운영 에이전트 평가(`evals/admin_agent`)에 사본 상태 요청과 금지 요청 시나리오를 더한다.
- **설계 원칙 3**: CLAUDE.md 설계 원칙 3에 "확인 후 실행" 단계를 한 문장 더한다.

## Capabilities

### New Capabilities

- `library/admin-actions`: 운영 에이전트가 제안하고 관리자가 확인해 코드가 실행하는 작업 요청. 상태, 만료, 한 번만 실행, 기관 범위, 첫 종류인 사본 상태 바꾸기(대출 중 분실 포함).

### Modified Capabilities

- `agent/admin`: 사본 상태 제안 tool, 결과 사건의 작업 모양, 프로필 tool 목록과 버전, 승인 요청 안내, 사본 상태 요청에 답하기, 작업 결과의 회원 값 금지.
- `platform/web-ui`: [AI 도우미]의 작업 확인 카드와 초안 승인 카드.

## Impact

- 서버: 새 테이블 `admin_actions`(마이그레이션 하나), `app/library/models/`·`services/admin_actions.py`·`api/admin_actions.py`·`action_tools.py`, `app/library/admin_agent.py`(tool·프롬프트 v8), `app/library/schemas/admin_results.py`(`ActionLink`), `app/main.py`(라우터).
- 화면: `app/web/public/admin/chat.js`, `admin.css`, `app/web/public/shared/api.js`.
- 테스트: `tests/library/`(작업 요청 service·API·tool·개인정보), `tests/platform/test_web_ui.py`.
- 평가: `evals/admin_agent/`(시나리오, 평가 기관에 사본 상태 확인). LLM 호출이라 실행 전 비용을 알리고 승인받는다.
- 문서: `CLAUDE.md` 설계 원칙 3, `app/library/README.md`, `docs/roadmap.md`(archive 때).
- 대출·반납 화면과 기존 사본 수정 API(`PATCH /holdings/{id}`)의 동작은 바뀌지 않는다.
