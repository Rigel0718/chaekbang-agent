# library/admin-actions Specification

## Purpose
운영 에이전트가 제안하고 같은 기관의 관리자가 확인하면 코드가 실행하는 작업 요청을 정한다. 승인 흐름보다 가벼운 쓰기 단계이고, 첫 종류는 사본 상태 바꾸기(분실·훼손·제적)다.

## Requirements

### Requirement: 작업 요청의 상태
작업 요청은 상태 하나를 MUST 가진다. 값은 `proposed`, `executed`, `cancelled`이고 그 밖의 값은 데이터베이스가 거부한다. 만든 때부터 10분이 지난 `proposed` 요청은 읽을 때 `expired`로 SHALL 보이고 확인할 수 없다. 작업 요청은 종류(`holding_status`), 대상 사본, 바꿀 상태, 제안 때의 사본 상태, 대출을 닫는지, 만든 시각, 만료 시각, 실행한 직원과 실행 시각, 취소 시각을 가진다. 회원의 이름, 회원번호, 전화번호는 작업 요청에 MUST NOT 들어간다.

#### Scenario: 정한 상태만
- **WHEN** 작업 요청의 상태를 `approved`로 저장하면
- **THEN** 데이터베이스가 거부한다

#### Scenario: 만료로 보임
- **WHEN** 10분 1초 전에 만든 `proposed` 작업 요청을 읽으면
- **THEN** 상태는 `expired`다

#### Scenario: 회원 값 없음
- **WHEN** 이름 `카나리아회원`, 회원번호 `CANARY0001`, 전화번호 `01099990000`인 회원이 빌린 책의 분실 작업 요청을 만들고 확인한 뒤 작업 요청 행과 API 응답을 읽으면
- **THEN** 세 값이 어디에도 없다

### Requirement: 사본 상태 작업 제안
사본 상태 작업은 그 기관의 등록번호와 바꿀 상태(`lost`, `damaged`, `withdrawn`)로 SHALL 만든다. 제안은 사본 상태를 바꾸지 않는다. 다음이면 작업 요청을 만들지 않고 오류를 돌려준다.
- 그 기관에 그 등록번호의 사본이 없다
- 사본이 이미 그 상태다
- 대출 중인 사본을 `damaged`나 `withdrawn`으로 바꾸려 한다(먼저 반납해야 한다)

대출 중인 사본을 `lost`로 바꾸는 제안은 대출을 닫는 작업으로 만든다.

#### Scenario: 훼손 제안
- **WHEN** 이용 가능한 사본 `A0001`을 `damaged`로 제안하면
- **THEN** `proposed` 작업 요청이 생기고 사본은 아직 이용 가능이다

#### Scenario: 없는 등록번호
- **WHEN** 그 기관에 없는 등록번호로 제안하면
- **THEN** 오류이고 작업 요청이 생기지 않는다

#### Scenario: 다른 기관의 등록번호
- **WHEN** 다른 기관에만 있는 등록번호로 제안하면
- **THEN** 없는 등록번호와 같은 오류이고 작업 요청이 생기지 않는다

#### Scenario: 이미 그 상태
- **WHEN** 이미 분실인 사본을 `lost`로 제안하면
- **THEN** 오류이고 작업 요청이 생기지 않는다

#### Scenario: 대출 중 훼손
- **WHEN** 대출 중인 사본을 `damaged`로 제안하면
- **THEN** 먼저 반납하라는 오류이고 작업 요청이 생기지 않는다

#### Scenario: 대출 중 분실
- **WHEN** 대출 중인 사본을 `lost`로 제안하면
- **THEN** 대출을 닫는 작업 요청이 생기고 대출과 사본은 아직 그대로다

### Requirement: 작업 확인과 실행
관리자가 `proposed` 작업 요청을 확인하면 코드가 작업을 실행하고 상태를 `executed`로 바꾸는 일을 한 트랜잭션에서 SHALL 마친다. 실행한 직원과 시각을 남긴다. 사본 상태 작업은 사본 상태를 바꾸고, 대출을 닫는 작업이면 그 사본의 반납 안 된 대출에 오늘 날짜로 반납을 기록한 뒤 사본을 `lost`로 둔다. 확인 때 사본 상태가 제안 때와 다르면 409이고 아무것도 바뀌지 않는다. 실행이 실패하면 작업 요청은 `proposed`로 남는다.

