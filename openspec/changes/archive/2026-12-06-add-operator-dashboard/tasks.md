# Tasks

테스트를 먼저 쓰고 코드를 쓴다. 테스트 docstring은 `[operator-auth]`·`[operator-dashboard]`·`[database-schema]`·`[web-ui]` + `요구사항 / 시나리오`다. 마이그레이션은 테스트 DB에만 적용하고 개발 DB(`chaekbang`)는 건드리지 않는다. LLM·외부 API 호출은 없다. 묶음마다 끝에서 멈추고 알린다.

## 1. 테이블과 층

- [x] 1.1 `tests/platform/test_database_schema.py`를 먼저 고친다(`platform/database-schema` delta): 테이블 31개(`ALL_TABLES`에 둘 더함), 세 묶음 구분(`OPERATOR_TABLES`, 겹침 없음·합이 전부), 운영자 테이블에 `library_id`·기관 FK 없음, 운영자 테이블 제약(아이디 겹침·없는 계정 세션 거부). `tests/platform/test_package_layers.py`의 `FORBIDDEN`에 `operator` 줄과 다른 층의 `app.operator` 금지를 더한다(design D3). 확인: 새 검사가 실패 상태로 모인다
  - 2026-12-06: `test_database_schema.py`(31개·세 묶음·운영자 테이블 제약)와 `test_package_layers.py`(`operator` 줄)를 먼저 고쳐 실패를 확인함
- [x] 1.2 새로 만든다: `app/operator/__init__.py`, `models.py`(`OperatorUser`, `OperatorSession`, design D1), `README.md`·`CLAUDE.md`(`@README.md`). `app/models.py`에 모델 등록과 `OPERATOR_TABLES`를 더하고, 마이그레이션 하나를 새로 만든다(upgrade·downgrade). 테스트 DB에 적용한다. 확인: 1.1 통과, `uv run alembic downgrade -1 && uv run alembic upgrade head`가 테스트 DB에서 된다
  - 2026-12-06: 모델·`OPERATOR_TABLES`·마이그레이션 `c4f81a2d7e55`·README/CLAUDE.md. 테스트 DB가 downgrade base → upgrade head로 확인됨
- [x] 1.3 `uv run pytest tests/platform/test_database_schema.py tests/platform/test_package_layers.py`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다
  - 2026-12-06: 두 파일 70 통과, 전체 pytest 2472 통과·7 스킵, ruff 통과, validate 통과

## 2. 운영자 인증과 스크립트

- [x] 2.1 `tests/operator/test_operator_auth.py`를 새로 만든다(`platform/operator-auth` 시나리오마다 하나 이상): 원문 미저장, 교차 로그인 둘, 정상 로그인(12시간), 실패 사유 같은 문구, 내 정보, 로그아웃·만료·사용 중지 토큰 401, 직원 토큰(관리자·키오스크)으로 운영자 API 401, 운영자 토큰으로 `GET /library`·`GET /holdings` 401, OpenAPI에 계정 쓰기 경로 없음. `tests/operator/test_create_operator.py`를 새로 만든다(새 계정, 겹침, 짧은·다른 비밀번호, `getpass`는 가짜로). 확인: 새 검사가 실패 상태로 모인다
  - 2026-12-06: `tests/operator/`(helpers·test_operator_auth·test_create_operator)를 먼저 써 import 실패를 확인함. 직원 토큰 401 검사는 지금 있는 `/operator/auth/me`로 하고, `GET /operator/libraries`는 3.1에서 `OPERATOR_GET_PATHS`에 더한다
- [x] 2.2 `app/core/config.py`에 코드값 `operator_token_hours = 12`를 더한다(`ENV_FIELDS` 아님). 새로 만든다: `app/operator/services/auth.py`(`login`·`logout`·`me`, design D2), `deps.py`(`current_operator`, `CurrentOperator`), `schemas.py`(로그인 요청·응답, 내 정보), `api.py`의 auth 라우터. `app/main.py`에 라우터를 등록한다. 확인: 2.1의 API 검사 통과
  - 2026-12-06: `operator_token_hours`(코드값)·`services/auth.py`·`deps.py`·`schemas.py`·`api.py`, `main.py` 등록. 운영자 테스트 20개 통과
- [x] 2.3 새로 만든다: `scripts/create_operator.py`(`--login-id`, `getpass` 두 번, 8자, 겹침이면 1로 끝남, design D7). 서비스 함수(`create_operator`)는 `app/operator/services/auth.py`에 둔다. 확인: 2.1의 스크립트 검사 통과
  - 2026-12-06: `scripts/create_operator.py`(`create_library.py`와 같은 꼴). 서비스 함수는 `services/auth.py`
- [x] 2.4 `uv run pytest tests/operator tests/library/test_auth*.py`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다
  - 2026-12-06: 전체 pytest 2493 통과·7 스킵, ruff·validate 통과

## 3. 현황 API

