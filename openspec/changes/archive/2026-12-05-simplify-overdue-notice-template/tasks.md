# Tasks

테스트를 먼저 고치고 코드를 고친다. 개발 DB(`chaekbang`)는 건드리지 않는다. LLM 호출은 5.4 한 번(승인 먼저). 묶음마다 끝에서 멈추고 알린다. 다만 1~3 묶음은 모델·service·tool·프로필이 import로 이어져 있어(테스트 conftest가 `app.main`을 불러옴) 1.4·2.6에서는 멈추지 않고 3.4에서 한 번 멈춘다(apply 때 확인).

## 1. DB: 양식 칸과 옮기기 마이그레이션

- [x] 1.1 `tests/platform/test_database_schema.py`를 먼저 고친다: 테이블 29개(`overdue_notice_templates` 없음), "안내문 틀의 저장 계층 규칙"(칸의 빈 문자열·301자 거부, NULL 받음), "확정 틀을 양식으로 옮김", "양식 마이그레이션 되돌리기"(docstring `[database-schema] 요구사항 / 시나리오`). 확인: 새 검사가 실패 상태로 모인다
- [x] 1.2 `app/library/models/library.py`의 `Library`에 `overdue_notice_body`(String(300), nullable)와 CHECK `overdue_notice_body_length`를 더한다. `app/library/models/overdue_notice.py`를 지우고 `app/models.py`(모델 등록, `TENANT_TABLES`)에서 뺀다. `BODY_LIMIT`은 `overdue_template.py`로 옮긴다
- [x] 1.3 마이그레이션을 새로 만든다(design D6: 칸 더하기 → 기관마다 마지막 확정 틀 문장 옮기기 → 테이블 지우기, downgrade는 확정 틀 한 행으로 되돌림). 확인: 1.1 통과, 테스트 DB에서 upgrade → downgrade → upgrade
- [x] 1.4 `uv run pytest tests/platform/test_database_schema.py`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 2. 서버: 양식 API와 연체 안내 목록

- [x] 2.1 `tests/library/test_overdue_notices.py`를 먼저 고친다(`library/overdue-notices` delta의 시나리오마다 하나 이상): 기본 양식(GET, 규칙 지킴), 양식 내용(정상 PUT, 모르는 자리표시·필수 빠짐은 해요체 문자열 `detail` 422, 길이·빈 값 422), 개인정보 거부(전화번호·회원번호), 양식 API(바꾼 뒤 읽기, DELETE 204 두 경우, 예전 경로 없음), 목록(바꾼 양식으로 채움, 기본 양식으로 채움·`is_default`, 저장 뒤 바로 쓰임, 반납·기한 안, 전화번호 없음, 순서), 저장 없음·틀 없음 200·연체 없음, 권한(키오스크 403 목록·양식, 401, `GET /library`에 양식 없음), 기관 분리(다른 기관 양식, 되돌리기는 내 기관만, 다른 기관 연체), 외부 대출 409(저장·읽기·목록). 확인: 새 검사가 실패 상태로 모인다
- [x] 2.2 `app/library/overdue_template.py`: `DEFAULT_BODY`(design D2), `BODY_LIMIT`, `check_body`가 `InvalidRequestError`와 해요체 문구를 내게 바꾼다(design D4)
- [x] 2.3 `app/library/schemas/overdue_notice.py`: `TemplateWrite{body}`(길이만), `TemplateRead{body, is_default, default_body}`, `NoticeList{today, is_default, total, lines}`, `OverdueLoanList`에서 `has_template`을 뺀다. `RejectRequest` 재수출을 지운다
- [x] 2.4 `app/library/services/overdue_notices.py`: 틀 함수(`get_template`~`current_template`, `_reload`)를 지우고 `get_template`·`save_template`·`reset_template`·`current_body`를 새로 만든다(design D3). `notice_list`는 늘 계산하고 `NO_TEMPLATE`을 지운다(design D5). 모듈 설명을 고친다
- [x] 2.5 `app/library/api/overdue_notices.py`: `templates_router` 8경로를 지우고 `template_router`(`GET`·`PUT`·`DELETE /overdue-notice-template`)를 새로 만든다. `app/main.py`의 라우터 등록을 바꾼다. 확인: 2.1 통과
- [x] 2.6 `uv run pytest tests/library`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 3. 운영 에이전트 v7

- [x] 3.1 `tests/library/test_overdue_tools.py`와 `tests/library/test_admin_agent.py`를 먼저 고친다(`agent/admin` delta): 운영 방식별 tool(두 방식, 양식 tool 없음), 연체 목록 tool(결과 필드에 `has_template` 없음, 잘린 목록, 틀 없는 기관), 카나리아 회원(연체 목록 tool만), 초안 결과 사건(종류 `curation`·`purchase`뿐, 안내문 틀 초안 시나리오), 답 말투(v7, 프롬프트 규칙, [도서관 안내] 안내 규칙과 `draft_overdue_notice` 없음), 초안 안내는 프롬프트에만(큐레이션·구매 요청서 `note`). 확인: 새 검사가 실패 상태로 모인다
- [x] 3.2 `app/library/overdue_tools.py`에서 `draft_overdue_notice`와 그 부품을 지우고 `list_overdue_loans`의 `has_template`과 설명을 고친다. `app/library/schemas/admin_results.py`의 초안 종류에서 `template`을 뺀다
- [x] 3.3 `app/library/admin_agent.py`: 프로필에서 양식 tool을 빼고 자체 대출 프롬프트의 연체 안내 규칙·화면 말·승인 요청 문장을 design D7대로 고친다. `PROFILE_VERSION = "v7"`과 버전 주석, 모듈 설명을 고친다. 확인: 3.1 통과
- [x] 3.4 `uv run pytest tests/library`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 4. 관리자 화면

