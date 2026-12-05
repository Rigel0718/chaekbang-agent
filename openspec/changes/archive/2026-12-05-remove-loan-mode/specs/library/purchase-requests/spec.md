## ADDED Requirements

### Requirement: 구매 요청서 초안 만들기
관리자는 `POST /purchase-requests`로 자기 기관의 구매 요청서 초안을 SHALL 만들 수 있다. 요청서 값은 제목(필수, 40자 이내), 납품처 이름(선택, 50자 이내), 메모(선택, 200자 이내), 항목 목록이다. 새 요청서의 상태는 `draft`다. 기관은 토큰으로 정한다. 키오스크는 이 기능의 모든 경로에서 403이다.

#### Scenario: 정상 만들기
- **WHEN** 관리자가 제목 `12월 보충 구매`와 항목 2개로 `POST /purchase-requests`를 호출하면
- **THEN** 201과 함께 상태 `draft`인 요청서를 돌려준다

#### Scenario: 제목 누락
- **WHEN** 제목 없이, 또는 41자 제목으로 만들면
- **THEN** 422를 돌려주고 요청서는 생기지 않는다

#### Scenario: 키오스크
- **WHEN** 키오스크 토큰으로 구매 요청서 경로 중 하나를 호출하면
- **THEN** 403이다

### Requirement: 대출 수 인기 후보
구매 후보는 인기 후보를 최대 10줄 SHALL 준다. 줄은 서명, 저자, ISBN과 근거 숫자이고 ISBN 없는 책은 빠진다. 모든 기관이 고른 기간(기본 최근 90일)의 대출 수 순위로 대출 수와 지금 사본 수·대출 중 수를 준다. 인기 근거는 기간 대출 수(`loan_count`) 하나이고 가져온 파일 기준 근거(`imported_status`)는 없다. 분야별 장서 권수와 분야별 권당 대출도 준다.

#### Scenario: 인기 후보
- **WHEN** 최근 90일에 5번 빌린 책이 있는 기관에서 후보를 조회하면
- **THEN** 그 책이 인기 후보에 대출 수 5, 사본 수, 대출 중 수와 함께 있고 근거는 `loan_count`다

#### Scenario: 대출 없는 기관
- **WHEN** 대출 행이 없고 대출 중(`on_loan`) 사본만 있는 기관에서 후보를 조회하면
- **THEN** 인기 후보는 비어 있고 결과에 마지막 가져오기 시각이 없다

#### Scenario: ISBN 없는 인기 책
- **WHEN** 가장 많이 빌린 책에 ISBN이 없으면
- **THEN** 그 책은 인기 후보에 없다

## REMOVED Requirements

### Requirement: 요청서 만들기
**Reason**: 운영 방식(`loan_mode`)을 없애 모든 기관이 이 시스템에서 대출한다(remove-loan-mode).
**Migration**: 새 요구사항 "구매 요청서 초안 만들기"가 대신한다. 외부 대출 기관 시나리오만 빠진다

### Requirement: 인기 후보
**Reason**: 운영 방식(`loan_mode`)을 없애 모든 기관이 이 시스템에서 대출한다(remove-loan-mode).
**Migration**: 새 요구사항 "대출 수 인기 후보"가 대신한다. 외부 대출 기관의 `imported_status` 근거와 마지막 가져오기 시각이 빠진다
