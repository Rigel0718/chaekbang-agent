## ADDED Requirements

### Requirement: 불러올 때의 상태로 보여 줌
불러올 때 책 값은 저장하지 않고 MUST 그때의 DB 값으로 만든다(서명·저자·서가·청구기호·대출 가능·대출 중 수). 대출 상태 갱신 시각은 없다. 대출 중이 된 책은 그대로 보이고, 추천할 수 없게 된 책(사본이 모두 제적·분실·파손)은 보이지 않는다. 불러오기는 읽기만 하고 줄을 지우지 않는다.

#### Scenario: 대출 상태가 바뀜
- **WHEN** 담은 뒤 그 책의 마지막 사본이 대출되고 `GET /basket`을 부르면
- **THEN** 그 책은 대출 가능 0권, 대출 중 1권으로 나온다

#### Scenario: 소장에서 빠짐
- **WHEN** 담은 뒤 그 책의 사본이 모두 제적되고 `GET /basket`을 부르면
- **THEN** 그 책은 나오지 않는다

#### Scenario: 다시 소장이 되면 돌아옴
- **WHEN** 위 책의 사본을 다시 대출 가능으로 바꾸고 3시간 안에 `GET /basket`을 부르면
- **THEN** 그 책이 다시 나온다

#### Scenario: 갱신 시각 없음
- **WHEN** 책을 담고 불러온 줄의 키를 모으면
- **THEN** `status_synced_at`이 없다

## REMOVED Requirements

### Requirement: 지금 상태로 보여 줌
**Reason**: 운영 방식(`loan_mode`)을 없애 모든 기관이 이 시스템에서 대출한다(remove-loan-mode).
**Migration**: 새 요구사항 "불러올 때의 상태로 보여 줌"이 대신한다. 외부 대출 기관의 갱신 시각이 빠진다
