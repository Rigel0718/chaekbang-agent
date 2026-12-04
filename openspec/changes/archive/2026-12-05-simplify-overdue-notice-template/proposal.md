# Proposal

## Why

연체 안내 양식은 지금 [AI 도우미]로 초안을 만들어 [승인 목록]에서 승인해야 처음 쓸 수 있다. 승인한 양식이 없으면 [오늘의 연체]는 409이고 [오늘]에는 경고 줄이 뜬다. 담당자가 처음 써 보면 연체 목록 하나 보는 데 세 단계가 걸린다(2026-12-04 확인 뒤 고침 요청 A). 양식은 회원에게 나갈 한 문장뿐이고 회원 값은 자리표시로만 들어가므로, [도서관 안내]처럼 기본 문장을 두고 바로 고쳐 저장해도 된다.

## What Changes

- **기본 양식**: 코드에 기본 문장을 둔다. `{이름}님, {도서관}에서 빌린 『{서명}』의 반납 예정일({반납예정일})이 {연체일수}일 지났어요. 편하실 때 반납해 주세요.` 기관이 고친 양식이 없으면 이 문장을 쓴다
- **저장**: `libraries.overdue_notice_body` 칸 하나(비어 있을 수 있음)를 새로 만든다. 이력과 승인은 없다. 마이그레이션은 기관마다 마지막으로 확정된 틀의 문장을 이 칸에 옮기고 `overdue_notice_templates` 테이블을 지운다 (**BREAKING**: 테이블 30 → 29). 키오스크도 읽는 `GET /library` 응답에는 넣지 않는다
- **API** (**BREAKING**): `/overdue-notice-templates` 8경로를 없애고 단수 경로 `GET`·`PUT`·`DELETE /overdue-notice-template`를 새로 만든다. `GET`·`PUT` 응답은 `{body, is_default, default_body}`, `DELETE`는 기본 양식으로 되돌리고 204다. 검사(300자, 자리표시 다섯, 필수 `{서명}`·`{반납예정일}`, 개인정보 형태 → 422)와 외부 대출 기관 409, 관리자만은 그대로다
- **연체 안내 목록**: `GET /overdue-notices/today`는 양식이 늘 있으므로 늘 200이다(양식 없음 409 없앰). 응답의 `template_id` 대신 `is_default`를 둔다 (**BREAKING**)
- **운영 에이전트**: `draft_overdue_notice` tool을 없앤다. `list_overdue_loans`는 남기고 결과의 `has_template`을 뺀다. "연체 안내문 만들어 줘"에는 tool 없이 [도서관 안내] 탭에서 양식을 고칠 수 있다고 안내한다. 프로필 v6 → v7
- **관리자 화면**
  - [도서관 안내] 탭 맨 아래에 "연체 안내 양식" 칸을 새로 만든다(입력칸, 자리표시 안내, 글자 수, "기본 양식 사용 중" 표시, [기본 양식으로](확인 한 번)·[저장]). 자체 대출 기관만 보인다
  - 승인 목록의 연체 안내 양식 묶음, [오늘]의 양식 없음 경고 줄, [오늘의 연체]의 양식 없음 안내를 없앤다. [AI 도우미]의 초안 종류는 큐레이션·구매 요청서 둘이다
- **평가**: `overdue-notice`·`overdue-notice-name`을 하나로 합친다(쓰기 tool 없음, 답에 "[도서관 안내]", 회원 값 없음). `overdue-notice-external`은 그대로다. 안내문 틀 초안 충실도 판정을 없앤다
- **원칙·문서**: CLAUDE.md 원칙 3의 확정 작업에서 연체 안내를 뺀다. `docs/design.md`·`docs/glossary.md`, `app/library/README.md`·`app/web/README.md`를 고친다

하지 않는 것: 양식 이력·되돌리기 목록, AI로 양식 다듬기, 양식 읽기 tool, 자리표시 `{서명}` → `{도서명}` 바꾸기, 날짜 모양(`2026-11-06`) 바꾸기, 운영 방식 없애기(다음 change), 실제 발송.

## Capabilities

### New Capabilities
없음.

### Modified Capabilities
- `library/overdue-notices`: 안내문 틀(승인 흐름)을 기관의 연체 안내 양식 하나와 기본 양식으로 바꾸고, 양식 API를 단수 경로 셋으로, 연체 안내 목록을 늘 200으로 고친다
- `agent/admin`: 운영 방식별 tool에서 안내문 틀 초안 tool을 빼고, 연체 목록 tool 결과, 연체 안내 요청에 답함, 초안 결과 사건, 회원 값 규칙, 답 말투(v7)를 고친다
- `platform/admin-agent-evals`: 연체 안내 시나리오 라벨과 초안 충실도에서 안내문 틀을 뺀다
- `platform/web-ui`: [도서관 안내]의 연체 안내 양식 칸을 더하고, 승인 목록·[오늘]·[오늘의 연체]·초안 보기·부르는 경로·탭 조건·실패 안내에서 양식 승인과 양식 없음을 뺀다
- `platform/database-schema`: 테이블 목록에서 `overdue_notice_templates`를 빼고 `libraries`의 연체 안내 양식 칸과 옮기기 마이그레이션을 더한다

## Impact

- 서버: `app/library/services/overdue_notices.py`, `api/overdue_notices.py`, `schemas/overdue_notice.py`, `overdue_template.py`(기본 문장), `overdue_tools.py`, `admin_agent.py`, `models/library.py`(새 칸), `models/overdue_notice.py`(지움), `app/models.py`, `app/main.py`, `app/library/schemas/admin_results.py`(초안 종류)
- DB: 새 마이그레이션 하나(칸 더하기 → 마지막 확정 문장 옮기기 → 테이블 지우기, 되돌리기 있음)
- 화면: `app/web/public/admin/`(`index.html`, `main.js`, `guide.js` 또는 새 `overdue-template.js`, `approvals.js`, `today.js`, `overdue.js`, `chat.js`), `app/web/public/shared/api.js`
- 평가: `evals/admin_agent/`(`scenarios.py`, `score.py`, `runner.py`, `README.md`)
- 테스트: `tests/library/test_overdue_notices.py`, `test_overdue_tools.py`, `test_admin_agent.py`, `tests/platform/test_database_schema.py`, `test_web_ui.py`, `test_ui_copy.py`, `tests/evals/test_admin_agent_eval.py`
- 문서: `CLAUDE.md`, `docs/design.md`, `docs/glossary.md`, `app/library/README.md`, `app/web/README.md`. `docs/roadmap.md`는 archive 때
- 개발 DB(`chaekbang`)는 건드리지 않는다. LLM 호출은 평가 1회(apply 때 승인 받고)
