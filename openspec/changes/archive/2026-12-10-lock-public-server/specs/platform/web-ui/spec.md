# Spec Delta

## MODIFIED Requirements

### Requirement: 화면 경로가 API를 가리지 않음
화면 경로는 기존 API와 문서 경로를 MUST NOT 가린다. 화면을 내준 뒤에도 기존 API는 이전과 같은 응답을 준다.

#### Scenario: AI 사서 대화 경로
- **WHEN** 화면을 내주는 상태에서 토큰 없이 `POST /librarian/messages`를 호출하면
- **THEN** 401이다

#### Scenario: 검색 경로
- **WHEN** 화면을 내주는 상태에서 토큰 없이 `GET /catalog/suggest?q=데`를 호출하면
- **THEN** 401이다

#### Scenario: API 문서
- **WHEN** API 설명서가 켜진 설정(처음 값)에서 `GET /docs`를 호출하면
- **THEN** 200이다

### Requirement: 로그인과 역할별 행선지
로그인 화면은 아이디와 비밀번호로 `POST /auth/login`을 SHALL 부르고, 응답의 역할로 행선지를 정한다. 키오스크는 이용자 화면으로, 관리자는 관리자 화면으로 간다. 토큰은 역할에 맞는 키에 저장한다. 로그인 실패(401)와 연속 실패로 막힘(429)은 서버 문구를 글자로 보이고 아무것도 저장하지 않는다. 입력칸은 브라우저 자동 완성을 끄고, 공용 PC에서 비밀번호를 저장하지 말라는 안내를 보인다.

#### Scenario: 역할별 행선지
- **WHEN** 로그인 화면 스크립트에서 로그인 뒤 이동하는 곳을 검사하면
- **THEN** 역할 `kiosk`는 `/ui/librarian/`, 역할 `admin`은 `/ui/admin/`이고 그 밖의 역할은 이동하지 않는다

#### Scenario: 로그인 입력칸
- **WHEN** 로그인 화면 HTML을 읽으면
- **THEN** 아이디와 비밀번호 칸은 `autocomplete="off"`이고 비밀번호 저장 안내 문구가 있다

#### Scenario: 틀린 비밀번호
- **WHEN** 브라우저에서 틀린 비밀번호로 로그인하면
- **THEN** 서버 문구가 보이고 화면은 로그인 화면에 머물며 두 토큰 키 모두 비어 있다(브라우저 확인)

#### Scenario: 막힘 문구를 보이는 갈래
- **WHEN** 로그인 화면 스크립트의 실패 처리를 검사하면
- **THEN** 401과 429(`limit`)는 서버 문구를 보이고, 그 밖의 실패는 공통 실패 문구를 보인다

#### Scenario: 막힌 로그인
- **WHEN** 브라우저에서 같은 아이디로 5번 틀리면
- **THEN** 5번째에 "로그인을 여러 번 실패해서 잠시 막았어요. 15분 뒤에 다시 해 주세요."가 보이고 두 토큰 키 모두 비어 있다(브라우저 확인)

### Requirement: 운영자 화면 내주기와 로그인
시스템은 `/ui/operator/`에서 운영자 현황판을 SHALL 내준다. 다른 화면과 같이 빌드 없는 정적 파일이고 토큰 없이 내준다. 화면은 직원 로그인 화면(`/ui/login/`)을 쓰지 않고 자기 로그인 칸으로 `POST /operator/auth/login`을 부른다. 토큰은 `sessionStorage`의 `chaekbang.operator.token` 하나에만 두고 직원 토큰 키는 읽지도 쓰지도 않는다. 열 때 토큰이 있으면 `GET /operator/auth/me`로 확인하고, 토큰이 없거나 어떤 요청이든 401이면 키를 지우고 로그인 칸을 보인다. 로그인 실패(401)와 연속 실패로 막힘(429)은 서버 문구를 글자로 보이고, 입력칸은 `autocomplete="off"`다.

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

#### Scenario: 운영자 로그인의 막힘 문구
- **WHEN** 운영자 화면 스크립트의 로그인 실패 처리를 검사하면
- **THEN** 서버 문구(`detail`)가 있으면 그것을 보이고, 없을 때만 공통 실패 문구를 보인다