- [x] 4.1 `tests/platform/test_web_ui.py`와 `tests/platform/test_ui_copy.py`를 먼저 고치거나 더한다(`platform/web-ui` delta): 기존 API만 사용(경로 목록·메서드에 `/overdue-notice-template` `GET`·`PUT`·`DELETE`, 틀 경로 없음), 탭과 운영 방식(양식 칸 hidden 시작, `internal`일 때만), 승인 목록(양식 묶음 없음), 회원 값([오늘]이 오늘의 연체 목록을 부르지 않음), 초안 보기(종류 둘), 화면 용어(`{서명}`만 예외), 실패 안내(양식 없음 문구 없음), [오늘] 할 일(연체 목록·양식 안 부름), 연체 안내 양식 고치기(읽는 필드, 상한 300), 저장과 되돌리기(빈 값 확인이 보내기 전에, 확인창 "까요?"). 확인: 새 검사가 실패 상태로 모인다
- [x] 4.2 `admin/overdue-template.js`를 새로 만들고 `admin/index.html`의 [도서관 안내] 맨 아래에 "연체 안내 양식" 칸을 새로 만든다(design D9). `shared/api.js`에 양식 함수 셋을 더하고 틀 경로 함수를 지운다
- [x] 4.3 `admin/main.js`(양식 칸 보이기, `enabledKinds` 둘, [도서관 안내] 진입에서 `show()`), `admin/approvals.js`·`index.html`(`templates` 묶음 지움), `admin/today.js`(`templateNote`·`KIND_NAMES.templates` 지움), `admin/overdue.js`(409 갈래 지움), `admin/chat.js`(`DRAFT_KINDS.template` 지움)를 고친다. 필요하면 `admin/admin.css`에 칸 배치(공통 토큰만)를 더한다. 확인: 4.1 통과
- [x] 4.4 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 5. 평가

- [x] 5.1 `tests/evals/test_admin_agent_eval.py`를 먼저 고친다(`platform/admin-agent-evals` delta): 되돌림(틀 테이블 대신 양식 칸 확인), 연체 안내 시나리오(`overdue-notice`·`overdue-notice-external`뿐), 기대하지 않은 초안(큐레이션·요청서), 회원 이름이 든 틀(답의 `평가회원1`), 연체 안내문 요청의 답("[도서관 안내]" 없음). 틀 초안 관련 검사를 지운다. 확인: 새 검사가 실패 상태로 모인다
- [x] 5.2 `evals/admin_agent/scenarios.py`·`score.py`·`runner.py`를 design D8대로 고친다. `evals/admin_agent/README.md`의 시나리오 수와 지표 설명을 고친다. 확인: 5.1 통과
- [x] 5.3 `uv run pytest`(전체)와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다
- [x] 5.4 사용자 승인을 받은 뒤 `uv run python -m evals.admin_agent`를 한 번 돌리고 결과(연체 안내 시나리오, 말투, 전체 지표)를 알린다. 실패가 있으면 프롬프트를 고칠지 먼저 묻는다

## 6. 원칙과 문서

- [x] 6.1 `CLAUDE.md`: 원칙 3의 확정 작업에서 연체 안내문 틀을 빼고("큐레이션 게시, 구매 요청서 확정"), 연체 안내 문장(틀 승인·목록 계산)을 "연체 안내 양식은 승인 없이 기본 양식을 쓰고 [도서관 안내]에서 고친다"로 바꾼다. 프로젝트 개요의 관리자 화면 줄에서 연체 안내 초안을 뺀다
- [x] 6.2 `docs/design.md`(tool 표의 `draft_overdue_notice` 줄, "연체 안내는 틀에만 승인" 문단, 테이블 표의 `overdue_notice_templates` → `libraries` 칸), `docs/glossary.md`("연체 안내문 틀 / 연체 안내 목록" → 연체 안내 양식·기본 양식)를 고친다
- [x] 6.3 `app/library/README.md`(승인 흐름 줄, 모델 표, `overdue_tools.py`·연체 안내 파일 표, "연체 안내" 절, 운영 에이전트 v7, 새 종류 더하기 예), `app/web/README.md`(관리자 화면 파일 표에 `overdue-template.js`, 승인 목록 종류, [오늘] 할 일, 경로 목록)를 고친다
- [x] 6.4 `openspec validate simplify-overdue-notice-template --strict`와 `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 바뀐 것을 요약하고 멈춘다. 브라우저 확인 시나리오(테스트 DB나 사용자 확인)는 목록으로 알린다
- [x] 6.5 (archive 때) `library/overdue-notices` 본 스펙의 Purpose를 승인 없는 양식으로 고치고, `docs/roadmap.md`의 상태·확정된 기본값(연체 안내 줄)·미룰 일(날짜 모양)을 고친다
