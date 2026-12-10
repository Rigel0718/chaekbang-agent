# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 평가(LLM 호출)는 호출 수와 비용을 알리고 승인받은 뒤 돌린다. 사용자가 손으로 하는 단계(개발 DB 마이그레이션, 브라우저 확인)는 명령을 줄이지 않고 어느 창(내 PC의 WSL 터미널·저장소 폴더 `/home/pollux/chaekbang-agent`, 브라우저)에서 하는지 함께 준다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다. 테스트 docstring에 요구사항 이름을 적는다.

## 1. 모델과 마이그레이션

- [x] 1.1 `tests/platform/test_database_schema.py`에 "마이그레이션으로 스키마 생성"의 새 시나리오 셋(저장 계층 규칙, 회원 칸 없음, 기존 회원의 수신 거부)과 "기관 간 참조 금지"의 "다른 기관 대출로 연체 문자 직접 저장"을 쓰고 테이블 수를 34로 고친다. 확인: 새·고친 테스트가 실패한다
- [x] 1.2 design D2대로 `app/library/models/overdue_message.py`(묶음·건별, StrEnum 상태·까닭), `Member.message_opt_out`, `loans`의 `uq_loans_library_id_id`를 두고 `app/models.py`(`TENANT_TABLES`)에 등록한 뒤 Alembic 리비전을 만든다. 확인: 테스트 DB에서 `upgrade head`·`downgrade -1`·`upgrade head`가 되고 `tests/platform/test_database_schema.py` 전체가 통과한다

## 2. 회원의 문자 수신 거부

- [x] 2.1 `tests/circulation/test_members_api.py`에 "문자 수신 거부"의 처음 값, 켜기(회원 API 부분), null, 다른 기관 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 2.2 회원 스키마(`MemberRead`, `MemberUpdate`와 `NOT_NULL_FIELDS`)와 service에 `message_opt_out`을 더한다. 확인: 2.1과 `tests/circulation/` 전체가 통과하고, 회원 로그인 응답에는 이 값이 없다

## 3. 발송기 접점과 묶음 만들기

- [x] 3.1 `tests/library/test_overdue_messages.py`를 만들어 "연체 문자 묶음 만들기", "문자에서 빼는 대출", "최근에 보낸 대출", "진행 중인 묶음은 하나"(동시 만들기는 연결 두 개로), "지난 날의 멈춘 묶음", "연습용 발송기" 테스트를 쓴다. 답을 정할 수 있는 시험용 발송기는 테스트 쪽에 둔다. 확인: 새 테스트가 실패한다
- [x] 3.2 `app/library/messaging.py`(design D6)를 만든다. 확인: "연습용 발송기" 테스트가 통과하고 제품 코드에 특정 번호로 실패하는 규칙이 없다
- [x] 3.3 `app/library/services/overdue_messages.py`에 `create_batch`를, 연체 안내 목록과 함께 쓰는 `exclusion_of`를 `services/overdue_exclusion.py`에 design D3·D5대로 만든다. 연체 대출은 `services/overdue_notices.overdue_loans`를 함께 쓰고 수신 거부 값을 더한다. 확인: 3.1 가운데 보내기가 필요 없는 테스트가 통과한다

## 4. 승인과 보내기

- [x] 4.1 같은 테스트 파일에 "묶음은 그날만 승인", "승인 뒤 한 건씩 보내기", "보내기 직전 확인", "한 건은 한 번만"(연결 두 개로 동시에), "발송기 장애에서 멈춤", "이어서 보내기" 테스트와 `library/approval-flow`의 "밖으로 보내는 종류의 실행 실패" 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 4.2 같은 service에 `approve_batch`, `resume_batch`, `_deliver`를 design D1·D4·D5대로 만든다. 승인은 커밋한 뒤 보내고, 건마다 조건부로 잡는다. 확인: 3.1과 4.1 전부 통과
- [x] 4.3 "발송 기록의 개인정보" 테스트 둘(카나리아는 성공·거절·장애·알 수 없는 오류를 모두 거치고 `caplog`까지 본다, 회원 지우기)을 쓰고 통과시킨다. 확인: 두 테스트 통과
- [x] 4.4 `app/library/README.md`에 "연체 문자" 절(대상, 승인 먼저 커밋, 건별 상태 표, 이어서 보내기, 회원 값 없음)과 승인 흐름 절의 예외를 적는다. 확인: 두 절에 "승인을 먼저 저장한 뒤 보낸다"가 있다

