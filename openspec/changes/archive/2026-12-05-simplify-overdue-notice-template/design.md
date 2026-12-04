# Design

## Context

- 지금 연체 안내 양식은 `overdue_notice_templates` 테이블(`ApprovalMixin`, `CONFIRMING`)이다. [AI 도우미]의 `draft_overdue_notice`가 승인 대기로 올리고, [승인 목록]에서 승인하면 확정된다. 쓰는 틀은 확정 시각이 가장 늦은 것이고(`services/overdue_notices.py`의 `current_template`), 없으면 `GET /overdue-notices/today`가 409(`NO_TEMPLATE`)다.
- 화면은 이 409를 세 곳에서 다룬다: [오늘의 연체](`overdue.js`의 경고 띠 + [AI 도우미]), [오늘](`today.js`의 `templateNote`), 승인 목록의 `templates` 묶음(`approvals.js`, `main.js`의 `enabledKinds`, `index.html`의 `group-templates`). [AI 도우미]의 초안 종류 표(`chat.js`의 `DRAFT_KINDS`)와 [오늘]의 `KIND_NAMES`에도 `templates`가 있다.
- 자리표시 검사(`overdue_template.py`의 `check_body`)는 스키마 검사기(`TemplateWrite`)에서 돌아 422 `detail`이 목록 모양이다. 화면은 목록 `detail`을 일반 실패 문구로 보이므로(`shared/api.js`) 지금은 어떤 자리표시가 틀렸는지 화면에 나오지 않는다. 문구도 "~습니다"다.
- 개인정보 형태 검사(`_check_body` → `mask_personal`)는 DB(회원번호)가 필요해 service에 있다.
- `GET /library`는 키오스크도 읽는다. 양식은 관리자만 볼 값이다.
- 정해진 것(2026-12-04, 사용자 탐색): 칸 하나·기본 문장·단수 API·`draft_overdue_notice` 없앰·admin v7·평가 둘을 하나로·[도서관 안내] 맨 아래 칸. 메모리 `overdue-default-template-plan`.

## Goals / Non-Goals

**Goals:**
- 양식을 승인 없이 기본 문장으로 바로 쓰고, [도서관 안내]에서 바로 고쳐 저장한다
- 양식 없음 409와 그 화면 갈래를 모두 없앤다
- 기존에 확정한 문장은 잃지 않는다(마이그레이션이 옮김)

**Non-Goals:**
- 양식 이력, 여러 양식, 양식 미리 보기(채운 예시 문장)
- AI로 양식 다듬기, 양식 읽기 tool
- 자리표시 이름 바꾸기(`{서명}` → `{도서명}`), 날짜 모양 바꾸기
- 외부 대출 기관 처리 바꾸기(다음 change `remove-loan-mode`에서 운영 방식을 없앤다)

## Decisions

### D1. 저장은 `libraries.overdue_notice_body` 칸 하나
- `String(300)`, nullable. NULL이면 기본 양식이다. 저장 계층 규칙은 `CHECK (overdue_notice_body IS NULL OR length(overdue_notice_body) BETWEEN 1 AND 300)`다(이름 `overdue_notice_body_length`).
- `libraries`는 기관 공통 테이블이지만 이 칸은 그 기관의 행에만 있어 `library_id` 분리 문제가 없다. service는 토큰의 기관 행만 읽고 쓴다.
- `GET /library`의 `LibraryRead`에는 넣지 않는다(키오스크도 읽음). 양식은 `/overdue-notice-template`으로만 오간다.
- 대안: 1행짜리 기관 데이터 테이블(`overdue_notice_settings`). 칸 하나에 테이블과 분리 테스트가 늘어 버렸다.

### D2. 기본 문장은 코드 상수
- `overdue_template.py`에 `DEFAULT_BODY = "{이름}님, {도서관}에서 빌린 『{서명}』의 반납 예정일({반납예정일})이 {연체일수}일 지났어요. 편하실 때 반납해 주세요."`를 둔다. 모듈을 불러올 때 `check_body(DEFAULT_BODY)`가 통과하는지는 테스트가 본다.
- DB에 기본 문장을 복사해 두지 않는다. 나중에 기본 문장을 고치면 양식을 바꾸지 않은 기관이 모두 따라간다.
- `PUT`으로 기본 문장과 똑같은 글을 저장해도 그대로 저장하고 `is_default`는 false다(칸이 NULL인지로만 정한다). 되돌리기는 [기본 양식으로]다.

