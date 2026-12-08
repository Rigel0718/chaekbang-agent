# platform/deployment Specification

## Purpose
서비스를 클라우드 VM 한 대에 docker compose로 띄우는 배포 묶음(앱 이미지, 배포용 compose, HTTPS 앞단)과 변경마다 테스트·린트를 도는 CI가 지켜야 할 것을 정한다.

## Requirements

### Requirement: 앱 이미지
앱 이미지는 잠금 파일(`uv.lock`)대로 실행 의존성만 MUST 설치하고 개발 의존성과 torch를 넣지 않는다. 이미지에는 앱 실행과 운영자 스크립트(`app/`, `migrations/`, `scripts/`, `alembic.ini`)가 들어가고, `.env`와 저장소에 넣지 않는 데이터 폴더(git 제외 목록의 평가·실험 데이터, `check-samples/`, `import-samples/`, `study/`)는 MUST NOT 들어간다.

#### Scenario: 잠금 파일대로 실행 의존성만
- **WHEN** `Dockerfile`의 의존성 설치 명령을 읽으면
- **THEN** 잠금 파일을 고정(`--frozen` 또는 `--locked`)하고 개발 의존성을 빼는(`--no-dev`) 설치다

#### Scenario: 비밀과 제외 데이터는 이미지 밖
- **WHEN** `.dockerignore`를 읽으면
- **THEN** `.env`, `check-samples/`, `import-samples/`, `study/`와 `.gitignore`가 제외하는 `evals/` 아래 데이터 폴더가 모두 들어 있다

### Requirement: 시작할 때 마이그레이션
앱 컨테이너는 서버를 띄우기 전에 DB 마이그레이션을 최신으로 SHALL 적용한다. 마이그레이션이 실패하면 서버를 띄우지 않고 0이 아닌 종료 코드로 끝난다.

#### Scenario: 마이그레이션 뒤 서버
- **WHEN** 앱 컨테이너의 시작 명령을 읽으면
- **THEN** `alembic upgrade head`가 서버 실행보다 먼저 있고, 실패하면 거기서 멈춘다

#### Scenario: 빈 DB에서 시작
- **WHEN** 빈 DB로 배포용 compose를 띄우면
- **THEN** 앱이 마이그레이션을 적용한 뒤 로그인 화면이 열린다 (확인 절차로 본다)

### Requirement: 배포용 compose의 서비스와 포트
배포용 compose는 앱, DB, 임베딩 서버, HTTPS 앞단 네 서비스를 SHALL 둔다. 호스트에 여는 포트는 앞단의 80과 443뿐이고 앱·DB·임베딩 서버는 포트를 MUST NOT 연다. DB와 임베딩 서버 이미지는 개발 compose와 같은 고정 버전을 쓰고, 앱은 compose 안의 주소로 DB와 임베딩 서버를 부른다.

#### Scenario: 바깥 포트는 앞단만
- **WHEN** 배포용 compose의 서비스별 `ports`를 모으면
- **THEN** 앞단에만 80과 443이 있고 다른 서비스에는 `ports`가 없다

#### Scenario: 개발 compose와 같은 이미지
- **WHEN** 배포용 compose와 `docker-compose.yml`의 DB·임베딩 서버 이미지를 비교하면
- **THEN** 같은 태그이고 `latest`가 아니다

#### Scenario: 임베딩 서버가 기본으로 뜬다
- **WHEN** 배포용 compose를 프로필 없이 띄우면
- **THEN** 임베딩 서버도 함께 뜬다 (배포용 compose의 임베딩 서버에 `profiles`가 없다)

### Requirement: HTTPS 앞단
앞단은 운영자가 정한 도메인의 인증서를 자동으로 받아 HTTPS로 앱에 SHALL 넘긴다. HTTP 요청은 HTTPS로 보내고, 주소 `/`는 로그인 화면(`/ui/login/`)으로 보낸다. 도메인은 배포 `.env`에서 읽고 설정 파일에 적지 않는다.

#### Scenario: 도메인은 환경 값
- **WHEN** 앞단 설정 파일을 읽으면
- **THEN** 사이트 주소가 환경변수 치환이고 실제 도메인 문자열이 없다

#### Scenario: 첫 주소는 로그인 화면
- **WHEN** 배포 주소의 `/`를 열면
- **THEN** `/ui/login/`으로 넘어간다 (설정 파일 검사와 확인 절차로 본다)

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

### Requirement: CI
저장소의 CI는 main으로 가는 push와 pull request마다 ruff 검사, ruff 포맷 확인, pytest를 SHALL 돈다. pytest는 개발 compose와 같은 pgvector DB 이미지를 서비스로 쓰고, 표본·임베딩 서버가 필요한 테스트는 지금 규칙대로 건너뛴다. CI는 외부 API 키와 LLM 키를 쓰지 않는다.

#### Scenario: CI 작업 내용
- **WHEN** CI 설정 파일을 읽으면
- **THEN** `ruff check`, `ruff format --check`, `pytest` 단계가 있고 DB 서비스 이미지가 `docker-compose.yml`의 DB 이미지와 같다

#### Scenario: 비밀 없이 돈다
- **WHEN** CI 설정 파일을 읽으면
- **THEN** 외부 API 키와 LLM 키를 넣는 줄이 없다
