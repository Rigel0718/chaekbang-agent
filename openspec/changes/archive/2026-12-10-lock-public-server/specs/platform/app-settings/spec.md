# Spec Delta

## ADDED Requirements

### Requirement: API 설명서 켜기
API 설명서 경로(`/docs`, `/redoc`, `/openapi.json`)는 환경 필드 하나(`API_DOCS_ENABLED`)로 SHALL 켜고 끈다. 처음 값은 켬이라 내 PC 개발 환경은 따로 적지 않아도 지금처럼 열린다. 끄면 세 경로가 모두 404이고, 다른 API와 화면은 그대로다. 로그인 연속 실패 제한의 횟수와 시간은 환경 필드가 아닌 코드값이다.

#### Scenario: 처음 값
- **WHEN** `API_DOCS_ENABLED` 없이 설정을 읽으면
- **THEN** API 설명서는 켜져 있다

#### Scenario: 켠 설정
- **WHEN** API 설명서를 켠 설정으로 만든 서버에 `GET /docs`, `GET /redoc`, `GET /openapi.json`을 호출하면
- **THEN** 셋 모두 200이다

#### Scenario: 끈 설정
- **WHEN** API 설명서를 끈 설정으로 만든 서버에 `GET /docs`, `GET /redoc`, `GET /openapi.json`을 호출하면
- **THEN** 셋 모두 404이고, 같은 서버의 다른 API(토큰 없는 `GET /auth/me`)는 그대로 401이다

## MODIFIED Requirements

### Requirement: 환경 값과 코드값 분리
`.env`와 환경변수에서는 환경 필드(DB 접속, 외부 API 키, 시드 비밀번호, 임베딩 서버 주소, 질의 인코딩 켜기, API 설명서 켜기)만 SHALL 읽는다. 그 밖의 필드는 코드 기본값을 쓰고, 같은 이름의 환경변수나 `.env` 키가 있어도 MUST NOT 반영하며 오류도 내지 않는다. 설정을 만들 때 직접 준 값은 모든 필드에 반영한다(테스트·평가용).

#### Scenario: 정책 필드는 환경변수를 무시한다
- **WHEN** 환경 필드가 아닌 모든 필드마다 같은 이름의 환경변수에 기본값과 다른 값을 두고 설정을 읽으면
- **THEN** 그 필드들은 모두 코드 기본값이다

#### Scenario: 옛 키가 든 `.env`
- **WHEN** `.env`에 정책 키와 없어진 키(`EMBEDDING_DIM`)가 들어 있는 채 설정을 읽으면
- **THEN** 오류 없이 읽고 그 값들은 반영하지 않는다

#### Scenario: 환경 필드는 환경변수를 읽는다
- **WHEN** `DATABASE_URL`과 `EMBEDDING_QUERY_ENABLED`를 환경변수로 두고 설정을 읽으면
- **THEN** 그 값이 설정에 반영된다

#### Scenario: API 설명서 켜기는 환경변수를 읽는다
- **WHEN** `API_DOCS_ENABLED=false`를 환경변수로 두고 설정을 읽으면
- **THEN** API 설명서는 꺼져 있다

#### Scenario: 직접 준 값
- **WHEN** 설정을 만들면서 `llm_model`을 직접 주면
- **THEN** 그 값이 반영된다
