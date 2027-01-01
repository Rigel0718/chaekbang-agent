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
- **THEN** 키는 DB 계정 셋(`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`), 도메인(`DOMAIN`), 운영자 허용 IP 목록(`OPERATOR_ALLOWED_IPS`), 백업 버킷 이름(`BACKUP_BUCKET`), 외부 API 키 셋, LLM 키, 시드 비밀번호 둘이고, 비밀번호와 키와 허용 IP 목록과 백업 버킷 이름의 값은 비어 있다

#### Scenario: compose가 정하는 주소
- **WHEN** 배포용 compose의 앱 환경을 읽으면
- **THEN** `DATABASE_URL`은 DB 서비스 주소와 DB 계정 치환으로, `EMBEDDING_BASE_URL`은 임베딩 서버 서비스 주소로 정해진다

#### Scenario: 저장소에 배포 `.env`가 없다
- **WHEN** `.gitignore`를 읽으면
- **THEN** `deploy/.env`가 제외된다

### Requirement: CI
저장소의 CI는 대상 브랜치와 상관없이 pull request마다 ruff 검사, ruff 포맷 확인, 전체 pytest를 SHALL 돈다. 합친 뒤의 push에서는 다시 돌지 않는다. 같은 pull request에 새 push가 오면 돌고 있던 이전 실행을 취소하고, 다른 pull request의 실행은 취소하지 않는다. pytest는 개발 compose와 같은 pgvector DB 이미지를 서비스로 쓰고, 표본·임베딩 서버가 필요한 테스트는 지금 규칙대로 건너뛴다. CI는 외부 API 키와 LLM 키를 쓰지 않는다.

#### Scenario: CI 작업 내용
- **WHEN** CI 설정 파일을 읽으면
- **THEN** `ruff check`, `ruff format --check`, `pytest` 단계가 있고 DB 서비스 이미지가 `docker-compose.yml`의 DB 이미지와 같다

#### Scenario: pull request에서만 돈다
- **WHEN** CI 설정 파일의 시작 조건을 읽으면
- **THEN** 시작 조건이 `pull_request` 하나뿐이고 대상 브랜치를 거르지 않는다

#### Scenario: 같은 pull request의 이전 실행 취소
- **WHEN** CI 설정 파일의 동시 실행 설정을 읽으면
- **THEN** 묶음 이름에 pull request 번호가 들어가고 진행 중인 실행을 취소한다

#### Scenario: 비밀 없이 돈다
- **WHEN** CI 설정 파일을 읽으면
- **THEN** 외부 API 키와 LLM 키를 넣는 줄이 없다

### Requirement: 배포 워크플로의 시작과 승인
배포 워크플로는 사람이 버튼을 눌렀을 때만 SHALL 시작한다. push, pull request, 일정으로는 시작하지 않고 입력 칸을 두지 않는다. 배포 작업은 승인자가 정해진 배포 환경(`demo`)에 묶여 승인 뒤에 돌고, main이 아닌 브랜치에서 누르면 VM에 닿지 않는다. 배포는 한 번에 하나만 돌고, 돌고 있는 배포를 새 실행이 취소하지 않는다.

#### Scenario: 버튼으로만 시작
- **WHEN** 배포 워크플로 파일의 시작 조건을 읽으면
- **THEN** 시작 조건이 `workflow_dispatch` 하나뿐이고 입력(`inputs`)이 없다

#### Scenario: 배포 환경에 묶임
- **WHEN** 배포 워크플로 파일의 배포 작업을 읽으면
- **THEN** 작업의 환경이 `demo`이고, main일 때만 도는 조건이 있다

#### Scenario: 한 번에 하나
- **WHEN** 배포 워크플로 파일의 동시 실행 설정을 읽으면
- **THEN** 묶음 이름이 하나로 고정되어 있고 진행 중인 실행을 취소하지 않는다

#### Scenario: 승인 전에는 돌지 않음
- **WHEN** main에서 버튼을 누르면
- **THEN** 실행이 승인 대기로 멈추고, 승인자가 승인한 뒤에 배포 단계가 시작된다 (확인 절차로 본다)

#### Scenario: 승인하지 않으면 배포되지 않음
- **WHEN** 승인 대기 중인 실행을 거절하면
- **THEN** 배포 단계가 돌지 않고 VM의 커밋과 백업 폴더가 그대로다 (확인 절차로 본다)

#### Scenario: main이 아닌 브랜치
- **WHEN** main이 아닌 브랜치를 골라 버튼을 누르면
- **THEN** 배포 단계가 돌지 않고 VM의 커밋이 그대로다 (확인 절차로 본다)

### Requirement: 배포 워크플로의 인증과 권한
배포 워크플로는 실행마다 받는 짧은 토큰(OIDC)으로 클라우드에 MUST 로그인한다. 저장소와 워크플로에 SSH 개인 키와 서비스 계정 키 파일을 두지 않는다. 워크플로의 토큰 권한은 저장소 읽기와 OIDC 토큰 받기 둘뿐이다. 쓰는 액션은 버전을 고정하고, 셸 명령에 워크플로 표현식(`${{ }}`)을 직접 넣지 않고 환경변수로 넘긴다.

