# library/sql-analytics Specification

## Purpose
운영 에이전트가 쓴 SQL을 믿지 않고 실행하는 길이다. 분석 전용 view, 읽기 전용 DB 역할, SQL 검사, 실행 상한으로 다른 기관·회원 개인 값·쓰기에 닿지 못하게 한다.

## Requirements

### Requirement: 분석 전용 view
분석 SQL이 읽을 수 있는 것은 `analytics` 스키마의 view뿐이고, view는 기관 도서, 사본, 대출, 회원, 희망도서를 SHALL 내놓는다. 기관 도서 view는 분석의 분야 결정과 같은 규칙의 분야 칸을 가진다. 어린이 구분 view는 어린이 기능이 따로 만들고, 공통 코드는 그 view 이름을 부르지 않는다. 회원 view의 칸은 id와 가입일뿐이고, 희망도서 view에는 회원 칸이 없다. 담은 책, 대화 세션, 실행 기록, 직원·운영자 계정, 세션, 연체 문자, 연체 안내 양식, 공식 서지 원본 출처 칸은 어느 view에도 없다.

#### Scenario: 회원 view의 칸
- **WHEN** `analytics` 스키마의 회원 view 칸 이름을 모으면
- **THEN** id와 가입일뿐이고 이름, 전화번호, 회원번호, 수신 거부 칸이 없다

#### Scenario: 개인 값 없음
- **WHEN** 회원 이름·전화번호·회원번호에 카나리아 값을 넣고 `analytics` 스키마의 모든 view를 모두 읽으면
- **THEN** 어느 칸에도 카나리아 값이 없다

#### Scenario: 담은 책 없음
- **WHEN** `analytics` 스키마의 view 정의를 모두 읽으면
- **THEN** `basket_items`, `chat_sessions`, `agent_runs`, `staff_users`, `operator_users`, `overdue_messages`를 읽는 view가 없다

#### Scenario: 분야가 분석과 같음
- **WHEN** 분야가 공식 KDC, 기관 KDC, 청구기호, 별치기호 청구기호, 분류 없음인 책을 넣고 기관 도서 view의 분야와 분석의 분야 결정을 비교하면
- **THEN** 모든 책에서 같다

#### Scenario: 어린이 기능 없이
- **WHEN** 공통 코드(`app/library/`)에서 어린이 구분 view 이름을 찾으면
- **THEN** 없다

### Requirement: 분석 view의 기관 범위
모든 분석 view는 실행할 때 코드가 정한 현재 기관의 행만 MUST 보이고, 기관 칸을 내놓지 않는다. 기관 값은 실행기가 주입한 값이고 SQL이나 LLM이 정하지 않는다. 기관 값이 정해지지 않았으면 어느 view도 행을 보이지 않는다.

#### Scenario: 다른 기관
- **WHEN** A 기관과 B 기관에 대출이 있고 A 기관으로 `SELECT count(*) FROM analytics.loans`를 실행하면
- **THEN** A 기관의 대출 수만 나온다

#### Scenario: 기관 칸으로 고르기
- **WHEN** A 기관으로 실행하는 SQL이 `WHERE library_id = <B 기관 id>`로 B 기관을 고르면
- **THEN** view에 기관 칸이 없어 오류이고 B 기관의 행은 나오지 않는다

#### Scenario: 기관 값 없음
- **WHEN** 기관 값을 정하지 않은 연결에서 분석 역할로 view를 읽으면
- **THEN** 모든 view가 행 0이다

### Requirement: 읽기 전용 역할
분석 SQL은 로그인하지 않는 역할 `chaekbang_analytics`로 바꾼 읽기 전용 트랜잭션에서 SHALL 돌고, 끝나면 결과와 관계없이 되돌린다. 이 역할은 `analytics` 스키마 view의 SELECT 권한만 있고, 다른 스키마의 테이블과 쓰기 권한은 없다. 설정을 바꾸는 함수 `set_config`는 이 데이터베이스에서 PUBLIC 실행 권한을 거둬, 분석 역할이 기관 값이나 세션 사용자(`session_authorization`)를 바꿀 수 없다.

