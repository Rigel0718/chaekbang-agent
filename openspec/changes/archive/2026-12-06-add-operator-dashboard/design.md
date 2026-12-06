# Design

## Context

- 직원 인증
  - `app/library/services/auth.py`(`login`·`logout`)와 `app/library/deps.py`(`current_staff`가 `staff_sessions`·`staff_users`를 조인해 `StaffContext(library_id, role)`를 만듦, `require_admin`)가 맡는다.
  - 비밀번호·토큰 도우미 `hash_password`·`verify_password`·`verify_dummy`·`new_token`·`hash_token`은 이미 `app/core/security.py`에 있다.
  - 토큰 수명은 `Settings`의 코드값이다(`admin_token_hours` 12, `kiosk_token_hours` 720).
- 층 규칙
  - 의존 방향은 `features → library → central → core`이고, `tests/platform/test_package_layers.py`의 `FORBIDDEN` 표가 import를 막는다.
  - `app/central/`은 기관 모델을 모른다. 그래서 공식 서지와 기관 데이터를 함께 세는 코드는 `central`에 둘 수 없다.
- 테이블 구분
  - `app/models.py`의 `SHARED_TABLES`(기관 공통 넷)와 `TENANT_TABLES`(그 밖)로 나눈다.
  - `tests/platform/test_database_schema.py`가 둘의 합이 DB 테이블 전부인지, 기관 데이터 테이블에 `library_id`가 있는지 본다(지금 29개).
- 셀 값
  - 실행: `agent_runs`(`profile`·`model`·`status`·토큰 넷·`started_at`·`finished_at`·`answer_record`), `agent_steps.is_error`
  - 추천 노출: `recommendation_events.was_available`·`shown_at`
  - 연체 판정: `loans.returned_on IS NULL AND due_on < today`(`app/library/services/loans.py`의 `is_overdue`와 같은 꼴)
  - 대출일 `loaned_on`(날짜), 채움 상태 `library_books.enrichment_status`, 공식 서지 연결 `library_books.book_id`
  - 벡터 키: `official_book_embeddings`·`book_embeddings`의 (모델 이름, 텍스트 버전, 종류). 지금 값은 `Settings.embedding_model`, `app/core/embedding_text.TEXT_VERSION`, 종류 `full`
- 가격표 `LLM_PRICES`(100만 토큰당 USD, `Decimal`)는 `app/core/config.py`에 있다. 평가의 `evals/conversation/score.py:cost`는 캐시를 보지 않는다.
- 화면은 `/ui`가 `app/web/public`을 정적으로 내준다. 공통 도우미는 `shared/api.js`·`dom.js`·`base.css`다.
- 정해진 것(2026-12-06 사용자): 읽기 전용 현황판, 쓰기는 scripts. 보호 방식은 답이 없어 계획의 추천안(기관에 안 묶인 운영자 계정 + 별도 경로)으로 둔다.

## Goals / Non-Goals

**Goals:**
- 운영자가 브라우저 하나로 모든 기관의 상태, 채움·임베딩이 밀린 수, 에이전트의 실패·지연·비용을 본다
- 기관 API와 인증·코드 경로를 섞지 않는다. 기관 코드는 운영자를 모른다

**Non-Goals:**
- 화면 쓰기, 운영자 계정 관리 API, 운영자 역할 나누기
- 시계열 차트, 알림, 외부 관측 도구(Langfuse)
- 추천 품질 지표. 이건 평가 결과(`evals/`)에만 있다
- Caddy IP 제한(VM 배포 change)

## Decisions

### D1. 운영자 계정은 새 테이블 둘
- `operator_users`(id, login_id 유일, password_hash, is_active, 시각)와 `operator_sessions`(id, operator_user_id FK, token_hash 유일, expires_at, revoked_at, 시각)를 둔다. 모델은 `app/operator/models.py`에 둔다.
- `app/models.py`에 `OPERATOR_TABLES`를 새로 두고, 세 묶음이 서로 겹치지 않으며 합이 전부인지를 테스트가 본다.
- 대안 A: `staff_users.library_id`를 NULL로 열고 역할 `operator`를 더한다. 기관 범위를 전제한 `StaffContext.library_id: int`와 `staff_sessions`의 기관 FK, 직원 관리 API가 모두 NULL 갈래를 알아야 해서 원칙 2가 흔들린다. 그래서 버렸다.
- 대안 B: `.env`의 운영자 비밀번호 하나. 비밀이 설정에 원문으로 남고, 세션을 끊을 수 없어서 버렸다.

