## ADDED Requirements

### Requirement: 운영자 화면 내주기와 로그인
시스템은 `/ui/operator/`에서 운영자 현황판을 SHALL 내준다. 다른 화면과 같이 빌드 없는 정적 파일이고 토큰 없이 내준다. 화면은 직원 로그인 화면(`/ui/login/`)을 쓰지 않고 자기 로그인 칸으로 `POST /operator/auth/login`을 부른다. 토큰은 `sessionStorage`의 `chaekbang.operator.token` 하나에만 두고 직원 토큰 키는 읽지도 쓰지도 않는다. 열 때 토큰이 있으면 `GET /operator/auth/me`로 확인하고, 토큰이 없거나 어떤 요청이든 401이면 키를 지우고 로그인 칸을 보인다. 로그인 실패는 서버 문구를 글자로 보이고, 입력칸은 `autocomplete="off"`다.

#### Scenario: 화면 HTML
- **WHEN** 토큰 없이 `GET /ui/operator/`를 호출하면
- **THEN** 200이고 본문은 HTML이다

#### Scenario: 화면이 참조하는 파일
- **WHEN** 운영자 화면 HTML이 참조하는 스타일과 스크립트, 그리고 그 스크립트가 불러오는 모듈을 모두 호출하면
- **THEN** 모두 200이다

#### Scenario: 토큰 키
- **WHEN** 운영자 화면 스크립트에서 토큰을 저장하고 읽는 곳을 검사하면
- **THEN** 운영자 화면은 공통 도우미의 운영자 화면 갈래(`sessionStorage`의 `chaekbang.operator.token`)만 쓰고, 운영자 화면 스크립트에는 직원 토큰 키와 `localStorage`가 없으며 로그인 화면(`/ui/login/`)으로 보내는 곳이 없다

#### Scenario: 401이면 로그인 칸
- **WHEN** 운영자 화면 스크립트의 요청 처리에서 401 갈래를 검사하면
- **THEN** 키를 지우고 로그인 칸을 보인다

### Requirement: 운영자 현황판 내용
로그인 뒤 운영자 화면은 세 칸(기관, 서지, 에이전트)과 기간 고르기(최근 7일·최근 30일), [새로 고침], [로그아웃]을 SHALL 보인다. 기간을 바꾸거나 [새로 고침]을 누르면 세 현황 API를 다시 부르고, [로그아웃]은 `POST /operator/auth/logout` 뒤 키를 지우고 로그인 칸으로 간다. 화면이 부르는 API는 운영자 로그인·로그아웃·내 정보와 세 현황 API뿐이고, 데이터를 바꾸는 버튼이 없다. 표와 숫자 칸으로만 그리고(차트 라이브러리 없음) 공통 모양과 공통 도우미를 쓴다.

#### Scenario: 부르는 API
- **WHEN** 운영자 화면 스크립트가 부르는 경로와 메서드를 모으면
- **THEN** `POST /operator/auth/login`, `POST /operator/auth/logout`, `GET /operator/auth/me`, `GET /operator/libraries`, `GET /operator/catalog`, `GET /operator/agents`뿐이고 모두 서버 OpenAPI에 있다

#### Scenario: 쓰기 버튼 없음
- **WHEN** 운영자 화면 HTML과 스크립트의 버튼을 모으면
- **THEN** 로그인, 기간 고르기, [새로 고침], [로그아웃]뿐이다

#### Scenario: 브라우저 확인
- **WHEN** 브라우저에서 운영자 계정으로 로그인해 기간을 최근 30일로 바꾸면
- **THEN** 세 칸이 다시 채워지고, 직원 화면의 토큰 키는 그대로다(브라우저 확인)

### Requirement: 운영자 현황판 표시
서지 칸은 채움 대기(`pending`) 기관 도서가 있으면 `uv run python scripts/enrich_books.py`를, 벡터 없는 공식 서지나 기관 도서가 있으면 `uv run python scripts/embed_books.py --incremental`을 돌릴 명령으로 글자로 SHALL 보이고, 화면에서 실행하지 않는다. 에이전트 칸은 비용을 `$` 금액으로, 실패율·대출 가능 비율을 백분율로, 지연을 초로 보이고, 비어 있는 값은 `–`로 보인다.

#### Scenario: 돌릴 명령 안내
- **WHEN** 운영자 화면 스크립트의 서지 칸을 검사하면
- **THEN** `scripts/enrich_books.py`와 `scripts/embed_books.py --incremental` 문구가 있고 그 명령을 부르는 API가 없다

#### Scenario: 빈 값과 단위
- **WHEN** 운영자 화면 스크립트의 에이전트 칸 그리기를 검사하면
- **THEN** 비어 있는 값은 `–`, 비용은 `$`, 비율은 `%`, 지연은 초로 바꿔 보인다