## 5. API와 연체 안내 목록

- [x] 5.1 `tests/library/test_overdue_messages_api.py`에 "연체 문자 API"(응답 필드, 지난 묶음, 최근 묶음), "연체 문자의 권한과 기관 범위"(키오스크 403, 토큰 없음·운영자 401, 다른 기관 404, 다른 기관의 연체), `library/approval-flow`의 "연체 문자 묶음에는 반려 없음" 테스트를 쓰고, `tests/library/test_overdue_notices.py`에 "빠지는 까닭", "보낸 뒤의 줄" 테스트를 더한다. 확인: 새 테스트가 실패한다
- [x] 5.2 스키마(`app/library/schemas/overdue_message.py`), 얇은 라우터(`app/library/api/overdue_messages.py`), `app/main.py` 등록을 하고 `NoticeLine`에 `exclusion`·`last_message`를 더한다(design D7). 확인: 5.1과 `tests/library/test_overdue_notices.py` 전체 통과

## 6. 운영 에이전트 tool과 프롬프트

- [x] 6.1 `tests/library/test_overdue_tools.py`에 "연체 문자 묶음 tool"(3개), "연체 문자 결과 사건"(2개), "연체 문자 tool의 회원 값"(가짜 LLM 카나리아) 테스트를 쓰고, `test_admin_agent.py`·`test_admin_results.py`·`test_admin_results_privacy.py`의 tool 목록, 보내는 tool 없음, 버전 v10, 작업 종류를 고친다. 확인: 새·고친 테스트가 실패한다
- [x] 6.2 `overdue_tools.py`에 `prepare_overdue_messages`를, `schemas/admin_results.py`의 작업 종류에 `overdue_messages`를 더하고 프로필에 넣는다(design D8). 확인: 6.1의 tool·결과·카나리아 테스트 통과
- [x] 6.3 프롬프트의 "연체 안내" 절을 design D8대로 고치고 `PROFILE_VERSION`을 v10으로 올린다. 확인: `tests/library/test_admin_agent.py` 통과, 프롬프트에 "이 시스템은 문자를 보내지 않아"가 없다

## 7. 화면

- [x] 7.1 `tests/platform/test_web_ui.py`에 "연체 문자 카드"의 경로, "[오늘의 연체]의 문자 보내기"의 만들기와 승인 나누기, "연체 줄의 문자 표시"의 값마다 말, "연습용 문자 안내"의 문구 테스트를 쓰고, "기존 API만 사용"의 경로·메서드 표와 "회원 화면"의 보내는 값을 고친다. 확인: 새·고친 테스트가 실패한다
- [x] 7.2 `shared/api.js`에 연체 문자 함수를 더하고 design D9대로 카드와 작은 창이 함께 쓰는 그리기 함수, `chat.js`의 작업 갈래, `overdue.js`의 [문자 보내기]·줄 표시, `admin.css`를 만든다. 확인: 7.1과 `tests/platform/test_ui_copy.py` 통과
- [x] 7.3 `members.js`에 "문자 수신 거부" 배지와 체크 칸을 더한다. 확인: 회원 화면 테스트 통과
- [x] 7.4 브라우저 확인: web-ui delta에 새로 더한 "(브라우저 확인)" 시나리오 일곱을 확인용 DB로 본다. [이어서 보내기]는 확인용 DB에 멈춘 묶음 행을 만들어 본다. 확인: 일곱 시나리오와 [이어서 보내기]가 맞고 결과를 이 태스크 아래에 적는다
  - 2026-12-11, 새로 만든 확인용 DB(시드 두 기관, 확인 뒤 지움)와 headless Chromium(1280×900), 가짜 LLM. 일곱 시나리오 모두 맞음: 대화에서 승인(보냄 2건), 대신한 묶음의 카드(서버 문구만, 버튼 없음), 창을 닫음(묶음은 `pending_approval` 그대로), 창에서 승인(보냄 3건), 번호 없는 회원, 승인한 뒤의 안내, 문자 수신 거부 켜기
  - [이어서 보내기]: 묶음을 `approved`, 두 건을 `queued`로 바꿔 놓고 확인. "보냄 1건 · 남음 2건" → 누른 뒤 "보냄 3건", 묶음 `confirmed`. 화면 오류 없음