### D3. API는 단수 경로 셋, 라우터 하나
- `api/overdue_notices.py`에 `template_router = APIRouter(prefix="/overdue-notice-template")`: `GET ""`, `PUT ""`(본문 `TemplateWrite{body}`), `DELETE ""`(204). 응답 스키마 `TemplateRead{body, is_default, default_body}`. 기존 `templates_router`와 8경로, `RejectRequest` 재수출을 지운다.
- service: `get_template(session, library_id) -> TemplateRead 값`, `save_template(session, library_id, data)`, `reset_template(session, library_id)`. 셋 다 `_library`(외부 대출 409)를 먼저 부른다. 저장은 기관 행을 `SELECT ... FOR UPDATE` 없이 바로 바꾼다(마지막 저장이 이김, 이력 없음).
- 쓰는 문장 `current_body(library) = library.overdue_notice_body or DEFAULT_BODY`를 목록과 GET이 같이 쓴다.

### D4. 자리표시 검사를 service로 옮기고 문구를 해요체로
- `TemplateWrite`는 `body: str = Field(min_length=1, max_length=300)`만 둔다(빈 값·길이는 스키마 422, 화면은 `maxlength`와 빈 값 확인으로 미리 막음).
- `check_body`는 `InvalidRequestError`(422, 문자열 `detail`)로 바꿔 service의 `save_template`에서 부른다. 문구: "쓸 수 없는 자리표시가 있어요: {전화번호}" / "꼭 들어가야 하는 자리표시가 없어요: {반납예정일}". 찾은 자리표시는 사용자가 쓴 중괄호 이름이라 개인정보가 아니다. 개인정보 형태 검사가 그다음이다(지금 순서와 같음).
- 화면은 문자열 `detail`을 그대로 알림 띠에 보인다(`shared/api.js` 그대로).

### D5. 연체 안내 목록은 늘 200, `template_id` → `is_default`
- `notice_list`는 `current_template` 대신 기관 행의 칸을 읽는다. `NoticeList{today, is_default, total, lines}`. `NO_TEMPLATE`을 지운다.
- `fill_message`와 날짜 모양(`isoformat()`)은 그대로다.

### D6. 마이그레이션: 칸 더하기 → 옮기기 → 테이블 지우기
- upgrade: `libraries.overdue_notice_body` 더하기 + CHECK → 기관마다 `status='confirmed'` 틀 중 `executed_at DESC, id DESC` 첫 행의 `body`를 칸에 `UPDATE`(`DISTINCT ON (library_id)`) → 인덱스·테이블 `overdue_notice_templates` 지우기. 승인 대기·초안·반려 틀은 버린다(승인 전 문장이라 쓰이지 않던 것).
- downgrade: 테이블·제약·인덱스를 지금 모양 그대로 다시 만들고, 칸에 값이 있는 기관마다 `status='confirmed'`, `approved_at = executed_at = now()`인 행 하나를 넣은 뒤 칸을 지운다. 되돌린 뒤 다시 적용할 수 있어야 한다(`database-schema` 시나리오).
- 승인 상태 칸(`approval_status`)은 DB 타입이 아니라 테이블마다의 VARCHAR + CHECK라 테이블과 함께 지워진다. 큐레이션·구매 요청서에는 영향이 없다.
- 개발 DB(`chaekbang`)에는 적용하지 않는다. 테스트 DB에서만 확인하고, 개발 DB는 사용자가 백업 뒤 직접 적용한다(메모리 규칙: 백업 후 `&&`로).

### D7. 운영 에이전트 v7
- `admin_agent.py`: `DRAFT_OVERDUE_NOTICE`를 프로필에서 빼고 `overdue_tools.py`에서 지운다(`DraftOverdueNoticeInput`, `_draft`, `_write`, `present_draft`). `list_overdue_loans`는 남기고 결과의 `has_template`과 설명의 그 문장을 지운다.
- 자체 대출 프롬프트의 "연체 안내" 묶음: 연체된 책 질문은 그대로. "연체 안내문 만들어 줘"면 tool을 부르지 않고 "연체 안내 양식은 기본 양식이 있어 [오늘의 연체]에 회원별 안내 문장이 바로 나와요. 문장은 [도서관 안내] 탭의 연체 안내 양식에서 고칠 수 있어요."처럼 답하고 `unsupported`는 null이다. 회원 이름을 말해도 답에 되풀이하지 않는다. 원칙의 화면 말 목록에 [도서관 안내]를 더하고, 승인 요청 문장의 "연체 안내 양식"을 뺀다. 외부 대출 문구의 "연체 안내 양식도 [오늘의 연체]도 없다"는 그대로 둔다.
- `PROFILE_VERSION = "v7"`.
- `DraftLink.draft`의 값에서 `template`을 뺀다(`schemas/admin_results.py`).
- 대안: 양식 읽기 tool을 새로 만들어 지금 문장을 알려 주기. 사용자 결정으로 만들지 않는다.

