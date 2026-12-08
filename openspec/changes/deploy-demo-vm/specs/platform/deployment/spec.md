# Spec Delta

## ADDED Requirements

### Requirement: 운영자 경로의 IP 제한
앞단은 운영자 경로(`/operator`, `/operator/*`, `/ui/operator`, `/ui/operator/*`)의 요청을, 보낸 쪽 IP가 배포 `.env`의 허용 IP 목록에 있을 때만 앱에 SHALL 넘긴다. 목록에 없는 IP의 요청은 앱에 넘기지 않고 404로 답한다. 목록이 비어 있으면 운영자 경로의 모든 요청이 404다. 허용 IP는 배포 `.env`에서 읽고 설정 파일에 적지 않는다. 운영자 경로가 아닌 주소는 이 제한을 받지 않는다.

#### Scenario: 운영자 경로 넷을 모두 막는다
- **WHEN** 앞단 설정 파일의 IP 제한 규칙을 읽으면
- **THEN** 규칙의 경로에 `/operator`, `/operator/*`, `/ui/operator`, `/ui/operator/*`가 모두 있고, 허용 목록에 없는 요청의 응답이 404이며, 이 규칙이 앱으로 넘기는 줄보다 먼저 적용된다

#### Scenario: 허용 IP는 환경 값
- **WHEN** 앞단 설정 파일과 배포용 compose의 앞단 환경을 읽으면
- **THEN** 허용 IP 목록이 환경변수 치환(`OPERATOR_ALLOWED_IPS`)이고 설정 파일에 실제 IP 주소 문자열이 없다

#### Scenario: 허용된 IP에서 연다
- **WHEN** 허용 IP 목록에 있는 IP에서 `/ui/operator/`를 열면
- **THEN** 운영자 로그인 화면이 열리고 운영자 계정으로 로그인하면 현황판이 보인다 (확인 절차로 본다)

#### Scenario: 허용 안 된 IP에서 404
- **WHEN** 허용 IP 목록에 없는 IP에서 `/ui/operator/`와 `POST /operator/auth/login`을 부르면
- **THEN** 둘 다 404이고 앱의 접속 기록에 그 요청이 없다 (확인 절차로 본다)

#### Scenario: 목록이 비면 모두 막는다
- **WHEN** 허용 IP 목록을 빈 값으로 두고 앞단을 띄운 뒤 `/ui/operator/`를 열면
- **THEN** 앞단이 오류 없이 뜨고 응답이 404다 (확인 절차로 본다)

#### Scenario: 다른 주소는 그대로
- **WHEN** 허용 IP 목록에 없는 IP에서 `/ui/login/`을 열면
- **THEN** 직원 로그인 화면이 열린다 (확인 절차로 본다)

## MODIFIED Requirements

### Requirement: 배포 환경 값
배포의 비밀과 설치마다 다른 값은 VM의 배포 `.env` 한 곳에 MUST 둔다. 저장소에는 비밀 값이 빈 견본(`deploy/.env.example`)만 둔다. DB 접속 주소와 임베딩 서버 주소는 compose가 compose 안 주소로 정하므로 `.env`에 적지 않는다(DB 주소는 DB 계정 값으로 만든다).

#### Scenario: 견본 키 집합
- **WHEN** `deploy/.env.example`의 키를 모으면
- **THEN** 키는 DB 계정 셋(`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`), 도메인(`DOMAIN`), 운영자 허용 IP 목록(`OPERATOR_ALLOWED_IPS`), 외부 API 키 셋, LLM 키, 시드 비밀번호 둘이고, 비밀번호와 키와 허용 IP 목록의 값은 비어 있다

#### Scenario: compose가 정하는 주소
- **WHEN** 배포용 compose의 앱 환경을 읽으면
- **THEN** `DATABASE_URL`은 DB 서비스 주소와 DB 계정 치환으로, `EMBEDDING_BASE_URL`은 임베딩 서버 서비스 주소로 정해진다

#### Scenario: 저장소에 배포 `.env`가 없다
- **WHEN** `.gitignore`를 읽으면
- **THEN** `deploy/.env`가 제외된다