## 8. 평가

- [x] 8.1 `tests/evals/test_admin_agent_eval.py`에 "연체 문자 시나리오"의 넷(번호가 있는 연체 회원, 기대하지 않은 묶음, 답에 든 전화번호, 되돌림)을 쓴다. 확인: 새 테스트가 실패한다
- [x] 8.2 design D10대로 평가 기관의 연체 회원 번호, 시나리오 넷, 채점을 더하고 `evals/admin_agent/README.md`의 시나리오 수(41)와 묶음 설명을 고친다. 확인: `uv run pytest tests/evals/` 통과
- [x] 8.3 호출 수와 어림 비용을 알리고 승인받은 뒤 `uv run python -m evals.admin_agent`를 돌린다. 프롬프트를 고쳐 다시 돌릴 때도 먼저 알린다. 확인: `summary.md` 숫자를 보고하고, 새 시나리오 넷이 맞으며 기존 37개가 지난 전체 실행(v8, 32/37)보다 나빠지지 않는다
  - 2026-12-11 `20261211-054533-gpt-6-luna`(admin v10): 모두 맞음 38/41, tool 선택 40, 숫자 충실도 40, 못 하는 분석 40, 초안 충실도 41, 말투 41. 입력 536,562·출력 4,899토큰(약 $0.056). 새 시나리오 넷 모두 맞음. 기존 37개는 34/37(v8 32/37)
  - 틀린 셋: `by-audience`·`kids-science`(v8에서도 같은 까닭으로 틀림), `by-field`(이번에 새로 틀림, 답에 문학 16권이 없음). 프롬프트는 고치지 않았다

## 9. 원칙 문서와 전체 확인

- [x] 9.1 `CLAUDE.md` 설계 원칙 3에 "밖으로 보내는 일은 승인을 먼저 저장한 뒤 코드가 한 건씩 보낸다"를 더하고, `docs/glossary.md`에 연체 문자 묶음·연습용 발송기·문자 수신 거부를, `docs/design.md`의 tool 표·연체 안내 문단·테이블 표에 이 변경을 적는다. 확인: 세 문서에 새 말이 있고 "실제 발송은 하지 않는다" 같은 옛 문장이 이 변경과 어긋나지 않는다
- [x] 9.2 `uv run ruff check . && uv run ruff format --check .`와 `uv run pytest` 전체, `openspec validate add-overdue-message-send --strict`를 돌린다. 확인: 모두 통과(실패하면 결과를 그대로 알린다)

## Workflow follow-up

- 개발 DB 마이그레이션은 사용자가 한다(내 PC WSL 터미널, 저장소 폴더): 백업 뒤 `uv run alembic upgrade head`. 그때 채운 명령 전체를 준다.
- archive 때 `openspec/specs/library/overdue-notices/spec.md`의 Purpose에서 "실제 발송은 하지 않는다"를, `openspec/specs/circulation/members/spec.md`의 Purpose에서 보관하는 값을 지금에 맞게 고친다.
- archive 때 `docs/roadmap.md`에 상태, 확정된 기본값(한 묶음 승인, 그날만, 7일, 자동 재시도 없음, 기록에 회원 값 없음), 진짜 업체 전에 할 일(회원별로 묶은 문안, 수신 동의와 야간 규정 확인, 발신번호 등록, 묶음의 발송기와 지금 발송기가 다르면 승인 거부(연습용으로 만든 묶음이 실제로 나가지 않게), 도착 확인, 백그라운드 실행)을 적는다.
