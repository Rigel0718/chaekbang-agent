# platform/operator-auth Specification

## Purpose
TBD - created by archiving change add-operator-dashboard. Update Purpose after archive.

## Requirements

### Requirement: 운영자 계정
시스템은 어느 기관에도 속하지 않는 운영자 계정을 SHALL 보관한다.
- 계정 정보: 로그인 아이디, 비밀번호 해시, 사용 여부
- 로그인 아이디는 운영자 계정 안에서 유일하다. 비밀번호는 원문으로 저장하지 않는다.
- 운영자 계정은 기관 직원 계정과 다른 곳에 둔다. 운영자 계정으로 기관 직원 로그인(`POST /auth/login`)을 할 수 없고, 직원 계정으로 운영자 로그인을 할 수 없다.

#### Scenario: 비밀번호 원문 미저장
- **WHEN** 비밀번호 `operator-pass-1`로 운영자 계정을 만들면
- **THEN** 저장된 운영자 계정 데이터 어디에도 `operator-pass-1`이 들어 있지 않다

#### Scenario: 운영자 계정으로 직원 로그인
- **WHEN** 운영자 아이디와 비밀번호로 `POST /auth/login`을 호출하면
- **THEN** 401이다

#### Scenario: 직원 계정으로 운영자 로그인
- **WHEN** 관리자 직원 아이디와 비밀번호로 `POST /operator/auth/login`을 호출하면
- **THEN** 401이다

### Requirement: 운영자 계정 만들기 스크립트
운영자 계정은 운영자 스크립트 `scripts/create_operator.py`로만 SHALL 만든다. 스크립트는 로그인 아이디를 인자로 받고, 비밀번호는 실행 중에 화면에 보이지 않게 두 번 입력받는다(8자 이상, 두 번이 같아야 함). 같은 아이디의 운영자 계정이 이미 있으면 아무것도 만들지 않고 실패 코드로 끝난다. 계정을 만들거나 끄는 API는 없다.

#### Scenario: 새 운영자 계정
- **WHEN** 아이디 `ops`와 비밀번호를 두 번 같게 넣어 스크립트를 실행하면
- **THEN** 사용 중인 운영자 계정 `ops`가 하나 생기고 그 비밀번호로 운영자 로그인이 된다

#### Scenario: 겹치는 아이디
- **WHEN** 이미 있는 운영자 아이디로 스크립트를 실행하면
- **THEN** 실패 코드로 끝나고 운영자 계정 수가 그대로다

#### Scenario: 짧거나 다른 비밀번호
- **WHEN** 비밀번호를 7자로 넣거나 두 번을 다르게 넣으면
- **THEN** 실패 코드로 끝나고 계정을 만들지 않는다

#### Scenario: 만드는 API 없음
- **WHEN** 서버 OpenAPI의 경로를 확인하면
- **THEN** 운영자 계정을 만들거나 고치는 경로가 없다

### Requirement: 운영자 로그인과 토큰
`POST /operator/auth/login`은 아이디와 비밀번호가 맞고 사용 중인 운영자 계정이면 bearer 토큰과 만료 시각을 SHALL 돌려준다. 토큰 만료 시간은 코드값 12시간이다. 아이디가 없거나, 비밀번호가 틀리거나, 사용 중지된 계정이면 모두 같은 메시지로 401이다. 토큰 원문은 저장하지 않는다.

#### Scenario: 정상 로그인
- **WHEN** 사용 중인 운영자 계정으로 로그인하면
- **THEN** 200이고 토큰과 12시간 뒤의 만료 시각이 오며, 저장된 세션 데이터에 토큰 원문이 없다

#### Scenario: 실패 사유를 나누지 않음
- **WHEN** 없는 아이디, 틀린 비밀번호, 사용 중지된 계정으로 각각 로그인하면
- **THEN** 셋 모두 401이고 메시지가 같다

### Requirement: 운영자 토큰 검증과 로그아웃
운영자 API(`/operator/*`, 로그인 제외)는 운영자 토큰만 MUST 받는다. 토큰이 없거나, 로그아웃했거나, 만료됐거나, 계정이 사용 중지됐거나, 직원 토큰이면 401이다. `GET /operator/auth/me`는 운영자 아이디를 돌려준다. `POST /operator/auth/logout`은 그 토큰의 세션을 끊고 204다. 기관 API는 운영자 토큰을 직원 토큰으로 받지 않아 401이다.

#### Scenario: 내 정보
- **WHEN** 운영자 토큰으로 `GET /operator/auth/me`를 호출하면
- **THEN** 200이고 운영자 아이디가 온다

#### Scenario: 로그아웃한 토큰
- **WHEN** 로그아웃한 운영자 토큰으로 `GET /operator/auth/me`를 호출하면
- **THEN** 401이다

#### Scenario: 만료된 토큰
- **WHEN** 로그인하고 12시간이 지난 운영자 토큰으로 운영자 API를 호출하면
- **THEN** 401이다

#### Scenario: 사용 중지된 계정의 토큰
- **WHEN** 로그인한 뒤 운영자 계정을 사용 중지로 바꾸고 그 토큰으로 운영자 API를 호출하면
- **THEN** 401이다

#### Scenario: 직원 토큰으로 운영자 API
- **WHEN** 관리자 직원 토큰과 키오스크 토큰으로 각각 `GET /operator/libraries`를 호출하면
- **THEN** 둘 다 401이다

#### Scenario: 운영자 토큰으로 기관 API
- **WHEN** 운영자 토큰으로 `GET /library`와 `GET /holdings`를 호출하면
- **THEN** 둘 다 401이다
