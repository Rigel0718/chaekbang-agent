# Spec Delta

## MODIFIED Requirements

### Requirement: 마이그레이션으로 스키마 생성
시스템은 빈 PostgreSQL 데이터베이스에 마이그레이션을 적용하면 테이블 34개(libraries, staff_users, staff_sessions, operator_users, operator_sessions, books, book_contributors, official_book_embeddings, library_books, library_book_audiences, holdings, holding_imports, members, member_sessions, loans, agent_runs, agent_steps, chat_sessions, chat_messages, recommendation_events, library_guides, library_opening_hours, library_closures, library_guide_entries, book_embeddings, curations, curation_items, book_requests, purchase_requests, purchase_request_items, basket_items, admin_actions, overdue_message_batches, overdue_messages)와 문자열 유사도 확장, 벡터 확장, 한글 자모 분해 SQL 함수, chat_messages의 책 표시 칸과 책 id 칸, books와 library_books의 서명·저자 찾기 키 열, library_books의 저자 키 열, books의 시리즈 키 열을 모두 생성 SHALL 하고, 되돌린 뒤 다시 적용할 수 있어야 한다. 자모 분해 SQL 함수는 코드의 자모 분해 규칙과 같은 결과를 낸다. 찾기 키 열은 DB가 서명·저자에서 계산하는 생성 열이라 코드가 쓰지 않는다. 저자 키 열은 코드가 저장할 때 계산하는 열이고 비워 둘 수 없다(빈 목록은 된다). 시리즈 키 열은 코드가 저장할 때 계산하는 열이고 주지 않으면 빈 목록이다. chat_messages의 책 id 칸은 코드가 저장할 때 정하는 기관 도서 id 목록이고 비워 둘 수 없으며 주지 않으면 빈 목록이다. official_book_embeddings와 book_embeddings의 벡터 열은 1024차원이고 종류 칸은 비어 있을 수 없다. official_book_embeddings는 같은 공식 서지·모델 이름·텍스트 버전·종류의 행을, book_embeddings는 같은 기관 도서·모델 이름·텍스트 버전·종류의 행을 하나만 둘 수 있다. book_contributors는 같은 공식 서지에 같은 순서의 행을 하나만 둘 수 있고 이름과 이름 맞춤 키는 비어 있을 수 없다. curation_items는 같은 기관의 큐레이션과 기관 도서만 가리킨다. members의 전화번호 칸은 비어 있을 수 있고 같은 기관 안에서 같은 번호를 하나만 둘 수 있다. member_sessions는 같은 기관의 회원만 가리키고 회원을 지우면 함께 지워진다. basket_items는 같은 기관의 회원과 기관 도서만 가리키고, 같은 회원·같은 기관 도서의 행을 하나만 둘 수 있으며, 회원이나 기관 도서를 지우면 함께 지워진다. libraries의 연체 안내 양식 칸은 비어 있을 수 있고(기본 양식을 씀), 값이 있으면 1~300자다. book_requests의 서명과 서명 맞춤 키는 비어 있을 수 없고 회원 칸과 구매 요청서 칸은 비어 있을 수 있으며, 구매 요청서 칸은 같은 기관의 요청서만 가리킨다. purchase_request_items는 같은 기관의 요청서만 가리키고, 같은 요청서에 같은 ISBN을 하나만 둘 수 있으며, 권수는 1~10이고 금액 칸은 0 이상이다. operator_users의 로그인 아이디는 비어 있을 수 없고 운영자 계정 안에서 유일하다. operator_sessions는 운영자 계정만 가리키고 토큰 해시는 유일하다. admin_actions는 같은 기관의 사본만 가리키고 사본을 지우면 함께 지워지며, 바꿀 상태는 분실·훼손·제적 중 하나이고 대출을 닫는 작업은 분실뿐이다. members의 문자 수신 거부 칸은 비어 있을 수 없고 주지 않으면 꺼짐이다. overdue_message_batches는 한 기관에 `pending_approval`이나 `approved`인 행을 하나만 둘 수 있다. overdue_messages는 같은 기관의 묶음과 대출만 가리키고, 같은 묶음에 같은 대출을 하나만 둘 수 있으며, 묶음을 지우면 함께 지워진다.

