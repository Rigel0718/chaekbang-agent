# platform/package-layers Specification

## Purpose

운영자 층, 기관 공통, 기관 개별 기능의 경계를 패키지와 테스트로 지켜, 한 층의 변경이 다른 층의 값을 조용히 바꾸지 못하게 한다.

## Requirements

### Requirement: 패키지 의존 방향
앱 코드는 `app/features`, `app/library`, `app/central`, `app/core` 순서로만 MUST 의존한다. 아래 층은 위 층을 import하지 않는다. `app/agent`는 `app/core`만 의존하고, `central`, `library`, `features`는 `app/agent`를 import할 수 있다. `app/core`는 `app/agent`를 import하지 않는다. 층을 조립하는 `app/main.py`, `app/models.py`, `app/seed/`, `scripts/`, `evals/`는 어느 층이든 import할 수 있다.

#### Scenario: 거꾸로 된 import 금지
- **WHEN** 앱 코드의 import를 검사하면
- **THEN** `core`는 `agent`·`central`·`library`·`features`를, `central`은 `library`·`features`를, `library`는 `features`를 import하지 않는다

#### Scenario: 실행기의 import 제한
- **WHEN** `app/agent/`의 코드를 검사하면
- **THEN** `central`·`library`·`features`를 import하지 않는다

### Requirement: 기관 개별 기능 없는 공통 동작
기관 공통 기능은 기관 개별 기능을 등록하지 않아도 MUST 동작한다. 공통 코드는 기능을 이름으로 부르지 않고, 연결 변경과 파일 행 적용을 등록된 기능에 알린다.

#### Scenario: 기능 없이 등록과 가져오기
- **WHEN** 등록된 기관 개별 기능이 없는 상태에서 기관 도서를 등록하고 파일을 적용하면
- **THEN** 기관 도서와 사본이 만들어지고 library_book_audiences에는 행이 없다

#### Scenario: 공통 응답에 어린이 값 없음
- **WHEN** `GET /library-books/{id}`를 호출하면
- **THEN** 응답에 `audience`와 `audience_source`가 없다

### Requirement: 운영자 층의 경계
운영자 층은 기관 모델을 MUST NOT 쓴다. 채움 실행의 대상 조회와 연결 처리는 운영자 층이 정의한 접점을 기관 공통이 구현하고, 실행 스크립트가 둘을 잇는다.

#### Scenario: 운영자 코드의 기관 모델 참조 없음
- **WHEN** `app/central/`의 코드를 검사하면
- **THEN** `LibraryBook`, `Holding`을 참조하지 않는다

### Requirement: 공통 실행기의 경계
공통 실행기는 기관 코드와 특정 tool을 MUST NOT 알아야 한다. 기관 패키지를 불러오지 않고, 가짜 tool과 가짜 LLM만으로 동작한다.

#### Scenario: 실행기만 불러오기
- **WHEN** 새 프로세스에서 실행기만 import하면
- **THEN** `app.central`, `app.library`, `app.features`의 모듈이 불려 있지 않다

#### Scenario: 가짜 tool로 실행
- **WHEN** 가짜 tool과 가짜 LLM으로 프로필을 만들어 실행하면
- **THEN** 기관 패키지의 service 없이 최종 답까지 끝난다

### Requirement: 기관 개별 기능 없는 AI 사서
AI 사서는 어린이 기능을 등록하지 않아도 MUST 동작한다. 그때 프로필의 tool, 최종 검사, 프롬프트에 어린이 기능의 내용이 없다. 공통 코드는 어린이 기능을 이름으로 부르지 않고, 조립할 때 기능의 tool, 검사, 프롬프트 문구를 받는다.

#### Scenario: 기능 없는 프로필
- **WHEN** 어린이 기능 없이 AI 사서 프로필을 만들면
- **THEN** 어린이 도서 검색 tool과 어린이 검사가 없고 프롬프트에 어린이 문구가 없다

#### Scenario: 기능 없이 대화
- **WHEN** 어린이 기능 없는 프로필로 `7살 공룡 책`을 요청해 일반 도서를 답하면
- **THEN** 그 답이 그대로 나가고 library_book_audiences는 조회되지 않는다

#### Scenario: 서버 조립
- **WHEN** 서버를 시작하면
- **THEN** AI 사서 프로필에 어린이 도서 검색 tool과 어린이 검사가 있다

### Requirement: 책 범위 접점
기관 개별 기능은 책 범위를 하나 SHALL 등록할 수 있다. 등록하는 값은 범위의 이름, 범위 안의 기관 도서 조건, 이용자 문장의 판단, LLM에 줄 안내이고, 범위가 켜졌을 때 쓸 전국 인기 묶음의 이름을 더할 수 있다. 묶음 이름이 없거나 범위가 꺼졌으면 전체 묶음이다. 공통 코드는 범위의 뜻을 모르고 이름으로 부르지 않으며, 켜짐·꺼짐과 조건만 다룬다. 둘 이상 등록하면 시작할 때 오류다. 같은 것을 두 번 등록하는 것은 한 번과 같다.

#### Scenario: 기능 없이 대화
- **WHEN** 등록된 책 범위가 없는 상태에서 `7살 공룡 책`을 보내면
- **THEN** 답이 나가고 `scope` 사건이 없으며 검색 결과가 좁혀지지 않는다

#### Scenario: 공통 코드의 이름 없음
- **WHEN** `app/library/`와 `app/agent/`의 Python 코드에서 문자열 값을 검사하면
- **THEN** 범위 이름 `children`을 쓰는 곳이 없다

#### Scenario: 두 번째 범위
- **WHEN** 다른 책 범위를 하나 더 등록하면
- **THEN** 오류가 난다

#### Scenario: 묶음 이름이 없는 범위
- **WHEN** 전국 인기 묶음의 이름 없이 등록한 범위가 켜진 턴에 관련 책 tool을 비워서 부르면
- **THEN** 전국 인기는 전체 순위에서 채우고 결과는 모두 범위 안의 책이다