#### Scenario: 훼손 실행
- **WHEN** 사본 `A0001`의 `damaged` 작업 요청을 확인하면
- **THEN** 사본은 `damaged`이고 작업 요청은 `executed`이며 실행한 직원과 시각이 있다

#### Scenario: 제적 실행
- **WHEN** 이용 가능한 사본의 `withdrawn` 작업 요청을 확인하면
- **THEN** 사본은 제적이고 장서 목록(상태를 주지 않은 목록)에서 빠진다

#### Scenario: 대출 중 분실 실행
- **WHEN** 대출 중인 사본의 `lost` 작업 요청을 확인하면
- **THEN** 그 대출의 반납일은 오늘이고 사본은 `lost`이며 반납 안 된 대출이 남지 않는다

#### Scenario: 제안 뒤 반납됨
- **WHEN** 대출 중 분실 작업 요청을 만든 뒤 그 책이 반납되고 나서 확인하면
- **THEN** 409이고 사본은 이용 가능, 작업 요청은 `proposed`다

#### Scenario: 만료 뒤 확인
- **WHEN** 만료로 보이는 작업 요청을 확인하면
- **THEN** 409이고 사본 상태가 바뀌지 않는다

### Requirement: 작업 취소
관리자는 `proposed` 작업 요청을 SHALL 취소할 수 있다. 취소하면 상태는 `cancelled`이고 취소 시각을 남기며, 작업은 실행되지 않는다. `executed`나 `cancelled`인 요청, 만료로 보이는 요청의 취소는 409다.

#### Scenario: 취소
- **WHEN** `proposed` 작업 요청을 취소하면
- **THEN** 상태는 `cancelled`이고 사본 상태가 바뀌지 않는다

#### Scenario: 실행한 뒤 취소
- **WHEN** `executed` 작업 요청을 취소하면
- **THEN** 409이고 사본 상태는 실행한 그대로다

### Requirement: 한 번만 실행
같은 작업 요청에 대한 확인·취소 요청이 겹치면 하나만 MUST 반영된다. 먼저 반영된 요청 뒤의 요청은 상태가 맞지 않아 409를 돌려준다.

#### Scenario: 겹친 확인
- **WHEN** 같은 작업 요청에 확인 두 개를 동시에 보내면
- **THEN** 하나는 성공하고 하나는 409이며 사본 상태는 한 번만 바뀐다

#### Scenario: 확인과 취소가 겹침
- **WHEN** 같은 작업 요청에 확인과 취소를 동시에 보내면
- **THEN** 하나만 성공하고 작업 요청의 상태는 `executed`나 `cancelled` 중 하나다

### Requirement: 작업 요청 API
관리자는 `GET /admin-actions/{id}`로 작업 요청 하나를 읽고, `POST /admin-actions/{id}/confirm`으로 확인하며, `POST /admin-actions/{id}/cancel`로 SHALL 취소한다. 읽기 결과는 id, 종류, 상태(만료 포함), 서명, 등록번호, 제안 때의 사본 상태, 바꿀 상태, 대출을 닫는지, 만든 시각, 만료 시각, 실행 시각, 취소 시각이다. 작업 요청을 만드는 API는 없다(운영 에이전트 tool만 만든다).

#### Scenario: 읽기
- **WHEN** 관리자가 자기 기관의 작업 요청을 읽으면
- **THEN** 서명, 등록번호, 지금 상태, 바꿀 상태, 대출을 닫는지, 만료 시각이 있다

#### Scenario: 만드는 경로 없음
- **WHEN** 서버의 경로 목록에서 `/admin-actions`로 시작하는 경로를 모으면
- **THEN** `GET /admin-actions/{id}`, `POST /admin-actions/{id}/confirm`, `POST /admin-actions/{id}/cancel`뿐이다

### Requirement: 작업 요청의 권한과 기관 범위
작업 요청의 읽기, 확인, 취소는 관리자 토큰으로만 SHALL 된다. 키오스크 토큰은 403, 토큰이 없으면 401, 운영자 토큰은 401이다. 다른 기관의 작업 요청은 없는 것과 같이 MUST 404다.

#### Scenario: 키오스크 토큰
- **WHEN** 키오스크 토큰으로 작업 요청을 확인하면
- **THEN** 403이고 작업 요청은 `proposed`다

#### Scenario: 다른 기관
- **WHEN** 기관 A의 관리자가 기관 B의 작업 요청을 읽거나 확인하면
- **THEN** 404이고 기관 B의 사본 상태가 바뀌지 않는다