#### Scenario: 빈 DB에 upgrade
- **WHEN** 빈 데이터베이스에 `alembic upgrade head`를 실행하면
- **THEN** 34개 테이블과 문자열 유사도 확장, 벡터 확장, 자모 분해 함수가 모두 존재한다

#### Scenario: downgrade 후 재적용
- **WHEN** `alembic downgrade base` 후 다시 `alembic upgrade head`를 실행하면
- **THEN** 오류 없이 같은 테이블 구성이 만들어진다

#### Scenario: 모델과 마이그레이션 일치
- **WHEN** 마이그레이션을 적용한 DB와 코드의 모델 정의를 비교하면
- **THEN** 자동 생성할 차이(autogenerate diff)가 없다

#### Scenario: 대화 메시지의 책 표시 칸
- **WHEN** 마이그레이션을 적용한 DB의 chat_messages 열을 확인하면
- **THEN** 비어 있을 수 있는 책 표시 칸이 있고, 기존 행의 값은 비어 있다

#### Scenario: 대화 메시지의 책 id 칸
- **WHEN** 메시지 행이 있는 DB에 마이그레이션을 적용한 뒤 chat_messages 열을 확인하면
- **THEN** 비어 있을 수 없는 책 id 칸이 있고, 기존 행의 값은 빈 목록이다

#### Scenario: 찾기 키 열의 자동 계산
- **WHEN** 기관 도서의 서명을 고치면
- **THEN** 그 행의 서명 찾기 키가 코드 규칙으로 계산한 새 서명의 키와 같다

#### Scenario: 자모 분해 규칙 일치
- **WHEN** 겹받침, 이중 모음, 조합 중인 자모, 영문, 숫자가 섞인 문자열들을 코드 규칙과 SQL 함수로 각각 분해하면
- **THEN** 모든 문자열에서 결과가 같다

#### Scenario: 안내 테이블의 저장 계층 규칙
- **WHEN** library_opening_hours에 닫는 시각이 여는 시각보다 앞인 행을, library_closures에 같은 기관·같은 날짜 행 두 개를 직접 저장하려 하면
- **THEN** 데이터베이스가 둘 다 거부한다

#### Scenario: 임베딩 테이블의 저장 계층 규칙
- **WHEN** book_embeddings에 같은 기관 도서·모델 이름·텍스트 버전·종류의 행 두 개를, 1024차원이 아닌 벡터를, 종류가 빈 행을 직접 저장하려 하면
- **THEN** 데이터베이스가 셋 다 거부한다

#### Scenario: 종류가 다른 기관 도서 벡터
- **WHEN** book_embeddings에 같은 기관 도서·모델 이름·텍스트 버전이고 종류만 다른 행 두 개를 직접 저장하면
- **THEN** 둘 다 저장된다

#### Scenario: 공식 서지 임베딩 테이블의 저장 계층 규칙
- **WHEN** official_book_embeddings에 같은 공식 서지·모델 이름·텍스트 버전·종류의 행 두 개를, 1024차원이 아닌 벡터를, 없는 공식 서지를 가리키는 행을, 종류가 빈 행을 직접 저장하려 하면
- **THEN** 데이터베이스가 넷 다 거부한다

#### Scenario: 공식 서지를 지우면 벡터도 지워짐
- **WHEN** 어느 기관 도서도 가리키지 않는 공식 서지를 DB에서 직접 지우면
- **THEN** 그 공식 서지의 벡터 행도 함께 지워진다

#### Scenario: 기여자 테이블의 저장 계층 규칙
- **WHEN** book_contributors에 같은 공식 서지·같은 순서의 행 두 개를, 이름이 빈 행을, 없는 공식 서지를 가리키는 행을 직접 저장하려 하면
- **THEN** 데이터베이스가 셋 다 거부한다