#### Scenario: 짧은 토큰으로 로그인
- **WHEN** 배포 워크플로 파일을 읽으면
- **THEN** 클라우드 로그인 단계가 워크로드 아이덴티티 공급자와 서비스 계정을 쓰고, 키 파일 입력(`credentials_json`)과 SSH 개인 키 값이 없다

#### Scenario: 권한은 둘뿐
- **WHEN** 배포 워크플로 파일의 `permissions`를 읽으면
- **THEN** `contents: read`와 `id-token: write`만 있다

#### Scenario: 액션 버전 고정
- **WHEN** 배포 워크플로 파일의 `uses` 줄을 모으면
- **THEN** 모두 `@` 뒤에 버전이 있고 `@main`·`@master`가 아니다

#### Scenario: 셸에 표현식을 넣지 않음
- **WHEN** 배포 워크플로 파일의 `run` 줄을 모으면
- **THEN** 어느 줄에도 `${{`가 없다

#### Scenario: CI는 그대로 비밀 없이
- **WHEN** CI 설정 파일을 읽으면
- **THEN** 배포 환경의 값과 클라우드 로그인 단계가 없다

### Requirement: 배포 순서
배포 실행은 VM에서 DB 백업, main 최신으로 맞추기, 다시 빌드해 띄우기, 로그인 화면 응답 확인을 이 순서로 SHALL 한다. 백업이 실패하거나 백업 파일이 비어 있으면 코드를 바꾸지 않고 멈춘다. VM의 저장소가 main 브랜치가 아니거나 고친 파일이 있으면 백업 전에 멈춘다. 코드는 빨리 감기(fast-forward)로만 맞춘다. 백업 파일은 소유자만 읽고 쓸 수 있게 만든다.

#### Scenario: 성공하는 배포
- **WHEN** 백업, 맞추기, 띄우기가 모두 되고 로그인 화면이 응답하면
- **THEN** 실행 순서가 백업 → 맞추기 → 띄우기 → 응답 확인이고, 종료 코드가 0이며, 출력에 이전 커밋, 새 커밋, 백업 파일 이름이 있다

#### Scenario: 백업 파일은 소유자만 읽음
- **WHEN** 다른 사용자도 읽게 만드는 기본 권한(umask 002)에서 배포가 성공하면
- **THEN** 백업 파일의 권한이 소유자의 읽기·쓰기뿐이다(600)

#### Scenario: 백업 실패
- **WHEN** 백업 명령이 실패하면
- **THEN** 맞추기와 띄우기를 하지 않고 0이 아닌 종료 코드로 끝난다

#### Scenario: 빈 백업 파일
- **WHEN** 백업 명령은 끝났지만 백업 파일의 크기가 0이면
- **THEN** 맞추기와 띄우기를 하지 않고 0이 아닌 종료 코드로 끝난다

#### Scenario: main 브랜치가 아님
- **WHEN** VM의 저장소가 main 브랜치가 아니면
- **THEN** 백업도 하지 않고 0이 아닌 종료 코드로 끝나며, 출력에 지금 상태가 무엇인지 있다

#### Scenario: 고친 파일이 있음
- **WHEN** VM의 저장소에 추적되는 파일이 고쳐져 있으면
- **THEN** 백업도 하지 않고 0이 아닌 종료 코드로 끝난다

#### Scenario: 빨리 감기가 안 됨
- **WHEN** 맞추기가 빨리 감기로 되지 않으면
- **THEN** 띄우기를 하지 않고 0이 아닌 종료 코드로 끝나며, 출력에 백업 파일 이름이 있다

#### Scenario: 버튼으로 실제 배포
- **WHEN** main에 새 커밋이 있는 상태에서 버튼을 누르고 승인하면
- **THEN** 실행이 성공하고, VM의 커밋이 main의 최신과 같으며, `~/backups`에 새 백업 파일이 있고, 배포 주소의 로그인 화면이 열린다 (확인 절차로 본다)

### Requirement: 배포 실패 때의 동작
로그인 화면이 정해진 시간 안에 응답하지 않으면 배포 실행은 0이 아닌 종료 코드로 MUST 끝나고, 이전 커밋과 백업 파일 이름과 서비스 상태를 출력한다. 실패해도 자동으로 되돌리지 않는다(DB 복원, 이전 커밋으로 돌아가기, 볼륨 지우기를 하지 않는다). 실행 기록이 공개이므로 앱 로그와 배포 `.env`의 값을 출력하지 않는다.

#### Scenario: 로그인 화면이 응답하지 않음
- **WHEN** 띄운 뒤 로그인 화면이 정해진 횟수 안에 응답하지 않으면
- **THEN** 종료 코드가 0이 아니고, 출력에 이전 커밋과 백업 파일 이름과 되돌리기 문서 위치가 있다

