## MODIFIED Requirements

### Requirement: 사본 상태
사본 상태는 `available`, `on_loan`, `lost`, `damaged`, `withdrawn`(제적) 중 하나만 MUST 허용한다.
- `on_loan`은 대출과 반납으로만 바뀐다. 파일 등록은 새 사본을 `available`로만 만들고 있는 사본의 상태를 바꾸지 않는다. 사본 수정 API로 `on_loan`을 지정하거나 `on_loan`에서 다른 상태로 바꾸면 409를 돌려준다.
- 관리자는 `available`, `lost`, `damaged`, `withdrawn` 사이에서 상태를 바꿀 수 있다.
- 제적 사본은 빌릴 수 없고 소장 권수에 들어가지 않는다.

#### Scenario: 분실 처리
- **WHEN** 관리자가 `available` 사본을 `PATCH /holdings/{id}`로 `lost`로 바꾸면
- **THEN** 상태가 `lost`가 된다

#### Scenario: 직접 대출 중으로 바꾸기
- **WHEN** 관리자가 사본 상태를 `on_loan`으로 바꾸려 하면
- **THEN** 409를 돌려준다

#### Scenario: 대출 중인 사본의 상태 변경
- **WHEN** 관리자가 `on_loan` 사본을 `lost`로 바꾸려 하면
- **THEN** 409를 돌려주고 반납을 먼저 하라는 메시지를 준다

#### Scenario: 허용되지 않은 상태
- **WHEN** holdings에 상태 `missing`으로 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 제적 처리
- **WHEN** 관리자가 `available` 사본을 `PATCH /holdings/{id}`로 `withdrawn`으로 바꾸면
- **THEN** 상태가 `withdrawn`이 된다

#### Scenario: 파일 등록은 대출 중을 만들지 않음
- **WHEN** 대출 상태 칸이 `대출중`인 행이 든 파일을 적용하면
- **THEN** 그 행의 새 사본은 `available`이고 대출 기록은 생기지 않는다