#### Scenario: 저자 키 없는 기관 도서 직접 저장
- **WHEN** library_books에 저자 키를 주지 않고 행을 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 시리즈 키 없는 공식 서지 직접 저장
- **WHEN** books에 시리즈 키를 주지 않고 행을 직접 저장하면
- **THEN** 저장되고 그 행의 시리즈 키가 빈 목록이다

#### Scenario: 찾기 키 열의 전각·분해형 처리
- **WHEN** 기관 도서의 서명을 전각 영문이나 분해형 한글로 저장하면
- **THEN** 그 행의 서명 찾기 키가 반각·완성형으로 적은 같은 서명의 키와 같다

#### Scenario: 큐레이션 포함 도서의 기관
- **WHEN** A 기관 큐레이션의 포함 도서로 B 기관의 기관 도서를 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 회원 전화번호 칸
- **WHEN** 회원 행이 있는 DB에 마이그레이션을 적용한 뒤 members 열을 확인하면
- **THEN** 비어 있을 수 있는 전화번호 칸이 있고, 기존 행의 값은 비어 있다

#### Scenario: 안내문 틀의 저장 계층 규칙
- **WHEN** libraries의 연체 안내 양식 칸에 빈 문자열을, 301자 문장을 직접 저장하려 하면
- **THEN** 데이터베이스가 둘 다 거부하고, 값 없음(NULL)은 받는다

#### Scenario: 확정 틀을 양식으로 옮김
- **WHEN** 기관 A에 확정된 틀 둘(먼저 확정한 것, 나중에 확정한 것)과 승인 대기 틀 하나가 있고 기관 B에는 초안 틀만 있는 DB에 이 마이그레이션을 적용하면
- **THEN** A의 연체 안내 양식 칸은 나중에 확정한 틀의 문장이고, B의 칸은 비어 있으며, overdue_notice_templates 테이블이 없다

#### Scenario: 양식 마이그레이션 되돌리기
- **WHEN** 연체 안내 양식 칸에 값이 있는 기관이 있는 DB에서 이 마이그레이션을 되돌리면
- **THEN** overdue_notice_templates 테이블이 다시 생기고 그 기관에 그 문장의 확정된 틀이 하나 있으며 libraries의 양식 칸은 없다

#### Scenario: 희망도서 테이블의 저장 계층 규칙
- **WHEN** book_requests에 서명이 빈 행을, 상태 `ordered`인 행을 직접 저장하려 하면
- **THEN** 데이터베이스가 둘 다 거부한다

#### Scenario: 희망도서의 구매 요청서 칸
- **WHEN** 희망도서 행이 있는 DB에 마이그레이션을 적용한 뒤 book_requests 열을 확인하면
- **THEN** 비어 있을 수 있는 구매 요청서 칸이 있고, 기존 행의 값은 비어 있다

#### Scenario: 구매 요청서 테이블의 저장 계층 규칙
- **WHEN** purchase_request_items에 같은 요청서·같은 ISBN 행 두 개를, 권수 0인 행을, A 기관 요청서에 B 기관 값으로 행을, purchase_requests에 상태 `rejected`인 행을 직접 저장하려 하면
- **THEN** 데이터베이스가 넷 다 거부한다

#### Scenario: 담은 책 테이블의 저장 계층 규칙
- **WHEN** basket_items에 같은 회원·같은 기관 도서의 행 두 개를, A 기관 회원과 B 기관 도서를 가리키는 행을 직접 저장하려 하면
- **THEN** 데이터베이스가 둘 다 거부한다

#### Scenario: 회원을 지우면 담은 책도 지워짐
- **WHEN** 담은 책이 있는 회원을 DB에서 직접 지우면
- **THEN** 그 회원의 담은 책 행도 함께 지워진다

