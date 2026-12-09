# operator

서비스 운영자의 읽기 전용 현황판이다. 어느 기관에도 속하지 않는 운영자 계정으로 로그인해 여러 기관의
상태를 집계로 본다. 쓰기(기관 만들기, 서지 고치기, 채움·임베딩 실행)는 `scripts/`가 맡는다.

## 맡는 일

- `operator_users`·`operator_sessions`: 운영자 계정과 로그인 세션. `library_id`가 없고 기관 테이블을
  가리키지 않는다. 계정은 `scripts/create_operator.py`로만 만든다.
- 현황 API 셋(`GET /operator/libraries`, `/catalog`, `/agents`)과 그 집계

## 구성

| 파일 | 내용 |
| --- | --- |
| `models.py` | `OperatorUser`, `OperatorSession` |
| `schemas.py` | 로그인 요청·응답, 내 정보, 현황 응답(`Period`, 기관·서지·에이전트) |
| `deps.py` | `current_operator`(운영자 세션 테이블만 봄, 직원 토큰은 401), `CurrentOperator`, `Session` |
| `services/auth.py` | `login`·`logout`, 계정 만들기 `create_operator`·`ensure_available`(운영자 스크립트만 부름) |
| `services/dashboard.py` | 집계: `period_window`, `library_overview`, `catalog_overview`, `agent_overview`, `estimate_cost`(수와 시각만 select) |
| `../web/public/operator/` | 화면(`/ui/operator/`): 위 API 여섯만 부르는 읽기 전용 표 |
| `api.py` | `POST /operator/auth/login`·`logout`, `GET /operator/auth/me`, `GET /operator/libraries`·`catalog`·`agents` |

운영자 계정은 `scripts/create_operator.py --login-id ops`로만 만든다(비밀번호는 실행 중 입력, 만드는 API 없음).
토큰 수명은 코드값 `operator_token_hours`(12)다.

## 규칙

- `app/features`를 import하지 않는다. 다른 패키지도 `app/operator`를 import하지 않는다(`main.py`와 모델
  모음 `app/models.py`만 예외). `tests/platform/test_package_layers.py`가 막는다.
- 기관 분리(원칙 2)의 유일한 예외다. 여러 기관을 가로질러 **집계만** 읽고, 회원 값(이름·번호)과 대화
  문장은 응답에 넣지 않는다.
- 운영자 토큰과 직원 토큰은 서로의 API에서 401이다. 인증은 직원 쪽 코드를 거치지 않는다.
- 운영자 로그인의 연속 실패 제한은 직원 로그인과 같은 규칙이고 `app/core/login_limit.py`의 운영자 기록을 따로 쓴다.
