# platform/deployment

## MODIFIED Requirements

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

## ADDED Requirements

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
