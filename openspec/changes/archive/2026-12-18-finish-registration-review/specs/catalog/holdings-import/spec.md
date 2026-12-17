# Spec Delta

## ADDED Requirements

### Requirement: 머리글 인식
시스템은 머리글의 흔한 표기를 같은 열로 MUST 인식하고, 머리글 위에 제목 줄이 있어도 머리글 행을 찾는다. 어느 열이 꼭 있어야 하는지는 파일을 받는 쪽(등록 후보의 "파일로 후보 더하기")이 정하고, 나머지 열은 있으면 쓰고 없으면 넘어간다. 관리자가 열을 직접 지정하는 길은 없다. 열을 찾지 못하면 파일의 머리글을 고쳐 다시 올린다.

#### Scenario: 다른 머리글 표기
- **WHEN** 머리글이 `자료번호`, `도서명`, `지은이`인 파일을 올리면
- **THEN** 등록번호, 서명, 저자 열로 인식한다

#### Scenario: 머리글 위의 제목 줄
- **WHEN** 첫 두 줄이 보고서 제목과 빈 줄이고 세 번째 줄이 머리글인 파일을 올리면
- **THEN** 세 번째 줄을 머리글로 인식한다

## MODIFIED Requirements

### Requirement: 인식하지 못한 열은 저장하지 않음
시스템은 인식한 열의 값만 MUST 저장한다. 파일에 대출자 이름이나 연락처 같은 열이 있어도 등록 후보를 포함해 어떤 테이블에도 남기지 않는다.

#### Scenario: 대출자 열이 있는 파일
- **WHEN** `대출자` 열에 이름이 들어 있는 파일을 올리고 등록하면
- **THEN** 등록 후보와 사본 어디에도 그 이름이 없다

### Requirement: ISBN 정규화
시스템은 파일의 ISBN을 13자리로 MUST 정규화한다. 하이픈, ISBN-10, 엑셀 숫자 셀 표기를 받는다. 정규화할 수 없는 값은 행을 버리지 않고 ISBN을 비운 채 받는다.

#### Scenario: ISBN-10
- **WHEN** ISBN 칸이 올바른 ISBN-10 `0-8044-2957-X`이면
- **THEN** 같은 책의 13자리 ISBN으로 인식한다

#### Scenario: 엑셀 숫자 셀
- **WHEN** xlsx의 ISBN 칸이 문자열이 아니라 숫자 9780306406157이면
- **THEN** `9780306406157`로 인식한다

#### Scenario: 잘못된 ISBN
- **WHEN** ISBN 칸의 체크 디지트가 틀리면
- **THEN** 그 행은 ISBN이 빈 채 받아진다

### Requirement: 도서 찾기와 만들기
등록할 때 시스템은 후보의 도서를 로그인한 기관의 기관 도서 안에서 ISBN으로 MUST 찾고, ISBN이 없으면 ISBN 없는 기관 도서 중 공백을 정리한 서명·저자가 같은 도서를 찾는다. 찾지 못하면 새 기관 도서를 만들고, 같은 ISBN의 공식 서지가 있으면 연결한다. 이미 있는 기관 도서의 필드는 입력 값으로 덮어쓰지 않고 빈 필드만 채운다. 관리자가 고친 소개만 예외로 덮어쓴다(catalog/registration-candidates). 입력 값은 공식 서지에 쓰지 않는다.

#### Scenario: ISBN으로 기존 도서 사용
- **WHEN** 이미 있는 ISBN의 후보를 서명을 다르게 적어 등록하면
- **THEN** 기존 도서를 쓰고 그 서명은 바뀌지 않는다

#### Scenario: ISBN 없는 책의 재사용
- **WHEN** ISBN 없는 도서 `마을 이야기`(저자 `김주민`)가 있고 서명 `마을  이야기`, 저자 `김주민`인 ISBN 없는 후보를 등록하면
- **THEN** 새 도서를 만들지 않고 그 도서를 쓴다

#### Scenario: 다른 기관의 같은 서명·저자
- **WHEN** B 기관에 ISBN 없는 도서 `마을 이야기`(저자 `김주민`)가 있고 A 기관이 같은 서명·저자의 ISBN 없는 후보를 등록하면
- **THEN** A 기관에 새 기관 도서가 만들어지고 B 기관의 도서는 바뀌지 않는다

#### Scenario: 공식 서지가 있는 ISBN
- **WHEN** 공식 서지에 있는 ISBN의 후보를 등록하면
- **THEN** 새 기관 도서가 그 공식 서지에 연결되고 공식 서지는 바뀌지 않는다

#### Scenario: 공식 서지가 없어도 적용
- **WHEN** 공식 서지에 없고 정보도 찾지 못한 ISBN의 후보를 입력한 정보로 등록하면
- **THEN** 연결 없는 기관 도서와 사본이 만들어지고 books 행은 늘어나지 않는다

#### Scenario: 빈 필드 채우기
- **WHEN** 출판사가 빈 기존 도서의 후보에 출판사 값이 있으면
- **THEN** 그 도서의 출판사가 채워진다

