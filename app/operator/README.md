# operator

서비스 운영자의 현황판이다. 기관 데이터는 읽기만 하고, 바꿀 수 있는 것은 전국 인기 순위 갱신 하나다. 어느 기관에도 속하지 않는 운영자 계정으로 로그인해 여러 기관의
상태를 집계로 본다. 쓰기(기관 만들기, 서지 고치기, 채움·임베딩 실행)는 `scripts/`가 맡는다.

## 맡는 일

- `operator_users`·`operator_sessions`: 운영자 계정과 로그인 세션. `library_id`가 없고 기관 테이블을
  가리키지 않는다. 계정은 `scripts/create_operator.py`로만 만든다.
- 전국 인기 순위 갱신(`POST /operator/popular-books/refresh`): 하루 한 번, 정보나루 2회. 실제 갱신은
  `app/central/popular_loans.py`가 한다
- 현황 API 셋(`GET /operator/libraries`, `/catalog`, `/agents`)과 그 집계

## 구성

| 파일 | 내용 |
| --- | --- |
| `models.py` | `OperatorUser`, `OperatorSession` |
| `schemas.py` | 로그인 요청·응답, 내 정보, 현황 응답(`Period`, 기관·서지·에이전트) |
| `deps.py` | `current_operator`(운영자 세션 테이블만 봄, 직원 토큰은 401), `CurrentOperator`, `Session`, 정보나루 연결 `Data4Library`(키가 없으면 None) |
| `services/auth.py` | `login`·`logout`, 계정 만들기 `create_operator`·`ensure_available`(운영자 스크립트만 부름) |
| `services/dashboard.py` | 집계: `period_window`, `library_overview`, `catalog_overview`, `agent_overview`, `estimate_cost`(수와 시각만 select) |
| `services/popular_books.py` | 전국 인기 순위의 상태와 갱신(하루 한 번, 이유마다의 문구) |
| `../web/public/operator/` | 화면(`/ui/operator/`): 위 API 일곱만 부르는 표와 갱신 버튼 하나 |
| `api.py` | `POST /operator/auth/login`·`logout`, `GET /operator/auth/me`, `GET /operator/libraries`·`catalog`·`agents`, `POST /operator/popular-books/refresh` |

운영자 계정은 `scripts/create_operator.py --login-id ops`로만 만든다(비밀번호는 실행 중 입력, 만드는 API 없음).
토큰 수명은 코드값 `operator_token_hours`(12)다.

## 규칙

- GET이 아닌 경로는 로그인, 로그아웃, 전국 인기 순위 갱신 셋뿐이다(테스트가 막는다). 순위 목록은 내지 않고
  권수와 받은 날짜만 낸다.
- `app/features`를 import하지 않는다. 다른 패키지도 `app/operator`를 import하지 않는다(`main.py`와 모델
  모음 `app/models.py`만 예외). `tests/platform/test_package_layers.py`가 막는다.
- 기관 분리(원칙 2)의 유일한 예외다. 여러 기관을 가로질러 **집계만** 읽고, 회원 값(이름·번호)과 대화
  문장은 응답에 넣지 않는다.
- 운영자 토큰과 직원 토큰은 서로의 API에서 401이다. 인증은 직원 쪽 코드를 거치지 않는다.
- 운영자 로그인의 연속 실패 제한은 직원 로그인과 같은 규칙이고 `app/core/login_limit.py`의 운영자 기록을 따로 쓴다.
