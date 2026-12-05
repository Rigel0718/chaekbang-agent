## ADDED Requirements

### Requirement: 파일 등록 권한
관리자는 자기 기관에 도서 목록 파일을 SHALL 올려 도서를 등록할 수 있다. 키오스크는 쓸 수 없다.

#### Scenario: 관리자의 파일 등록
- **WHEN** 관리자가 `POST /holding-imports`로 파일을 올리고 그 기록을 적용하면
- **THEN** 201로 미리 보기가 만들어지고, 적용하면 파일의 새 사본이 등록된다

#### Scenario: 키오스크의 가져오기
- **WHEN** 키오스크 토큰으로 `POST /holding-imports`를 호출하면
- **THEN** 403을 돌려준다

### Requirement: 등록 전 기록 삭제
관리자는 `DELETE /holding-imports/{id}`로 적용 전의 가져오기 기록을 SHALL 지울 수 있다. 지워도 장서는 바뀌지 않는다. 적용한 기록은 409이고 남는다. 권한은 파일 등록과 같다. 다른 기관의 기록은 404다.

#### Scenario: 미리 보기 지우기
- **WHEN** 관리자가 자기 미리 보기 기록을 지우면
- **THEN** 204이고 그 기록은 목록과 단건에서 없으며 장서는 그대로다

#### Scenario: 적용한 기록
- **WHEN** 적용한 기록을 지우려 하면
- **THEN** 409를 돌려주고 기록이 남는다

#### Scenario: 다른 기관과 권한
- **WHEN** 다른 기관의 기록, 키오스크로 지우려 하면
- **THEN** 각각 404, 403이고 기록이 남는다

## MODIFIED Requirements

### Requirement: 사본 값 반영
적용은 `create` 행마다 그 기관에 사본을 SHALL 새로 만든다. 새 사본의 상태는 `available`, 출처는 `imported`이고, 청구기호·자료실·입수 구분·구입가·기증처는 파일 값이다. 파일의 대출 상태 열(`대출중`, `분실`, `제적` 같은 표기)은 인식하는 열이 아니므로 사본 상태에 쓰지 않고 가져오기 기록에도 남기지 않으며, `unknown_status` 표기는 없다.

#### Scenario: 대출 상태 반영
- **WHEN** 대출 상태 칸이 `대출중`인 행과 `제적`인 행이 든 파일을 적용하면
- **THEN** 두 사본 모두 `available`이고, 그 열은 인식한 열 매핑에 없으며 행 목록의 상태 값은 비어 있다

#### Scenario: 없는 열의 기존 값 유지
- **WHEN** 청구기호가 있는 사본의 등록번호를 청구기호 열이 없는 파일로 다시 올려 적용하면
- **THEN** 그 행은 `existing`이고 사본의 청구기호는 그대로다

#### Scenario: 알 수 없는 상태 표기
- **WHEN** 대출 상태 칸이 `수리중`인 행을 올리면
- **THEN** 그 행은 `create`이고 `unknown_status` 표기가 없다

#### Scenario: 파일 값 반영
- **WHEN** 청구기호 `813.6-ㄱ12`, 자료실 `어린이실`인 새 등록번호 행을 적용하면
- **THEN** 새 사본의 청구기호와 자료실이 그 값이고 출처는 `imported`다

## REMOVED Requirements

### Requirement: 가져오기 대상과 권한
**Reason**: 운영 방식(`loan_mode`)을 없애 모든 기관이 이 시스템에서 대출한다(remove-loan-mode).
**Migration**: 새 요구사항 "파일 등록 권한"이 대신한다. 두 운영 방식 시나리오가 "관리자의 파일 등록" 하나가 된다

### Requirement: 미리 보기 삭제
**Reason**: 운영 방식(`loan_mode`)을 없애 모든 기관이 이 시스템에서 대출한다(remove-loan-mode).
**Migration**: 새 요구사항 "등록 전 기록 삭제"가 대신한다. "자체 대출 기관의 미리 보기 지우기"는 "미리 보기 지우기"와 같아서 빠진다