### D2. 인증 꼴은 직원과 같고 코드는 따로
- `app/operator/services/auth.py`: `login`·`logout`, 실패 문구는 직원과 같은 `아이디나 비밀번호를 확인해 주세요.`, 없는 아이디는 `verify_dummy`. 코드값 `Settings.operator_token_hours = 12`.
- `app/operator/deps.py`의 `current_operator`는 `operator_sessions`·`operator_users`만 본다. 직원 토큰 해시는 이 테이블에 없어서 401이 되고, 운영자 토큰 해시는 `staff_sessions`에 없어서 기관 API가 401이 된다. 서로 다른 테이블이므로 교차 검사 코드가 따로 필요 없다.
- 경로는 `/operator/auth/login`·`logout`·`me`. 직원 `/auth/*`는 그대로 둔다.

### D3. 새 패키지 `app/operator/`
- 구성: `models.py`, `schemas.py`, `deps.py`, `services/auth.py`, `services/dashboard.py`, `api.py`, `README.md`, `CLAUDE.md`(`@README.md`).
- 층 규칙: operator는 `features`와 같은 높이다. `library`·`central`·`core`·`agent` 모델을 읽을 수 있고, `features`를 import하지 않는다. 아래 층(`core`·`agent`·`central`·`library`)과 `features`는 `app.operator`를 import하지 않는다. `FORBIDDEN` 표에 `"operator": ("app.features",)`를 더하고, 기존 네 줄과 `features` 줄에 `"app.operator"`를 더한다.
- 원칙 2의 예외는 이 패키지만이다. 세는 쿼리는 `GROUP BY library_id`로 묶은 수만 낸다. 행 값(이름·번호·서명·문장)을 select하지 않는다. 기관 이름만 예외로 읽는다.
- 대안: `app/library/operator/`. library 패키지 안에 "모든 기관을 읽는" 코드가 섞이면 기관 범위 규칙을 리뷰로 지키기 어렵다. 그래서 버렸다.

### D4. 집계는 SQL에서, 기관 수만큼 쿼리를 늘리지 않음
- 기관 표: 기관 목록 한 번, 그리고 항목마다 `GROUP BY library_id` 쿼리 하나씩(직원·사본·회원·대출·연체·실행·마지막 실행·마지막 대출)을 돌리고 파이썬에서 합친다. 기관이 늘어도 쿼리 수는 같다.
- 지연: PostgreSQL `percentile_cont(0.5)`·`percentile_cont(0.95)`로 `extract(epoch from finished_at - started_at) * 1000`을 계산하고 밀리초 정수로 반올림한다. `finished_at IS NOT NULL`만 본다.
- 실패율·대출 가능 비율은 파이썬에서 `round(x, 3)`을 한다. 비율이라 돈이 아니고 float여도 된다.
- 비용은 `(profile, library_id, model)`별 토큰 합을 받아 파이썬 `Decimal`로 계산한다. 함수 `estimate_cost(model, input, cached, cache_write, output) -> Decimal | None`을 `app/core/config.py` 옆이 아니라 `app/operator/services/dashboard.py`에 둔다(쓰는 곳이 하나다). 응답은 `str(cost.normalize())`로 낸다. 0이면 `"0"`이다.
- 기간 시작은 `clock.today()`(기관 시간대)에서 N−1일을 빼고, 그날 0시를 기관 시간대 aware datetime으로 만든다. `loaned_on`(날짜)는 시작 날짜와 비교하고 `started_at`·`shown_at`은 그 시각과 비교한다.
- 못 하는 분석: `answer_record->>'unsupported'`가 NULL이 아닌 운영 실행을 값별로 센다.

### D5. 응답 모양
- 세 응답은 모두 Pydantic 스키마다. 기간이 있는 응답은 `period`, `start_date`, `end_date`를 둔다.
- `agents` 응답: `profiles: list[AgentGroup]`(librarian, admin 순서 고정)와 `libraries: list[{library_id, name, profiles: list[AgentGroup]}]`.
- `AgentGroup` 필드
  - `profile`, `run_count`, `status_counts: dict[RunStatus, int]`(일곱 키)
  - `failure_count`, `failure_rate: float | None`, `error_run_count`
  - `latency_p50_ms`, `latency_p95_ms`
  - `tokens{input, cached_input, cache_write, output}`, `cost_usd: str`, `unpriced_run_count`
  - `unsupported_counts: dict[str, int] | None`(운영만), `recommendation{shown_count, available_rate} | None`(사서만)
