# Proposal

## Why

VM에 배포하면 기관이 여럿 생기는데, 운영자(서비스 주인)가 그 상태를 볼 곳이 없다. 지금 운영자 일은 `scripts/`(기관 만들기·서지 채움·임베딩 적재)뿐이고, 로그인 계정은 기관에 묶인 `admin`·`kiosk`뿐이라 여러 기관을 가로질러 볼 길이 없다. 2026-12-06 사용자 결정대로 배포 전에 **읽기 전용 운영자 현황판**을 둔다. 쓰기는 계속 scripts로 한다.

## What Changes

- **운영자 계정**: 기관에 묶이지 않은 운영자 계정과 세션을 새로 만든다(새 테이블 `operator_users`·`operator_sessions`). 계정은 새 운영자 스크립트 `scripts/create_operator.py`로만 만든다(비밀번호는 실행 중 입력). 로그인 `POST /operator/auth/login`, 로그아웃 `POST /operator/auth/logout`, 내 정보 `GET /operator/auth/me`를 새로 만든다. 운영자 토큰은 기관 API에서, 직원 토큰은 운영자 API에서 모두 401이다
- **현황 API 셋**(모두 GET, 운영자만, 기간 `period=7d|30d`, 기본 `7d`)
  - `GET /operator/libraries`: 기관마다 이름·만든 날·사용 중인 직원 계정 수·사본 수(제적 빼고)·회원 수·기간 대출 수·지금 연체 수·기간 에이전트 실행 수·마지막 활동 시각
  - `GET /operator/catalog`: 공식 서지 수, 공식 서지 벡터가 없는 공식 서지 수, 기관마다 기관 도서의 채움 상태별 수와 기관 도서 벡터가 없는 기관 도서 수
  - `GET /operator/agents`: 프로필(`librarian`·`admin`)마다, 그리고 기관·프로필마다 실행 수·상태별 수·실패율·오류 단계가 있는 실행 수·지연 중앙값과 p95·토큰·추정 비용(USD), 운영 에이전트의 못 하는 분석 수, AI 사서의 추천 노출 수와 노출 때 대출 가능 비율
  - 응답에 회원 값(이름·휴대폰 번호·회원번호)과 대화 문장이 없다. 기관 데이터는 수로만 나간다
- **운영자 화면**: `/ui/operator/`를 새로 만든다. 자기 로그인 칸, 세 칸(기관·서지·에이전트), 기간 고르기, 로그아웃만 있고 쓰기 버튼이 없다. 서지 칸은 채움·임베딩할 책이 있으면 돌릴 명령을 글로 보인다
- **패키지**: `app/operator/`를 새로 만든다. `features`와 같은 높이에서 `library`·`central`·`core`를 읽고, `app/main.py`만 이 패키지를 부른다. 원칙 2(기관 분리)의 유일한 예외로, 여러 기관을 가로질러 **집계만 읽는다**
- **문서**: CLAUDE.md 원칙 2와 디렉터리 구조·자주 쓰는 명령, `docs/design.md`, `app/operator/README.md`(새로 만듦)·`CLAUDE.md`, `app/web/README.md`

하지 않는 것: 화면에서 쓰기(기관 만들기·계정 끄기·서지 고치기·채움/임베딩 실행), 차트, 추천 품질 지표(nDCG 등, 평가에서만 나옴), 알림, 운영자 계정 관리 화면, Langfuse. Caddy에서 운영자 경로를 운영자 IP로만 여는 일은 다음 VM 배포 change에서 한다.

## Capabilities

### New Capabilities
- `platform/operator-auth`: 기관에 묶이지 않은 운영자 계정, 만드는 스크립트, 로그인·로그아웃·토큰 검증, 직원 토큰과의 분리
- `platform/operator-dashboard`: 운영자 현황 API 셋(기관·서지·에이전트)의 값, 기간, 비용 계산, 회원 값 없음

### Modified Capabilities
- `platform/database-schema`: 테이블 수(29 → 31)와 목록, 테이블 구분에 운영자 테이블을 더한다(스펙 본문 29·시나리오 30이 어긋난 것도 함께 맞춘다)
- `platform/web-ui`: 운영자 현황판 화면 요구사항을 더한다

## Impact

- 새 코드: `app/operator/`(models, schemas, services, api, deps), `scripts/create_operator.py`, `app/web/public/operator/`(index.html, main.js, operator.css)
- 고칠 코드: `app/main.py`(라우터), `app/models.py`(모델 등록, 테이블 구분), `app/core/config.py`(운영자 토큰 수명 코드값), `tests/platform/test_package_layers.py`(층 규칙)
- DB: 마이그레이션 하나(테이블 둘). 개발 DB(`chaekbang`)는 건드리지 않고 사용자가 올린다
- 테스트: `tests/operator/`(새로 만듦), `tests/platform/test_database_schema.py`, `test_web_ui.py`, `test_package_layers.py`
- LLM·외부 API 호출 없음
