## ADDED Requirements

### Requirement: 새 기관 만들기
운영자 스크립트는 기관 이름, 대출 기간(기본 14일), 계정 접두어를 받아 기관 하나, 관리자 계정(`<접두어>-admin`), 키오스크 계정(`<접두어>-kiosk`), 도서관 안내 처음 값을 한 트랜잭션으로 SHALL 만든다. 기관 종류는 작은도서관이다. 운영 방식 옵션(`--loan-mode`)은 없다. 기관 API에는 이 실행 경로가 없다.

#### Scenario: 새 기관
- **WHEN** 이름 `데모 작은도서관`, 접두어 `demo`로 실행하면
- **THEN** 기관 1건, `demo-admin`(관리자)과 `demo-kiosk`(키오스크) 계정이 생기고 두 계정으로 로그인하면 그 기관의 토큰을 받는다

#### Scenario: 대출 기간
- **WHEN** 대출 기간 21로 실행하면
- **THEN** 기관의 기본 대출 기간은 21일이다

#### Scenario: 운영 방식 옵션 없음
- **WHEN** `--loan-mode external`을 붙여 실행하면
- **THEN** 모르는 옵션 오류로 끝나고 기관은 생기지 않는다

## REMOVED Requirements

### Requirement: 기관 만들기
**Reason**: 운영 방식(`loan_mode`)을 없애 모든 기관이 이 시스템에서 대출한다(remove-loan-mode).
**Migration**: 새 요구사항 "새 기관 만들기"가 대신한다. `--loan-mode` 옵션이 빠진다