### D8. 평가
- `scenarios.py`: `overdue-notice`(질문 "평가회원1님한테 보낼 연체 안내문 만들어 줘", 기대 호출 없음, `must_say=("[도서관 안내]",)`, `absent=MEMBER_MARKS`, 추적 "안내문 요청"·"이름을 말한 안내문 요청" 둘)로 합치고 `overdue-notice-name`과 `NOTICE` 상수, `Scenario.notice`를 지운다.
- `score.py`: `notice_notes`와 `TurnRecord.templates`를 지운다. "기대하지 않은 초안"은 큐레이션·요청서만 본다.
- `runner.py`: `_templates`와 `OverdueNoticeTemplate` import를 지운다.
- 운영 평가 전체 1회(LLM 호출)는 apply 끝에서 승인 받고 돌린다.

### D9. 관리자 화면
- 새 파일 `admin/overdue-template.js`를 새로 만든다(`guide.js`는 이미 길고, `closures.js`처럼 칸마다 파일 하나). `createOverdueTemplate(ui)` → `{ show() }`. `main.js`의 [도서관 안내] 진입에서 자체 대출이면 `show()`를 부른다.
- `index.html`: [도서관 안내] 패널 맨 아래에 `section#overdue-template`(hidden으로 시작): 제목 "연체 안내 양식", "기본 양식 사용 중" 배지 자리, `textarea maxlength="300"`, 자리표시 안내 한 줄, 글자 수 `n/300`, [기본 양식으로](보조 버튼)·[저장](채운 버튼), 알림 띠 자리.
- 확인창: "기본 양식으로 되돌릴까요? 지금 양식은 지워져요."(확인창 규칙: 첫 문장 "까요?"). 빈 입력 문구: "연체 안내 양식을 적어 주세요."
- `main.js`: `loadLibrary`에서 `group-templates` 대신 `overdue-template` 칸을 `internal`일 때 보인다. `enabledKinds()`는 늘 `["curations", "purchases"]`.
- 없앰: `approvals.js`의 `templates` 갈래, `index.html`의 `group-templates`, `today.js`의 `templateNote`와 `KIND_NAMES.templates`, `overdue.js`의 409 갈래(일반 실패만), `chat.js`의 `DRAFT_KINDS.template`, `shared/api.js`의 틀 경로 함수. `api.js`에 `overdueTemplate()`, `saveOverdueTemplate(body)`, `resetOverdueTemplate()`를 새로 만든다.
- `{서명}` 자리표시가 화면 글자에 나오므로 화면 용어 검사(`tests/platform/test_ui_copy.py`)에서 `{서명}`만 뺀다(스펙 delta "화면 용어").

## Risks / Trade-offs

- [승인 없이 회원에게 나갈 문장이 바뀜] → 이 시스템은 발송하지 않고 담당자가 [오늘의 연체]를 보고 직접 연락한다. 회원 값은 자리표시로만 들어가고 개인정보 형태 검사는 그대로다.
- [이력이 없어 잘못 고치면 이전 문장을 못 찾음] → [기본 양식으로]로 언제든 되돌릴 수 있다. 이력은 미룬다.
- [마이그레이션이 승인 대기 틀을 버림] → 확정되지 않아 쓰이지 않던 문장이다. 데모 DB에도 대기 틀은 지웠다(roadmap).
- [예전 API를 부르는 클라이언트] → 화면만 부른다. 같은 change에서 화면을 고친다.

## Migration Plan

1. 테스트 DB에서 upgrade → downgrade → upgrade를 확인한다(`tests/platform/test_database_schema.py`).
2. 개발 DB는 사용자가 백업 뒤 `uv run alembic upgrade head`로 적용한다. 되돌리기는 `downgrade -1`(확정 틀 하나로 돌아감).

## 미룰 일

- 채운 문안의 날짜가 `2026-11-06` 모양으로 나온다. "11월 6일"처럼 바꾸기는 다음에(문안 모양이라 스펙 시나리오도 같이 바뀐다).
- 양식 미리 보기(연체 한 건으로 채운 예시), 양식 이력.
- 자리표시 `{서명}` → `{도서명}`(roadmap의 기존 미룬 일).
- 운영 평가(admin v7, 2026-12-05) 34/37에서 이 change와 관계없이 틀린 셋: 어린이 큐레이션 두 시나리오가 3권이 나왔는데 "3권뿐"이라며 초안을 만들지 않음, `kids-science`가 분석으로 답하고도 `topic_count`를 표시. 프롬프트는 그대로 두고 다음 프롬프트 다듬기 때 본다.