### Requirement: 사본 값 반영
등록은 후보마다 그 기관에 사본을 SHALL 하나 새로 만든다. 새 사본의 상태는 `available`이고, 청구기호·자료실·입수 구분·구입가·기증처는 후보의 값이다. 파일로 더한 후보의 출처는 `imported`다. 이미 있는 사본은 바꾸지 않는다. 파일의 대출 상태 열(`대출중`, `분실`, `제적` 같은 표기)은 인식하는 열이 아니므로 사본 상태에 쓰지 않고 후보에도 남기지 않는다.

#### Scenario: 대출 상태 반영
- **WHEN** 대출 상태 칸이 `대출중`인 행과 `제적`인 행이 든 파일을 올려 등록하면
- **THEN** 두 사본 모두 `available`이고 후보의 응답에 대출 상태 값이 없다

#### Scenario: 없는 열의 기존 값 유지
- **WHEN** 청구기호가 있는 사본의 등록번호를 청구기호 열이 없는 파일로 다시 올려 등록하면
- **THEN** 그 행은 후보가 되지 않고 사본의 청구기호는 그대로다

#### Scenario: 알 수 없는 상태 표기
- **WHEN** 대출 상태 칸이 `수리중`인 행을 올려 등록하면
- **THEN** 새 사본은 `available`이다

#### Scenario: 파일 값 반영
- **WHEN** 청구기호 `813.6-ㄱ12`, 자료실 `어린이실`인 새 등록번호 행을 올려 등록하면
- **THEN** 새 사본의 청구기호와 자료실이 그 값이고 출처는 `imported`다

#### Scenario: 파일에 없는 사본은 그대로
- **WHEN** 사본 10권이 있는 기관이 새 등록번호 2개만 든 파일을 올려 등록하면
- **THEN** 기존 10권의 상태와 값은 그대로이고 사본은 12권이다

### Requirement: 입수 구분 인식
시스템은 수입구분 열의 표기를 `purchased`나 `donated`로 MUST 인식한다. 수입구분이 없거나 알 수 없는 표기이면 기증처 값이 있을 때 `donated`, 없으면 `unknown`이다. 가격 값은 `purchased` 사본의 구입가로만 쓴다.

#### Scenario: 입수 구분 열이 없는 파일
- **WHEN** 수입구분 열과 기증처 열이 없는 파일을 올려 등록하면
- **THEN** 사본의 입수 구분은 `unknown`이다

#### Scenario: 기증처 없는 기증 사본
- **WHEN** 수입구분이 `기증`이고 기증처가 빈 행을 올려 등록하면
- **THEN** 오류 없이 입수 구분이 `donated`인 사본이 만들어진다

#### Scenario: ISBN 없는 매입 사본
- **WHEN** 수입구분이 `구입`이고 ISBN이 빈 행을 올려 등록하면
- **THEN** 오류 없이 `purchased` 사본이 만들어진다

#### Scenario: 가격 없는 매입 사본
- **WHEN** 수입구분이 `구입`이고 가격이 빈 행을 올려 등록하면
- **THEN** 오류 없이 구입가가 빈 `purchased` 사본이 만들어진다

## REMOVED Requirements

### Requirement: 필수 열과 머리글 인식
**Reason**: 등록 후보는 도서명이나 ISBN 열 하나면 받으므로 필수 열 세 가지가 없다.
**Migration**: 머리글을 읽는 규칙은 "머리글 인식"이, 꼭 있어야 하는 열은 catalog/registration-candidates의 "파일로 후보 더하기"가 정한다.

### Requirement: 열 직접 지정
**Reason**: 예전 파일 등록만 쓰던 기능이다.
**Migration**: 파일의 머리글을 흔한 표기(등록번호, 도서명, 저자 등)로 고쳐 올린다.

### Requirement: 행 분류
**Reason**: 미리 보기가 없어진다. 등록 후보가 이 일을 대신한다.
**Migration**: 이미 소장했거나 겹친 등록번호는 "파일로 후보 더하기"가 수로 알리고, 모자란 값은 후보의 이유로 보인다.

### Requirement: 미리 보기와 적용
**Reason**: `/holding-imports`를 없앤다. 등록 후보가 이 일을 대신한다.
**Migration**: `POST /registration-candidates/file`로 올리고 확인한 뒤 `POST /registration-candidates/register`로 등록한다.

### Requirement: 가져오기 기록 조회
**Reason**: `holding_imports` 테이블과 기록을 없앤다.
**Migration**: 배포 전 백업에만 남는다. 등록한 책과 등록일은 [도서 목록]에서 본다.

### Requirement: 파일 등록 권한
**Reason**: `/holding-imports`를 없앤다.
**Migration**: 권한은 catalog/registration-candidates의 "후보의 기관 분리와 권한"을 따른다.

### Requirement: 등록 전 기록 삭제
**Reason**: 미리 보기 기록이 없어진다.
**Migration**: 등록하지 않은 책은 `DELETE /registration-candidates`로 지운다.