#### Scenario: 운영자 테이블 제약
- **WHEN** operator_users에 같은 로그인 아이디로 두 행을 저장하거나, operator_sessions에 없는 운영자 계정을 가리키는 행을 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 연체 문자 테이블의 저장 계층 규칙
- **WHEN** overdue_message_batches에 같은 기관의 `pending_approval` 행과 `approved` 행을, overdue_messages에 같은 묶음·같은 대출의 행 두 개를 직접 저장하려 하면
- **THEN** 데이터베이스가 둘 다 거부한다

#### Scenario: 연체 문자 테이블에 회원 칸 없음
- **WHEN** 마이그레이션을 적용한 DB에서 overdue_message_batches와 overdue_messages의 열을 확인하면
- **THEN** 회원 id, 이름, 회원번호, 전화번호, 채운 문안을 담는 열이 없다

#### Scenario: 기존 회원의 수신 거부 칸
- **WHEN** 회원 행이 있는 DB에 마이그레이션을 적용하면
- **THEN** 기존 회원의 문자 수신 거부는 모두 꺼짐이다

### Requirement: 기관 간 참조 금지
기관 데이터 테이블 사이의 참조는 같은 기관의 행만 MUST 가리킨다. 사본과 어린이 구분, 임베딩은 같은 기관의 기관 도서만, 대출은 같은 기관의 사본과 회원만, 실행 단계는 같은 기관의 실행만, 대화 메시지는 같은 기관의 세션만, 노출 기록은 같은 기관의 기관 도서와 실행만, 희망도서 신청은 같은 기관의 회원만, 회원 세션은 같은 기관의 회원만, 담은 책은 같은 기관의 회원과 기관 도서만, 연체 문자는 같은 기관의 묶음과 대출만 가리킬 수 있고, 저장 계층에서도 이를 강제한다.

#### Scenario: 다른 기관 도서로 사본 직접 저장
- **WHEN** A 기관의 사본 행에 B 기관의 기관 도서를 가리키도록 holdings에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 도서로 어린이 구분 직접 저장
- **WHEN** A 기관의 어린이 구분 행에 B 기관의 기관 도서를 가리키도록 library_book_audiences에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 사본으로 대출 직접 저장
- **WHEN** A 기관의 대출 행에 B 기관 사본을 가리키도록 loans에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 회원으로 대출 직접 저장
- **WHEN** A 기관의 대출 행에 B 기관 회원을 가리키도록 loans에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 실행으로 단계 직접 저장
- **WHEN** A 기관의 실행 단계 행에 B 기관의 실행을 가리키도록 agent_steps에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 세션으로 메시지 직접 저장
- **WHEN** A 기관의 메시지 행에 B 기관의 세션을 가리키도록 chat_messages에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 도서로 노출 기록 직접 저장
- **WHEN** A 기관의 노출 행에 B 기관의 기관 도서를 가리키도록 recommendation_events에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 실행으로 노출 기록 직접 저장
- **WHEN** A 기관의 노출 행에 B 기관의 실행을 가리키도록 recommendation_events에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 도서로 임베딩 직접 저장
- **WHEN** A 기관의 임베딩 행에 B 기관의 기관 도서를 가리키도록 book_embeddings에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 회원으로 희망도서 직접 저장
- **WHEN** A 기관의 희망도서 행에 B 기관 회원을 가리키도록 book_requests에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 회원으로 담은 책 직접 저장
- **WHEN** A 기관의 담은 책 행에 B 기관 회원을 가리키도록 basket_items에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 도서로 담은 책 직접 저장
- **WHEN** A 기관의 담은 책 행에 B 기관의 기관 도서를 가리키도록 basket_items에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다

#### Scenario: 다른 기관 대출로 연체 문자 직접 저장
- **WHEN** A 기관의 연체 문자 행에 B 기관의 대출을 가리키도록 overdue_messages에 직접 저장하려 하면
- **THEN** 데이터베이스가 저장을 거부한다
