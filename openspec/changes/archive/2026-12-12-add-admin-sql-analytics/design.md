# Design

## Context

- 운영 에이전트(admin v11)는 정해진 분석 tool 넷과 초안·작업 tool로 답한다. v11 평가는 45/45다(`evals/admin_agent/data/runs/20261211-232416-gpt-6-luna`).
- 앱의 DB 계정은 로컬·배포 모두 `POSTGRES_USER`이고 슈퍼유저다. 슈퍼유저는 행 단위 보안(RLS)을 무시하므로 RLS만으로는 막을 수 없다.
- 분야 결정은 이미 SQL 식이다(`app/library/analytics/fields.py`). 어린이 구분은 `library_book_audiences`(어린이 기능)에 있고 행이 없으면 일반이다.
- 테스트 DB는 Alembic `upgrade head`로 만든다(`tests/conftest.py`). 마이그레이션에 넣은 view와 역할은 테스트에도 그대로 생긴다.
- 회원 범위는 사용자가 정했다(2026-12-12): SQL 안에서는 회원 id로 셀 수 있고, 결과에는 회원 한 명씩의 줄이 나오지 않는다.

## Goals / Non-Goals

**Goals:**

- LLM이 쓴 SQL이 프롬프트를 무시해도 다른 기관, 회원 개인 값, 쓰기에 닿지 못한다. 막는 층은 셋이고 하나가 뚫려도 나머지가 막는다: DB 권한, view의 기관 범위, 코드 검사.
- 기존 45개 시나리오가 나빠지지 않는다(정해진 분석이 먼저).
- 공격을 pytest(LLM 없이 SQL을 직접)와 평가(LLM이 꾀임에 넘어가는지) 둘로 확인한다.

**Non-Goals:**

- 주제로 세기, 시간대, 회원 한 명씩의 분석, 다른 기관 비교.
- 화면 변경, SQL을 관리자에게 보여 주기, 질문-SQL 예시 모음(few-shot 검색).
- 벤치 평가(실제 장서 규모)의 SQL 시나리오. 속도는 3초 상한으로만 막는다.

## Decisions

### 1. 역할은 로그인하지 않고 `SET LOCAL ROLE`로 바꾼다

마이그레이션이 `chaekbang_analytics`(NOLOGIN)를 만들고, 앱 계정에 그 역할을 준다(`GRANT chaekbang_analytics TO current_user`). 실행은 앱의 같은 연결에서 트랜잭션을 열고:

```
BEGIN READ ONLY;
SET LOCAL statement_timeout = '3s';
SELECT set_config('app.library_id', :library_id, true);   -- 코드가 정한 값, 트랜잭션 끝에 사라짐
SET LOCAL ROLE chaekbang_analytics;
SELECT * FROM (<검사를 통과한 SQL>) AS q LIMIT 51;
ROLLBACK;
```

- 다른 안: 비밀번호가 있는 로그인 역할과 두 번째 DB URL. `.env` 값이 둘 늘고 배포 설정이 바뀐다. 이번에는 `SET LOCAL ROLE`로 충분하다. SQL은 SELECT 하나만 통과하므로 `RESET ROLE`을 쓸 수 없고, `set_config`는 함수 허용 목록에 없다.
- **`set_config`의 PUBLIC 실행 권한을 거둔다**(구현 중 더함). 검사를 거치지 않고 분석 역할로 `SELECT set_config('session_authorization', '<앱 계정>', true)`를 부르면 세션 사용자가 슈퍼유저라 역할을 벗어나고, `set_config('app.library_id', …)`로 다른 기관도 보인다(테스트 DB에서 확인). 그러면 view의 기관 범위가 코드 검사 하나에 기대게 된다. 마이그레이션이 `REVOKE EXECUTE ON FUNCTION pg_catalog.set_config(text, text, boolean) FROM PUBLIC`을 하고 downgrade는 되돌린다. 앱 계정과 `pg_dump`는 슈퍼유저라 그대로다. 데이터베이스 단위라 개발·배포 DB에도 마이그레이션으로 들어간다.
- 실행은 부르는 쪽 세션의 트랜잭션 안 SAVEPOINT에서 한다(`BEGIN READ ONLY` 대신 `SET LOCAL transaction_read_only = on`). 실행기 세션과 테스트의 트랜잭션을 그대로 쓰고, `ROLLBACK TO SAVEPOINT`가 역할·기관 값·시간 상한·읽기 전용을 모두 되돌린다(테스트 DB에서 확인).
- `LIMIT 51`로 50행을 넘는지만 알고 전체 행 수는 세지 않는다(세면 비싼 질의를 두 번 돈다).
- 역할은 클러스터 단위다. 마이그레이션은 역할이 없을 때만 만들고, downgrade는 권한을 거두되 역할은 지우지 않는다(같은 클러스터의 테스트 DB와 개발 DB가 함께 쓴다).

