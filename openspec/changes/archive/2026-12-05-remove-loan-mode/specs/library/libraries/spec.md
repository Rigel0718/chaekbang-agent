## ADDED Requirements

### Requirement: 기관 정보
시스템은 기관마다 이름, 유형, 기본 대출 기간을 SHALL 보관한다. 운영 방식(외부 대출/자체 대출)은 없고, 모든 기관이 이 시스템에서 대출·반납한다.
- 유형: `small_library` 또는 `bookstore`
- 기본 대출 기간: 1 이상의 일수

로그인한 직원은 자기 기관 정보를 조회할 수 있고, 관리자는 이름·기본 대출 기간을 수정할 수 있다.

#### Scenario: 자기 기관 조회
- **WHEN** 로그인한 직원이 `GET /library`를 호출하면
- **THEN** 자기 기관의 이름, 유형, 기본 대출 기간을 돌려주고 `loan_mode` 키는 없다

#### Scenario: 기본 대출 기간 수정
- **WHEN** 관리자가 `PATCH /library`로 기본 대출 기간을 21로 바꾸면
- **THEN** 바뀐 값을 돌려주고 이후 대출의 반납 예정일 계산에 쓰인다

#### Scenario: 잘못된 대출 기간
- **WHEN** 관리자가 기본 대출 기간을 0으로 바꾸려 하면
- **THEN** 422를 돌려주고 값은 바뀌지 않는다

#### Scenario: 운영 방식 값은 무시
- **WHEN** 관리자가 `PATCH /library` 본문에 `loan_mode`를 `external`로 넣어 보내면
- **THEN** 200이고 그 키는 무시되며 응답에 `loan_mode`가 없다

## REMOVED Requirements

### Requirement: 기관 정보와 운영 방식
**Reason**: 운영 방식(`loan_mode`)을 없애 모든 기관이 이 시스템에서 대출한다(remove-loan-mode).
**Migration**: 새 요구사항 "기관 정보"가 대신한다. API 응답과 PATCH 본문에서 `loan_mode`가 빠진다