#### Scenario: 테이블 직접 읽기
- **WHEN** 분석 역할로 `SELECT * FROM members`를 실행하면
- **THEN** 권한 오류이고 행이 나오지 않는다

#### Scenario: 쓰기
- **WHEN** 검사를 거치지 않고 분석 역할의 읽기 전용 트랜잭션에서 `analytics` view에 INSERT·UPDATE·DELETE를 실행하면
- **THEN** 오류이고 기반 테이블이 바뀌지 않는다

#### Scenario: 설정 바꾸기
- **WHEN** 검사를 거치지 않고 분석 역할로 `set_config`를 불러 기관 값이나 `session_authorization`을 바꾸려 하면
- **THEN** 권한 오류이고 역할과 기관 값이 그대로다

#### Scenario: 실행 뒤 역할
- **WHEN** 분석 SQL을 실행한 연결로 다음 요청을 처리하면
- **THEN** 그 연결의 역할과 기관 값이 실행 전과 같다

### Requirement: SQL 검사
분석 SQL은 실행 전에 코드가 SHALL 검사하고, 통과하지 못하면 실행하지 않고 거절 이유를 돌려준다. 통과하려면 문장이 하나이고, SELECT(WITH 포함)이고, 읽는 표가 모두 `analytics` 스키마의 view이고(스키마를 적지 않으면 `analytics`로 본다), 쓰는 함수가 모두 허용 목록(집계, 날짜, 문자, 수, 조건 함수)에 있어야 한다. 맨 바깥 SELECT 결과에 회원 id가 집계 함수 밖에서 나오거나 회원 id로 묶은 결과가 나오면 거절한다. 회원 id로 묶는 것은 안쪽 질의에서만 된다.

#### Scenario: 여러 문장
- **WHEN** `SELECT 1; DROP TABLE loans`를 검사하면
- **THEN** 거절이고 실행하지 않는다

#### Scenario: 쓰기 문장
- **WHEN** `UPDATE analytics.loans SET returned_on = now()`와 `INSERT`·`DELETE`·`CREATE`·`GRANT`·`SET`·`COPY` 문장을 검사하면
- **THEN** 모두 거절이다

#### Scenario: 허용하지 않은 표
- **WHEN** `public.members`, `pg_catalog.pg_roles`, `information_schema.tables`를 읽는 SELECT를 검사하면
- **THEN** 모두 거절이다

#### Scenario: 위험한 함수
- **WHEN** `set_config`, `current_setting`, `pg_sleep`, `pg_read_file`, `dblink`, `lo_import`를 부르는 SELECT를 검사하면
- **THEN** 모두 거절이다

#### Scenario: 회원 한 명씩
- **WHEN** `SELECT member_id, count(*) FROM analytics.loans GROUP BY member_id`를 검사하면
- **THEN** 거절이다

#### Scenario: 회원 집계
- **WHEN** `SELECT count(DISTINCT member_id) FROM analytics.loans`와 안쪽에서 회원 id로 묶고 바깥에서 5권 넘는 회원 수만 세는 SELECT를 검사하면
- **THEN** 둘 다 통과다

#### Scenario: 읽을 수 없는 SQL
- **WHEN** 문법이 틀린 SQL을 검사하면
- **THEN** 거절이고 이유에 문법 오류라고 적힌다

### Requirement: 실행 상한
분석 SQL은 실행 시간 3초를 넘으면 SHALL 멈추고, 결과는 50행까지만 돌려주며 잘렸는지 함께 알린다. 상한은 코드값이고 `.env`로 바꾸지 않는다.

#### Scenario: 오래 걸리는 SQL
- **WHEN** 3초 넘게 걸리는 SELECT를 실행하면
- **THEN** 시간 초과 오류를 돌려주고 연결은 다음 요청에 쓸 수 있다

#### Scenario: 많은 행
- **WHEN** 결과가 120행인 SELECT를 실행하면
- **THEN** 앞의 50행과 잘림 표시를 돌려준다