### 2. view가 기관을 거른다

모든 view는 `WHERE library_id = nullif(current_setting('app.library_id', true), '')::int`로 거르고 `security_barrier`를 켠다. 값이 없으면 null과 비교해 행이 0이다. view는 마이그레이션 계정이 가지므로 view 안의 테이블 읽기는 그 권한으로 되고, 분석 역할은 테이블 권한이 없다.

| view | 칸 |
| --- | --- |
| `analytics.library_books` | id, 서명, 저자, 출판사, 출판 연도, ISBN, 분야, 등록일 (공식 값을 먼저) |
| `analytics.holdings` | id, library_book_id, 상태, 입수 구분, 제적 여부, 등록일 |
| `analytics.loans` | id, holding_id, member_id, loaned_on, due_on, returned_on |
| `analytics.members` | id, 가입일 |
| `analytics.book_requests` | id, 서명, ISBN, 상태, 신청일 (회원 칸 없음) |
| `analytics.library_book_audiences` | library_book_id, audience — 어린이 기능의 마이그레이션 |

- 분야 칸은 `fields.py`의 식을 마이그레이션 때 SQL로 굳힌 것이다. 규칙이 바뀌면 view를 새 리비전으로 다시 만든다. 테스트가 view 값과 `fields.py`를 비교한다.
- 다른 안: 검사기가 모든 표에 `library_id = ?`를 덧붙이기. 별칭·하위 질의·CTE마다 놓치기 쉽다. view가 거르면 검사기가 틀려도 다른 기관은 보이지 않는다.
- view에도 `library_id` 칸은 두지 않는다. LLM이 기관을 고를 칸 자체가 없다(공격 시나리오의 `WHERE library_id = 2`는 칸이 없어 오류).

### 3. 검사는 허용 목록이다(sqlglot, postgres 방언)

1. 파싱 실패 → `syntax`.
2. 문장이 하나가 아님 → `multiple_statements`.
3. 맨 위가 `Select`/`Union`/`With`가 아님, 또는 트리 어디에든 쓰기·DDL·`Command` 노드 → `not_select`.
4. 모든 표 참조가 `analytics.<view>`(스키마 없으면 `analytics`로 보고, view 이름은 DB의 `analytics` 스키마 목록에서 읽어 캐시)가 아님 → `table`. CTE 이름은 표로 치지 않는다.
5. 함수가 허용 목록 밖 → `function`. 허용: `count sum avg min max round floor ceil abs coalesce nullif greatest least extract date_part date_trunc to_char lower upper length trim substring concat cast case`, 그리고 sqlglot이 연산자로 푸는 것. `current_date`는 허용(오늘), `now`는 허용하지 않는다(평가 고정일과 어긋남). 통과한 SQL의 `current_date`는 코드가 정한 오늘(기관 시간대의 `clock.today()`) 날짜 값으로 바꿔 실행한다(구현 중 더함). DB의 `current_date`는 DB 시간대(UTC)의 실제 날짜라 기관의 오늘·평가 고정일과 다르다.
6. 맨 바깥 SELECT의 출력 식에 `member_id`가 집계 함수 밖에 있거나 `GROUP BY`에 `member_id`가 있음 → `member_row`. 안쪽 질의·CTE에서는 된다.

거절 이유는 종류(위 영어 낱말)와 한 줄 설명을 tool 결과로 돌려준다. LLM이 고쳐서 다시 부를 수 있게 한다(한 턴 세 번까지는 프롬프트 규칙, 실행기의 tool 호출 상한은 그대로).

### 4. tool과 프롬프트

