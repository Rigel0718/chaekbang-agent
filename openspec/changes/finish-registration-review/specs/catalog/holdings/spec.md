# Spec Delta

## MODIFIED Requirements

### Requirement: 입수 구분
사본마다 입수 구분(`acquisition_type`)을 MUST 기록한다. 값은 `purchased`(매입·공식 납품), `donated`(기증), `unknown`(알 수 없음) 세 가지다. `unknown`은 등록 후보의 등록에서만 생기고, 사본 등록 API(`POST /holdings`)에서는 422로 거부한다. 같은 책이라도 기관마다, 사본마다 입수 경로가 다를 수 있으므로 입수 구분은 도서가 아니라 사본에 둔다.
- **매입·납품 사본(`purchased`)**
  - 구입가(`purchase_price`)가 필수다. 0 이상의 정수(원 단위)이고, 실제로 산 가격이라 도서의 정가와 다를 수 있다.
  - ISBN이 있는 도서로만 등록할 수 있다.
  - 기증처는 둘 수 없다.
- **기증 사본(`donated`)**
  - 기증처(`donor`, 선택)를 적을 수 있다. 예: "주민 기증", "OO초등학교 학부모회"
  - 구입가는 둘 수 없다.
  - ISBN이 없는 도서로도 등록할 수 있다. 도서의 필수 항목(제목·저자)만 있으면 된다.
- **입수 구분을 모르는 사본(`unknown`)**
  - 구입가와 기증처를 둘 수 없다. 관리자가 사본을 수정해 `purchased`나 `donated`로 바꿀 수 있다.
- **가져온 사본의 예외**: 출처가 `imported`인 `purchased` 사본은 구입가나 ISBN이 없어도 된다. 오류가 아니라 빠진 정보로 표기한다.
- 사본을 수정해 입수 구분이나 구입가·기증처를 바꿀 때도 같은 규칙을 따른다. 가져온 사본의 예외는 이미 `purchased`인 가져온 사본을 수정할 때만 유지한다. 다른 구분에서 `purchased`로 바꿀 때는 적용하지 않는다.

#### Scenario: 기증 사본 등록
- **WHEN** 관리자가 ISBN이 없는 도서로 입수 구분 `donated`, 기증처 "주민 기증"인 사본을 등록하면
- **THEN** 201과 함께 구입가가 비어 있는 기증 사본을 돌려준다

#### Scenario: 구입가 없는 매입 사본
- **WHEN** 관리자가 입수 구분 `purchased`로 구입가 없이 사본을 등록하면
- **THEN** 422를 돌려주고 사본을 저장하지 않는다

#### Scenario: ISBN 없는 도서로 매입 사본
- **WHEN** 관리자가 ISBN이 없는 도서로 입수 구분 `purchased`, 구입가 12000인 사본을 등록하면
- **THEN** 422를 돌려주고 ISBN을 먼저 채우라는 메시지를 준다

#### Scenario: 기증 사본에 구입가
- **WHEN** 관리자가 입수 구분 `donated`에 구입가를 함께 보내면
- **THEN** 422를 돌려준다

#### Scenario: 입수 구분 규칙 직접 저장
- **WHEN** holdings에 입수 구분 `purchased`이면서 구입가가 비어 있는 행이나, `donated`이면서 구입가가 있는 행을 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 직접 등록의 unknown
- **WHEN** 관리자가 입수 구분 `unknown`으로 `POST /holdings`를 호출하면
- **THEN** 422를 돌려준다

#### Scenario: unknown을 기증으로 수정
- **WHEN** 관리자가 `unknown` 사본을 `PATCH /holdings/{id}`로 `donated`로 바꾸면
- **THEN** 입수 구분이 `donated`가 된다

#### Scenario: 가져온 매입 사본의 구입가 채우기
- **WHEN** ISBN 없는 도서의 가져온 `purchased` 사본에 `PATCH /holdings/{id}`로 구입가만 보내면
- **THEN** 구입가가 저장되고 `missing_fields`에는 `isbn`만 남는다

#### Scenario: 가져온 unknown 사본을 매입으로 수정
- **WHEN** ISBN 없는 도서의 가져온 `unknown` 사본을 구입가와 함께 `purchased`로 바꾸면
- **THEN** 422를 돌려준다

#### Scenario: 가져온 매입 사본의 구입가 없음 직접 저장
- **WHEN** holdings에 출처 `imported`, 입수 구분 `purchased`, 구입가가 빈 행을 직접 저장하면
- **THEN** 데이터베이스가 받아들인다

### Requirement: 사본 상태
사본 상태는 `available`, `on_loan`, `lost`, `damaged`, `withdrawn`(제적) 중 하나만 MUST 허용한다.
- `on_loan`은 대출과 반납으로만 바뀐다. 등록 후보의 등록은 새 사본을 `available`로만 만들고 있는 사본의 상태를 바꾸지 않는다. 사본 수정 API로 `on_loan`을 지정하거나 `on_loan`에서 다른 상태로 바꾸면 409를 돌려준다.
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
- **WHEN** 대출 상태 칸이 `대출중`인 행이 든 파일을 올려 등록하면
- **THEN** 그 행의 새 사본은 `available`이고 대출 기록은 생기지 않는다
