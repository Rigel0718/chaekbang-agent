# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 평가(LLM 호출)는 호출 수와 비용을 알리고 승인받은 뒤 돌린다. 사용자가 손으로 하는 단계(개발 DB 마이그레이션, 브라우저 확인)는 명령을 줄이지 않고 어느 창(내 PC의 WSL 터미널·저장소 폴더 `/home/pollux/chaekbang-agent`, 브라우저)에서 하는지 함께 준다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다. 테스트 docstring에 요구사항 이름을 적는다.

## 1. 작업 요청 모델과 마이그레이션

- [x] 1.1 `tests/library/test_admin_actions.py`에 "작업 요청의 상태"의 "정한 상태만"·"만료로 보임" 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 1.2 design D1대로 `app/library/models/`에 `AdminAction`(StrEnum 상태·종류, 복합 외래 키)을 두고 `app/models.py`에 등록, Alembic 리비전을 만든다. 확인: `uv run alembic upgrade head`·`downgrade -1`·`upgrade head`가 테스트 DB에서 되고, `tests/platform/`의 스키마 테스트("기관 데이터 테이블 구분", "기관 간 참조 금지")가 통과한다

## 2. 작업 요청 service

- [x] 2.1 `tests/library/test_admin_actions.py`에 "사본 상태 작업 제안"(6개), "작업 확인과 실행"(5개), "작업 취소"(2개), "한 번만 실행"(2개), "작업 요청의 상태"의 "회원 값 없음" 테스트를 쓴다. 겹침 테스트는 연결 두 개로 동시에 보낸다(승인 흐름 테스트와 같은 방식). 확인: 새 테스트가 실패한다
- [x] 2.2 `services/loans.py`에 커밋하지 않는 `close_open_loan`을 두고 `return_loan`이 쓰게 고친다(design D4). 확인: `tests/circulation/`의 대출·반납 테스트가 그대로 통과한다
- [x] 2.3 `app/library/services/admin_actions.py`에 제안·읽기·확인·취소를 design D2·D3대로 만든다. 확인: 2.1 전부 통과

## 3. 작업 요청 API

- [x] 3.1 `tests/library/test_admin_actions_api.py`에 "작업 요청 API"의 "읽기"·"만드는 경로 없음", "작업 요청의 권한과 기관 범위"의 "키오스크 토큰"·"다른 기관", 토큰 없음 401·운영자 토큰 401 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 3.2 `app/library/api/admin_actions.py`(얇은 라우터, 응답은 Pydantic 스키마)와 `app/main.py` 라우터 등록을 한다. 확인: 3.1 통과

## 4. 운영 에이전트 tool과 프롬프트

- [x] 4.1 `tests/library/test_action_tools.py`에 "사본 상태 제안 tool"(4개), "작업 결과 사건"(2개), "작업 tool의 회원 값"(카나리아, 가짜 LLM) 테스트를 쓰고, `tests/library/test_admin_agent.py`·`test_admin_results.py`의 "운영 에이전트 tool"(받는 tool, 실행 tool 없음, 버전 v8)과 "결과 사건의 모양"(작업 모양) 테스트를 고친다. 확인: 새·고친 테스트가 실패한다
- [x] 4.2 `schemas/admin_results.py`에 `ActionLink`를 더하고, `app/library/action_tools.py`에 `PROPOSE_HOLDING_STATUS`(design D5)를 만들어 `admin_agent.py` 프로필에 넣는다. `test_admin_results_privacy.py`의 "회원 값 없음"이 새 tool도 부르게 한다. 확인: 4.1과 `tests/library/test_admin_results_privacy.py` 통과
- [x] 4.3 design D6대로 시스템 프롬프트를 고치고 `PROFILE_VERSION`을 v8로 올린다. 확인: `tests/library/test_admin_agent.py` 통과, 프롬프트에 "[확인]"과 "답 아래 [승인]"이 있다

## 5. 화면 카드

- [x] 5.1 `tests/platform/test_web_ui.py`에 "작업 확인 카드"의 "확인 카드의 경로", "초안 승인 카드"의 "승인 카드의 경로" 테스트를 쓰고, "기존 API만 사용"의 경로 목록·메서드 표에 `/admin-actions` 셋을 더한다. 확인: 새 테스트가 실패한다
- [x] 5.2 `shared/api.js`에 작업 요청 함수 셋을 더하고, design D7대로 `admin/chat.js`의 결과 그리기에 초안 승인 카드와 작업 확인 카드를 넣으며 `admin.css`에 카드 모양을 더한다. [승인]의 확인 한 번은 [승인 목록]이 쓰는 것과 같은 방식으로 한다. 확인: 5.1과 `tests/platform/test_web_ui.py`·`tests/platform/test_ui_copy.py` 전체 통과
- [x] 5.3 브라우저 확인(사용자 또는 Claude가 개발 서버로): 훼손 처리 → [확인] → [도서 목록]에서 훼손, 큐레이션 초안 → [승인] → 승인 대기 수 감소, 구매 요청서 카드의 금액, [새 대화]로 카드 사라짐, 만료 카드(시각을 바꾼 테스트 데이터나 10분 대기). 확인: 스펙의 "(브라우저 확인)" 시나리오 다섯이 맞는다

## 6. 평가

- [x] 6.1 design D8대로 `evals/admin_agent/scenarios.py`에 시나리오 다섯("사본 상태 요청에 답함" 넷, "승인 요청 안내"의 "작업 확인 요청")과 채점(작업 요청이 `proposed`로 남음, 등록번호 그대로)을 더하고 README를 고친다. 확인: `uv run pytest tests/evals/`(평가 코드 테스트)가 통과하고, LLM 없는 마른 실행이 있으면 그것도 된다
- [x] 6.2 호출 수와 어림 비용을 알리고 승인받은 뒤 `uv run python -m evals.admin_agent`를 돌린다. 틀린 시나리오가 있으면 프롬프트를 다듬고 다시 돌리기 전에 다시 알린다. 확인: 결과 폴더의 `summary.md` 숫자를 보고하고, 기존 32개 결과가 지난 기준(28/32, 채점 오탐 포함)보다 나빠지지 않는다
  - 결과(2026-12-11): v8 전체 32/37(기존 32개는 30/32). 큐레이션 둘이 딱 3권에서 멈추고 삭제 요청이 제적을 제안함 → v9(딱 3권이어도 만든다, 어린이 문구도 같이, "지워 줘"는 제적 아님) 뒤 틀린 셋만 다시 돌려 3/3

## 7. 문서와 마무리

- [x] 7.1 `CLAUDE.md` 설계 원칙 3에 "확인 후 실행" 문장(design Risks의 문장)을 더하고, `app/library/README.md`에 작업 요청(제안은 tool만, 확인·취소는 REST, 만료 10분)을 적는다. 확인: 두 문서에 그 문장이 있다
- [x] 7.2 `uv run ruff check . && uv run ruff format --check .`와 `uv run pytest` 전체를 돌린다. 확인: 모두 통과(실패하면 결과를 그대로 알린다)

## Workflow follow-up

- 개발 DB 마이그레이션은 사용자가 한다(내 PC WSL 터미널, 저장소 폴더): 백업 뒤 `uv run alembic upgrade head`.
- archive 때 `docs/roadmap.md`에 상태, 확정된 기본값(작업 요청 10분 만료, 대출 중 분실은 반납 기록), 개선 사항(분실 대출 표시, 서명으로 사본 찾기)을 적는다.