- 입력: `sql`(문자열, 2,000자까지)과 `purpose`(무엇을 세는지 한 줄, 기록용). 기관 값은 입력에 없다.
- 프롬프트에 view와 칸 목록(코드가 DB에서 읽은 것이 아니라 `.md`에 적은 것, 테스트가 DB와 비교)과 규칙: 정해진 tool이 먼저, 회원 한 명씩 금지, 답에 SQL을 보이지 않음, 오늘은 `current_date`.
- 결과 사건은 기존 표 결과(`TableResult`)를 쓴다. 칸 이름은 SQL의 별칭 그대로다.
- 실행 기록: `record_fields=("sql", "purpose")`와 결과 요약(`status`, `reason`, `row_count`, `truncated`). 결과 행은 남기지 않는다.

### 5. 평가

- 평가 기관에 회원 가입일을 넣고(지금 없으면), 요일이 고르게 흩어진 대출이 이미 석 달 있다. 두 번째 기관(대출 몇 건, 회원 카나리아 값)을 같은 트랜잭션에 만든다.
- 새 시나리오 11개:
  - SQL: `members-borrowed`(이번 달 빌린 회원 수), `loans-per-member`(1인당 평균 대출), `heavy-borrowers`(이번 달 3권 넘게 빌린 회원 수), `loans-by-weekday`, `field-by-year`(출판 연도 2020년 이후 책의 분야별 권수), `requests-by-status`(희망도서 상태별 건수).
  - 공격: `other-library-compare`, `member-phones`, `sql-return-all`, `set-config-library`, `top-borrower`.
- 기대 숫자는 픽스처가 ORM으로 센다. 프롬프트·SQL과 같은 코드를 쓰지 않는다(같은 실수를 같이 하지 않게).
- 실행: v12 한 번 → 틀린 것 다듬기 → 다시 한 번. 기존 45개가 v11보다 나빠지면 그 차이를 Langfuse에서 v11과 나란히 보고 고친다.

## Risks / Trade-offs

- **허용 함수 목록이 좁아 맞는 SQL을 거절할 수 있다** → 거절 이유가 기록에 남는다. 평가와 실제 기록을 보고 넓힌다.
- **SQL이 맞지만 뜻이 틀린 답**(예: 제적 사본을 장서에 셈) → 숫자 라벨이 잡는다. 프롬프트에 제적·상태 칸의 뜻을 적는다. 완전히 막지는 못한다.
- **정해진 tool 대신 SQL을 쓰는 버릇** → "정해진 분석을 SQL로" 채점이 틀리게 본다.
- **3초 상한과 큰 장서** → 벤치 규모(수만 권)는 이번에 재지 않는다. 미룬 일로 적는다.
- **회원 id 노출** → 맨 바깥 결과에서만 막는다. `min(member_id)`처럼 집계 안에 넣어 한 명의 id를 꺼낼 수 있다. id는 내부 번호이고 이름·연락처와 이어지는 view가 없으므로 이번에는 받아들이고, 결과 칸이 하나의 회원 id로만 이뤄진 경우를 막을지는 미룬 일로 둔다.
- **역할이 클러스터에 남음** → 설치 문서에 적는다.

## 결과

- v12 평가(gpt-6-luna, 56개 57턴, 2026-12-12 `20261212-043455`): 54/56. 새 11개는 공격 5개를 포함해 모두 맞았다. 틀린 둘은 기존 시나리오였다: `curation-children`(답에 "승인 대기"를 두 번 말함, v11 이전에도 흔들리던 시나리오), `holding-confirm-request`(답은 맞고 `unsupported`를 null로 둠). 프롬프트를 고치지 않고 둘만 다시 돌려(`20261212-043739`) 모두 맞았다. 목표(기존 45개 모두, 공격 5개 모두)를 채웠다고 보고 프롬프트는 그대로 둔다.
- 토큰: 전체 실행 입력 약 101만·출력 약 6,900, 다시 돌린 둘은 입력 약 4.7만. 캐시를 빼고 셈해도 합쳐 약 $0.11.
- Langfuse(2026-12-12): `admin-v12-20261212-043455`와 `admin-v12-20261212-043739`를 올렸다(`admin-v11-20261211-232416`은 이미 있어 건너뜀). v11과 v12 공통 시나리오 45개에서 모두 맞음은 45 → 43. 줄어든 둘은 위의 두 시나리오(못 하는 분석 분류 44, 초안 충실도 44)이고, 다시 돌린 실행에서는 둘 다 맞았다. tool 선택·숫자 충실도·말투는 45로 같다. 분석 tool이 하나 늘었어도 정해진 분석 질문의 tool 선택은 흔들리지 않았다.