#### Scenario: 자동으로 되돌리지 않음
- **WHEN** 로그인 화면이 응답하지 않아 실패로 끝나면
- **THEN** DB 복원, 이전 커밋으로 돌아가기, 볼륨 지우기 명령이 한 번도 실행되지 않는다

#### Scenario: 앱 로그와 환경 값을 내보내지 않음
- **WHEN** 실패하는 배포의 출력을 읽으면
- **THEN** 앱 로그를 읽는 명령이 실행되지 않았고, 출력에 배포 `.env`의 비밀 값이 없다

### Requirement: 배포의 VM 접속 경로
배포 워크플로는 클라우드의 접속 터널(IAP)을 거쳐 VM에 SHALL 들어간다. VM의 SSH 포트(22)는 그 터널의 주소 범위에서만 열고 인터넷 전체에 열지 않는다. 사람이 쓰는 브라우저 SSH는 그대로 된다.

#### Scenario: 터널로 들어감
- **WHEN** 배포 워크플로 파일의 VM 접속 명령을 읽으면
- **THEN** 터널을 거치는 옵션이 있고 VM의 주소나 이름이 파일에 적혀 있지 않다

#### Scenario: SSH 포트는 터널 범위만
- **WHEN** 방화벽을 좁힌 뒤 터널 범위 밖에서 VM의 22번 포트에 접속하면
- **THEN** 접속되지 않고, 버튼 배포와 브라우저 SSH는 된다 (확인 절차로 본다)

### Requirement: 배포의 API 설명서 닫기
배포용 compose는 앱 환경에 API 설명서 끄기(`API_DOCS_ENABLED: "false"`)를 치환 없는 리터럴로 MUST 적는다. 그래서 배포된 서버의 `/docs`, `/redoc`, `/openapi.json`은 404다. 이 값은 compose가 정하므로 배포 `.env`와 그 견본에 적지 않고, VM의 배포 `.env`를 고치지 않아도 배포하면 닫힌다. 앞단(Caddy)에는 설명서 경로를 따로 막는 설정을 두지 않는다.

#### Scenario: compose의 설명서 끄기
- **WHEN** 배포용 compose의 앱 환경을 읽으면
- **THEN** `API_DOCS_ENABLED`가 치환 없는 `"false"`다

#### Scenario: 견본에 없음
- **WHEN** `deploy/.env.example`의 키를 모으면
- **THEN** `API_DOCS_ENABLED`가 없다

#### Scenario: 배포된 서버의 설명서
- **WHEN** 배포 뒤 바깥에서 `https://<도메인>/docs`와 `https://<도메인>/openapi.json`을 열면
- **THEN** 둘 다 404다(사람 확인)

### Requirement: 배포 전 검사
main으로 가는 pull request의 CI는 새 앱 이미지가 지금 main의 데이터 위에서 뜨는지 SHALL 확인한다. 대상 브랜치의 코드로 스키마와 시드 데이터를 만든 DB에 새 코드의 앱 이미지를 띄우고, 로그인 화면이 응답하고 기관·직원·회원·사본·대출의 행 수가 그대로여야 통과한다. 검사는 빈 DB에서만 시작하고, 표가 있는 DB는 바꾸지 않고 MUST 멈춘다. main이 아닌 브랜치로 가는 pull request에서는 돌지 않는다.

#### Scenario: main으로 갈 때만
- **WHEN** CI 설정 파일의 배포 전 검사 작업을 읽으면
- **THEN** 대상 브랜치가 main일 때만 도는 조건이 있다

#### Scenario: 새 이미지가 이전 데이터 위에서 뜸
- **WHEN** 대상 브랜치의 시드 데이터가 있는 DB에 새 이미지를 띄워 로그인 화면이 응답하고 행 수가 같으면
- **THEN** 검사의 종료 코드가 0이다

#### Scenario: 이미지를 만들지 못함
- **WHEN** 앱 이미지 만들기가 실패하면
- **THEN** 종료 코드가 0이 아니고 앱을 띄우지 않는다

#### Scenario: 마이그레이션이 실패함
- **WHEN** 새 마이그레이션이 실패해 로그인 화면이 정해진 횟수 안에 응답하지 않으면
- **THEN** 종료 코드가 0이 아니고 앱 컨테이너의 로그를 보여 준다

#### Scenario: 데이터가 사라짐
- **WHEN** 로그인 화면은 응답하지만 행 수가 띄우기 전과 다르면
- **THEN** 종료 코드가 0이 아니고 달라진 표의 이름과 앞뒤 행 수를 보여 준다

#### Scenario: 빈 DB가 아님
- **WHEN** 표가 있는 DB의 주소로 검사를 시작하면
- **THEN** 마이그레이션과 시드를 넣지 않고 0이 아닌 종료 코드로 끝난다
