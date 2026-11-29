# Spec Delta

## ADDED Requirements

### Requirement: 덤프에서 복원 가능
DB의 생성 열·제약·인덱스가 쓰는 우리 SQL 함수는 안에서 부르는 우리 함수를 스키마 이름까지 적어 MUST 부른다. `pg_dump`로 받은 백업은 검색 경로가 빈 상태의 `pg_restore`로 그대로 복원된다. 저장된 찾기 키의 값은 바뀌지 않는다.

#### Scenario: 검색 경로가 빈 상태의 찾기 키
- **WHEN** 마이그레이션을 최신으로 적용한 DB에서 `search_path`를 비우고 공식 서지를 넣으면
- **THEN** 오류 없이 들어가고 찾기 키는 검색 경로가 있을 때와 같다

#### Scenario: 백업 복원
- **WHEN** 데이터가 있는 DB를 `pg_dump -Fc`로 받아 빈 DB에 `pg_restore --exit-on-error`로 넣으면
- **THEN** 끝까지 복원되고 건수가 같다 (확인 절차로 본다)