- 프로필 이름은 `agent_runs.profile` 값 `librarian`·`admin`이다. 다른 이름의 실행(예전 값)은 세지 않는다.

### D6. 화면 `app/web/public/operator/`
- 파일: `index.html`(로그인 칸 + 현황 세 칸), `main.js`, `operator.css`.
- 토큰: 공통 `shared/api.js`는 저장소 접근을 한곳에 모으고 `useScreen("kiosk"|"admin")`으로 키를 고른다. 여기에 `"operator"`(키 `chaekbang.operator.token`, `sessionStorage`)를 더한다. 운영자 화면 스크립트에는 키 이름이 나오지 않는다. 직원 화면 동작은 바뀌지 않는다.
- 401: `api.js`는 401을 `unauthorized` 오류로 던지기만 하고, 로그인 화면으로 보내는 `goLogin`은 부르는 쪽이 정한다. 운영자 화면은 `goLogin`을 부르지 않는다. `clearToken()` 뒤 자기 로그인 칸을 보인다. 기간은 `<select>` 하나다.
- 표 셋
  - 기관 표: 이름, 사본, 회원, 대출, 연체, 실행, 마지막 실행·대출
  - 서지: 공식 서지 요약 줄과 기관별 표, 명령 안내 `<code>`
  - 에이전트: 프로필 두 줄 요약과 기관×프로필 표
- 기관이 많아지면 표가 길어진다. MVP는 페이지 나누기 없이 다 보인다.

### D7. 운영자 계정 스크립트
- `scripts/create_operator.py --login-id ops`는 `getpass`로 두 번 받고 8자 이상인지 본다. `create_library.py`처럼 겹침을 먼저 확인한 뒤 한 트랜잭션에서 만든다. 실패하면 0이 아닌 코드로 끝난다.
- 서버를 거치지 않는 진입점이지만 기관 개별 기능을 쓰지 않으므로 기능 등록은 필요 없다.

## Risks / Trade-offs

- [모든 기관을 읽는 API가 생김] → 운영자 토큰 전용(D2)이고, 집계 쿼리만 쓴다(D3). 회원 값이 응답에 없는지는 시나리오 테스트로 본다. 외부 노출은 VM 배포 change에서 Caddy IP 제한으로 한 겹 더 막는다.
- [운영자 비밀번호를 잃음] → 스크립트로 새 계정을 만든다. 비밀번호 바꾸기는 미룬다(DB에서 `is_active`를 끄고 새로 만듦).
- [실행이 많아지면 쿼리가 느려짐] → MVP 규모(기관 몇 곳, 하루 수백 실행)에서는 인덱스 없이 둔다. `agent_runs(started_at)` 인덱스는 느려지면 단다(미룰 일).
- [가격표 바뀜] → 비용은 "추정"이라고 표시하고, 가격표 확인 날짜는 화면에 넣지 않는다(미룰 일).
- [지연 p95가 표본이 적으면 흔들림] → 실행 수를 함께 보인다.

## Migration Plan

1. 마이그레이션 하나로 `operator_users`·`operator_sessions`를 만든다. downgrade는 두 테이블을 지운다.
2. 테스트 DB에만 적용한다. 개발 DB(`chaekbang`)는 사용자가 백업 → `uv run alembic upgrade head` → `uv run python scripts/create_operator.py --login-id ops` 순서로 한다.
3. 배포는 시작할 때 마이그레이션이 돈다(`platform/deployment`). 운영자 계정은 VM에서 스크립트로 만든다.

## 미룰 일

- 화면 쓰기: 기관 만들기·계정 끄기·운영 시간, 공식 서지 고치기, 채움·임베딩 실행 버튼
- 운영자 비밀번호 바꾸기·계정 끄기 스크립트, 운영자 여러 역할
- 일별 추이(차트), 기간 직접 고르기, 기관 표 정렬·찾기·페이지
- 추천 품질 지표(최근 평가 결과 보기), 대출로 이어진 추천 비율
- `agent_runs(started_at)` 인덱스, 가격표 확인 날짜 표시, 알림(실패율 문턱)