- [x] 3.1 `tests/operator/test_dashboard_*.py`를 새로 만든다(`platform/operator-dashboard` 시나리오마다 하나 이상, 기관 둘 이상, `clock`을 고정): 회원 값 없음·읽기만 함·쓰기 경로 없음, 기본 기간·경계·422, 기관 현황(두 기관, 직원 계정 수, 기간 밖 대출), 서지 현황(채움 상태별, 공식 서지 벡터, 기관 도서 벡터), 에이전트 현황(상태별·실패율, 기관별, 비용 `0.114`, 가격표에 없는 모델, 지연, 오류 단계, 못 하는 분석, 추천 노출). 확인: 새 검사가 실패 상태로 모인다
  - 2026-12-06: `tests/operator/test_dashboard_*.py` 다섯 파일(개인정보·기관·서지·에이전트)을 먼저 써 404 실패를 확인함. 스펙 다듬음: 기관 도서 벡터는 '추천 가능한 연결 안 된 책'만 센다(delta 먼저 고침)
- [x] 3.2 새로 만든다: `app/operator/services/dashboard.py`(`period_window`, `library_overview`, `catalog_overview`, `agent_overview`, `estimate_cost`, design D4)와 `schemas.py`의 응답 스키마(design D5). `api.py`에 GET 셋을 더한다. 확인: 3.1 통과
  - 2026-12-06: `services/dashboard.py`·응답 스키마·GET 셋. 운영자 테스트 49개 통과
- [x] 3.3 `uv run pytest tests/operator`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다
  - 2026-12-06: 전체 pytest 2522 통과·7 스킵, ruff·validate 통과

## 4. 운영자 화면

- [x] 4.1 `tests/platform/test_web_ui.py`에 `platform/web-ui` delta의 시나리오 검사를 더한다: 화면 HTML 200, 참조 파일 200, 토큰 키(공통 도우미의 운영자 갈래, 운영자 스크립트에 직원 키·`localStorage`·`/ui/login/` 없음), 부르는 API 여섯·OpenAPI에 있음, 버튼 넷뿐, 401 갈래, 돌릴 명령 안내, 빈 값과 단위(`–`·`$`·`%`·초). 필요하면 `test_ui_copy.py`의 화면 목록에 운영자 화면을 더한다. 확인: 새 검사가 실패 상태로 모인다
  - 2026-12-06: `test_web_ui.py`에 운영자 화면 검사(토큰 키·401·부르는 API 여섯·버튼 셋·기간·명령 안내·빈 값과 단위)를 먼저 더해 실패를 확인함. 화면 목록·허용 경로·토큰 키 검사에도 운영자를 더함
- [x] 4.2 `app/web/public/shared/api.js`의 `useScreen`에 `"operator"`(키 `chaekbang.operator.token`, `sessionStorage`)를 더한다(design D6). 새로 만든다: `app/web/public/operator/index.html`·`main.js`·`operator.css`(로그인 칸, 기간 고르기, [새로 고침]·[로그아웃], 세 표, 명령 안내, `–` 빈 값). 확인: 4.1 통과, 직원 화면 테스트 그대로 통과
  - 2026-12-06: `api.js`에 `"operator"` 갈래와 API 여섯, `operator/index.html`·`main.js`·`operator.css`. 직원 화면 테스트 그대로 통과
- [x] 4.3 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다. 브라우저 확인(로그인, 30일로 바꾸기, 직원 토큰 키 그대로)은 테스트 DB나 사용자 확인 목록으로 알린다
  - 2026-12-06: `tests/platform` 375 통과, ruff 통과. 브라우저 확인은 사용자 몫(테스트 DB나 개발 DB 마이그레이션 뒤)

## 5. 문서와 마무리

- [x] 5.1 CLAUDE.md를 고친다: 원칙 2에 "운영자 현황판(`app/operator/`)만 여러 기관을 집계로 읽는다" 한 줄, 디렉터리 구조에 `app/operator/`, 자주 쓰는 명령에 `create_operator.py`와 `/ui/operator/`. `docs/design.md`(구성 표·테이블 표), `app/web/README.md`(화면 표·토큰 키 규칙), `app/operator/README.md`(역할·규칙·구성)를 고친다. 확인: `grep -rn "operator" CLAUDE.md docs/design.md app/web/README.md`에 새 줄이 있다
  - 2026-12-06: CLAUDE.md(명령·구조·원칙 2), docs/design.md(패키지·테이블 표), app/web/README.md(구성·규칙·토큰 키), app/operator/README.md 고침
- [x] 5.2 `openspec validate add-operator-dashboard --strict`, `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 바뀐 것을 요약하고 멈춘다
  - 2026-12-06: validate·ruff 통과, 전체 pytest 통과(아래 확인)

## Workflow follow-up

- archive 때 `docs/roadmap.md`의 change 표(37번)·확정된 기본값·미룰 일과 CLAUDE.md "현재 단계"를 고친다
- 개발 DB 마이그레이션과 운영자 계정 만들기는 사용자가 한다(백업 → `uv run alembic upgrade head` → `uv run python scripts/create_operator.py --login-id ops`)
- VM 배포 change에서 Caddy로 `/operator/*`·`/ui/operator/`를 운영자 IP로만 연다
