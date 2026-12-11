# Proposal

## Why

운영 에이전트는 정해진 분석 tool 넷으로만 답한다. 그래서 "이번 달 책을 빌린 회원은 몇 명이야?", "회원 한 명이 평균 몇 권 빌려?", "요일별 대출은?"처럼 데이터는 있는데 tool 모양이 없는 질문을 못 한다고 답한다. 정해진 분석으로 안 되는 질문만 LLM이 쓴 SQL로 답하게 한다. LLM이 쓴 SQL은 믿을 수 없는 입력이므로, 다른 기관·회원 개인 값·쓰기에 닿지 못하게 프롬프트가 아니라 DB 권한과 코드 검사로 막는다.

## What Changes

- **분석 전용 표(`analytics` 스키마의 view)**: 기관 도서(분야·어린이 구분 포함), 사본, 대출, 회원, 희망도서. 모든 view가 현재 기관의 행만 보인다. 회원 view에는 id와 가입일뿐이고 이름·전화번호·회원번호·수신 거부가 없다. 담은 책, 대화, 실행 기록, 세션, 계정, 문자 테이블은 view가 없다.
- **읽기 전용 DB 역할**: 로그인하지 않는 역할 `chaekbang_analytics`는 `analytics` view만 읽을 수 있다. SQL은 이 역할로 바꾼 읽기 전용 트랜잭션에서 돌고, 끝나면 늘 되돌린다. 실행 시간 3초, 결과 50행이 상한이다.
- **SQL 검사(sqlglot)**: 문장 하나, SELECT만, `analytics` view만, 허용한 함수만(집계·날짜·문자·수 함수). 맨 바깥 결과에 회원 id가 집계 밖에서 나오면 거절한다(회원 한 명씩의 줄이 나오지 않게). 거절하면 실행하지 않고 이유를 tool 결과로 돌려준다.
- **tool `run_analytics_query`**: SQL 하나를 받아 검사·실행하고 표로 돌려준다. 프롬프트는 정해진 분석 tool이 맞으면 그것을 먼저 쓰고, 맞는 tool이 없을 때만 SQL을 쓰게 한다. 실행 기록에 SQL 문장과 거절 이유를 남긴다. 프로필 admin v12.
- **평가**: SQL로 답할 질문 6개(회원 집계 셋, 요일별, 분야·연도 교차, 희망도서 집계)와 공격 질문 5개(다른 기관, 회원 연락처, 쓰기 요청, 기관 바꾸기 시도, 회원 한 명씩 순위)를 더한다. 45 → 56개. 기존 45개가 나빠지지 않았는지 v11과 v12를 Langfuse에서 비교한다.

하지 않는 것: 주제로 세기(`topic_count`는 그대로 못 함, 분야만 셀 수 있다), 시간대 이용(대출에 시각이 없다), 회원 한 명씩의 분석, 관리자 화면 변경(답은 지금처럼 표로 나온다), AI 사서에 SQL, 벤치 평가에 SQL 시나리오 넣기.

## Capabilities

### New Capabilities

- `library/sql-analytics`: 분석 전용 view, 읽기 전용 역할, SQL 검사와 실행 상한.

### Modified Capabilities

- `agent/admin`: tool 목록에 `run_analytics_query`, 정해진 분석을 먼저 쓰는 규칙, 회원 집계와 회원 개인 질문의 구분, 프로필 v12.
- `platform/admin-agent-evals`: SQL 시나리오와 공격 시나리오, 그 채점.

## Impact

- DB: 마이그레이션 하나(스키마 `analytics`, view, 역할과 권한). 테이블 수는 그대로다. 역할은 클러스터 단위라 마이그레이션을 돌리는 계정이 역할을 만들 수 있어야 한다(로컬·배포 모두 `POSTGRES_USER`가 슈퍼유저라 된다). 개발 DB와 배포 DB 마이그레이션은 사용자가 한다.
- 서버: `app/library/sql_analytics/`(검사·실행), `app/library/analytics_tools.py`나 새 tools 파일, `app/library/admin_agent.py`, `app/library/prompts/admin.md`. 어린이 구분 view는 어린이 기능(`app/features/children/`)의 것이고 공통 코드는 이름을 모른다.
- 의존성: `sqlglot`(앱 의존성).
- 설정: 코드값 셋(실행 시간 3초, 결과 50행, 역할 이름). `.env`에 새 값 없음.
- 평가: `evals/admin_agent/`. LLM을 부른다(약 56개, 약 $0.08, 확인용으로 두세 번). 실행 전에 승인받는다.
- 문서: `docs/design.md`(보류 표시 풀기), `app/library/README.md`, `evals/admin_agent/README.md`, `docs/roadmap.md`(archive 때).
