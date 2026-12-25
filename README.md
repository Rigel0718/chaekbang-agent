# chaekbang-agent

사서가 없는 작은도서관을 위한 AI 사서 웹 서비스의 백엔드. 도서관 PC에 켜 둔 화면에서 이용자는 AI 사서에게 추천을 받고 대출하며, 관리자는 운영 에이전트로 도서·대출 현황을 다룬다. 배경과 전체 설계는 [docs/design.md](docs/design.md), 앞으로 할 일은 [docs/roadmap.md](docs/roadmap.md), 코딩 규칙은 [CLAUDE.md](CLAUDE.md)를 참고한다.

클라우드 VM에 띄우고 운영하는 방법은 [deploy/README.md](deploy/README.md), 데모 기관을 준비하고 보여 주는 순서는 [docs/demo.md](docs/demo.md)에 있다. 아래는 개발 PC에서 돌리는 방법이다.

## 도메인

| 구분 | 테이블 | API |
| --- | --- | --- |
| 기관과 인증 | libraries, staff_users, staff_sessions | `/auth`, `/library`, `/staff` |
| 소장 도서 | books(공식 서지, 기관 공통), library_books(기관 도서), holdings(소장 사본), registration_candidates(등록 후보) | `/library-books`, `/holdings`, `/registration-candidates`, `/book-embeddings`, `/book-enrichment` |
| 어린이 구분 (기관 개별 기능) | library_book_audiences | `/children` |
| 대출 | members, loans | `/members`, `/loans` |
| AI 사서 | agent_runs, agent_steps(실행 기록), chat_sessions, chat_messages(진행 중 대화), recommendation_events(추천 노출) | `/librarian` |

- **기관 분리**: books·libraries를 뺀 모든 테이블은 `library_id`를 가진다. 기관은 로그인 토큰으로 정해지고, 다른 기관의 데이터는 404로 응답한다.
- **공식 서지**: `books`는 ISBN이 있는 책의 공식 서지다. 기관 API로는 쓸 수 없다.
- **기관 도서와 사본**: 기관 도서는 그 기관의 책이다. 내부 id로 식별하고 ISBN은 선택이다. ISBN이 같은 공식 서지가 있으면 연결되고(`book_id`), 조회할 때 공식 값을 먼저 보여 준다. 연결된 도서는 ISBN만 고칠 수 있다. 사본은 등록번호(`accession_number`), 청구기호(`call_number`), 입수 구분(매입·납품은 구입가와 ISBN 필수, 기증은 기증처 선택, 가져온 사본은 `unknown`도 가능)을 가진다.
- **대출**: 모든 기관이 이 서비스에서 대출·반납한다(운영 방식은 `remove-loan-mode`에서 없앴다).

## 로컬 실행

필요한 것: [uv](https://docs.astral.sh/uv/), Docker (Compose v2)

```bash
cp .env.example .env
```

```bash
uv sync
```

```bash
docker compose up -d db
```

```bash
uv run alembic upgrade head
```

```bash
uv run python scripts/seed.py
```

```bash
uv run uvicorn app.main:app --reload --reload-include "*.md"
```

서버가 뜨면 Swagger 문서는 http://localhost:8000/docs 에 있다. 개발 PC에서만 열린다(`.env`의 `API_DOCS_ENABLED`, 처음 값 `true`). 배포 서버는 배포 compose가 꺼서 `/docs`, `/redoc`, `/openapi.json`이 404다.

- 접속 기록에는 요청 주소의 경로만 남는다. `?` 뒤(회원 찾기의 이름, 이용자 검색어)는 앱이 불러올 때 붙이는 필터(`app/core/access_log.py`)가 지운다. 실행 명령에 따로 설정을 주지 않아도 된다.

- DB 컨테이너는 처음 만들어질 때 테스트용 `chaekbang_test` DB도 함께 만든다.
- 시드는 여러 번 실행해도 중복되지 않는다 (이미 있는 기관명·아이디·ISBN·등록번호·회원번호는 건너뜀). 마이그레이션 전이거나, DB가 꺼져 있거나, 시드 비밀번호가 없으면 안내 메시지와 함께 종료 코드 1로 끝난다.
- 시드의 도서·ISBN·출판사·회원 이름은 Faker로 만든 데모용 가짜 데이터다. 체크 디지트는 맞지만 실제 도서와 우연히 겹칠 수 있다. 시드의 공식 서지도 연결을 보여 주는 데모 값이다.
- `add_library_books` 마이그레이션은 기존 `books` 값을 기관 도서로 옮기고 `books`를 비운다. 사본이 없던 도서는 사라진다.

### 시드 데이터와 계정

| 기관 | 데이터 | 관리자 | 키오스크 |
| --- | --- | --- | --- |
| 햇살 작은도서관 | 대출 14일, 대출·연체 데이터 있음, 도서관 안내 있음 | `sunny-admin` | `sunny-kiosk` |
| 푸른숲 작은도서관 | 대출 데이터 있음 | `forest-admin` | `forest-kiosk` |

비밀번호는 `.env`의 `SEED_ADMIN_PASSWORD`, `SEED_KIOSK_PASSWORD`다 (`.env.example`의 개발용 값).

### 인증 사용법

1. `POST /auth/login`에 `{"login_id": "sunny-kiosk", "password": "..."}`를 보내 토큰을 받는다.
2. 이후 요청에 `Authorization: Bearer <토큰>` 헤더를 붙인다. Swagger에서는 오른쪽 위 **Authorize**에 토큰을 넣는다.
3. 키오스크(도서관 PC)는 기관 정보·기관 도서·사본 조회, 대출·반납, AI 사서 대화만 할 수 있다. 나머지는 관리자만 할 수 있고, 키오스크가 부르면 403이다.
4. 토큰 만료: 관리자 12시간, 키오스크 30일 (`app/core/config.py`의 `admin_token_hours`, `kiosk_token_hours`). `POST /auth/logout`으로 끊고, 비밀번호를 바꾸면 그 계정의 기존 토큰이 모두 끊긴다.

### 이전 스키마(무인 서점)에서 넘어올 때

초기 마이그레이션을 새 도메인으로 다시 만들었다. 이전 리비전(`896d5140154e`)이 적용된 로컬 DB는 **이전 코드가 있는 커밋에서** 먼저 내린 뒤 새 코드로 올린다.

```bash
uv run alembic downgrade base
```

이미 새 코드로 바꿨다면 DB 볼륨을 지우고 다시 만드는 편이 간단하다 (`docker compose down -v` 후 `docker compose up -d db`). 로컬 데이터가 모두 지워진다.

## 도서 등록

관리자 화면의 [도서 등록] 탭에서 한 권씩 또는 엑셀(xlsx)·CSV 목록으로 등록한다(기존 대출 프로그램의 내보내기도 된다). 관리자만 쓸 수 있다.

1. 책을 더한다: 한 권은 `POST /registration-candidates`, 파일은 `POST /registration-candidates/file`(multipart `file`). 소장 도서는 바뀌지 않고 등록 후보가 된다.
2. `POST /registration-candidates/lookup`으로 도서 정보를 확인한다(외부 도서 API, 요청 하나에 10권). 확인이 필요한 책은 고치거나 고른다. 확인하지 않고 입력한 정보로 정할 수도 있다(`POST /registration-candidates/{id}/choice`에 `{"isbn": null}`). 소개도 여기서 고친다(800자까지).
3. `POST /registration-candidates/register`로 등록할 수 있는 책을 모두 등록한다.
4. 화면이 이어서 `POST /book-embeddings/build`로 추천에 쓸 벡터를 만든다(임베딩 서버가 켜져 있을 때).

- **파일에는 도서명 열이나 ISBN 열 중 하나가 있어야 한다.** `자료번호`, `도서명`, `지은이`처럼 흔한 표기를 인식하고, 머리글 위의 제목 줄도 건너뛴다. 인식하지 못하면 파일의 머리글을 고쳐 다시 올린다.
- 등록은 기관 도서와 사본을 쓴다. ISBN이 같은 공식 서지가 있으면 연결하고, 없으면 확인해 찾은 정보로 만든다. 같은 책 찾기는 그 기관 안에서만 한다.
- 이미 있는 등록번호(제적 포함)의 행은 건너뛰고, 파일에 없는 사본과 파일의 대출 상태는 건드리지 않는다.
- 인식하지 못한 열은 저장하지 않는다. 원본 파일도 보관하지 않는다.
- 파일로 들어온 매입 사본에 ISBN이나 가격이 없어도 등록된다. `GET /holdings?incomplete=true`로 모아 본다.
- 별치기호(`아`, `아동`, `어린이`, `유`, `유아`, `j`)·자료실·부가기호(첫 자리 6, 7)로 그 기관의 어린이 도서를 분류한다. 관리자가 지정한 값이 우선한다.

가상 내보내기 파일로 인식률을 재는 평가는 다음으로 실행한다.

```bash
uv run python -m evals.holdings_import
```

## 어린이 구분

기관 개별 기능이다. 공통 API의 응답에는 어린이 값이 없고 `/children`에서 다룬다.

| API | 하는 일 | 권한 |
| --- | --- | --- |
| `GET /children/books` | 자기 기관의 어린이 도서 목록 | 직원 |
| `GET /children/books/{id}` | 대상 구분과 근거 | 직원 |
| `PUT /children/books/{id}` | 관리자 지정 | 관리자 |
| `POST /children/refresh` | 공식 서지의 분류 원문으로 갱신 | 관리자 |

근거의 우선순위는 `manual`, `import_label`, `external_category`, `default` 순이다. 저장된 값이 없으면 `general`, `default`다.

## 패키지 구조

`features → library → central → core` 방향으로만 의존한다. `tests/platform/test_package_layers.py`가 강제한다.

- `app/agent/`: 공통 실행기. `app/core`만 의존하고 세 층이 필요하면 import한다
- `app/central/`: 운영자 층. 공식 서지와 외부 연동
- `app/library/`: 기관 공통
- `app/features/`: 기관 개별 기능. 공통은 훅(`app/library/hooks.py`)으로 사건만 알리고, 기능은 `app/main.py`에서 등록한다

## 도서명·저자 찾기

| API | 하는 일 | 권한 |
| --- | --- | --- |
| `GET /catalog/search?q=데미얀` | 도서명·저자로 찾는다. 띄어쓰기, 대소문자, 한 글자 안팎의 오타를 허용한다. 최대 10권 | 직원(키오스크 포함) |
| `GET /catalog/suggest?q=데미ㅇ` | 입력 중인 글자(조합 중 자모 포함)로 도서명·저자 후보를 준다. 최대 8개 | 직원(키오스크 포함) |

- LLM을 부르지 않고 질의를 저장하지 않는다. 그 기관의 대출 가능이나 대출 중 사본이 있는 책만 나온다. 어린이 구분으로 거르지 않는다(이용자가 직접 찾는 책이라서).
- 도서명의 판본·묶음 표기(`(완전판)`, `[예스리커버]`, `+ 엽서 3종`)는 무시하고 비교한다. 보이는 도서명은 그대로다.
- 결과 순서는 도서명 전체 일치, 도서명 앞부분, 도서명 포함, 저자 포함, 오타 유사다. 한글은 자모로 풀어 비교하고, 오타는 자모 편집 거리(`fuzzystrmatch`)로 본다. 자모 키는 `books`·`library_books`의 생성 열이라 DB가 계산한다.
- 평가: `uv run python -m evals.catalog_search` (표본 필요, LLM 없음). 결과와 문턱은 [evals/catalog_search/README.md](evals/catalog_search/README.md)에 있다.

## 도서관 안내

| API | 하는 일 | 권한 |
| --- | --- | --- |
| `GET /library/guide` | 등록된 안내(대표 연락처, 요일별 운영 시간, 대출 권수, 시설 위치·이용 규칙·알림)와 코드가 계산한 오늘·앞으로 7일의 개관 여부, 그날 빌리면 반납 예정일 | 직원(키오스크 포함) |
| `PUT /library/guide` | 안내 전체를 바꾼다. 보내지 않은 운영 시간과 자유 항목은 지워진다 | 관리자 |
| `GET /library/closures?from=&to=` | 임시 휴관일(기본: 오늘부터 90일) | 직원(키오스크 포함) |
| `POST /library/closures`, `DELETE /library/closures/{id}` | 임시 휴관일 등록·삭제. 같은 날짜는 409 | 관리자 |

- **대표 연락처에는 기관 대표 번호만 넣는다.** 담당자·자원봉사자의 개인 휴대폰 번호를 넣지 않는다. 이 번호는 키오스크 화면과 AI 사서 답에 그대로 나온다.
- 개관 여부: 임시 휴관 → 공휴일 휴관(설정한 기관만) → 정기 휴관(운영 시간 구간이 없는 요일) → 개관. 운영 시간을 하나도 등록하지 않으면 `unknown`이다.
- 공휴일은 `holidays` 패키지로 오프라인 계산한다(설날·추석·대체공휴일·선거일). 정부가 갑자기 정한 임시공휴일은 빠질 수 있으니 그날은 임시 휴관일로 등록한다.
- 반납 예정일 = 대출일 + 기본 대출 기간(`PATCH /library`의 `default_loan_days`). 그날이 휴관이면 기본은 다음 개관일로 미루고(`next_open_day`), 무인 반납함이 있으면 `keep`으로 그대로 둔다. 대출(`POST /loans`)도 같은 계산을 쓴다.
- 화면의 "도서관 안내" 칸은 이 API로 그린다(LLM 없음). 대화로 물으면 AI 사서가 `get_library_guide` tool로 답한다.

## AI 사서

| API | 하는 일 | 권한 |
| --- | --- | --- |
| `POST /librarian/messages` | `{"session_id": null, "message": "공룡 책 추천해줘"}`를 보내면 SSE로 답한다. 자동완성에서 고른 책은 `selected_library_book_id`로 보낸다 | 직원(키오스크 포함) |
| `DELETE /librarian/sessions/{id}` | 대화를 바로 끝내고 메시지를 지운다 | 직원 |

- SSE 사건은 `session`(세션 id), `found`(고른 책·찾은 책 카드, 있을 때), `status`(진행 문구), `answer`(문장, 추천 카드, 희망도서 안내 표시), `done`(실행 id, 상태) 순서다. 답은 검사를 통과한 뒤 한 번에 나가고, 카드는 코드가 DB 값으로 만든다.
- 고른 책만 보내면(`message` 없이) LLM을 부르지 않고 `session`, `found`, `done`(실행 id null, 상태 `selected`)만 나간다. 일일 실행 상한에 들어가지 않고 턴 상한에는 들어간다. 다음 턴부터 그 책이 대화 문맥이 된다.
- 문장에 도서명이 들어 있으면(한 글자 오타 포함) 코드가 찾은 책 카드를 LLM 답보다 먼저 보낸다. 찾은 책은 추천이 아니라서 노출 기록에 남지 않고, LLM이 답에 다시 넣으면 답 카드에서 빠진다.
- 추천은 그 기관의 추천 가능한 책(대출 가능이나 대출 중 사본이 있는 책)만이다. 어린이 요청(코드가 문장으로 판단)에는 그 기관의 어린이 도서만 나간다. 둘 다 최종 검사가 코드로 막는다.
- 전화번호, 이메일, 주민등록번호, 그 기관의 회원번호는 LLM과 저장 전에 `[개인정보]`로 가린다. 이름은 가리지 못한다.
- 대화는 마지막 입력에서 `LIBRARIAN_SESSION_IDLE_MINUTES`(5분)가 지나면 끝나고, 서버가 1분마다 지운다. 세션당 `LIBRARIAN_MAX_TURNS`(20턴), 기관당 하루 `LIBRARIAN_DAILY_RUN_LIMIT`(500회), 문장 500자가 상한이다. 넘으면 409, 429, 422다. 같은 세션에 답을 기다리는 중 다시 보내면 409다.
- 보인 추천은 `recommendation_events`에 남는다. 회원, 세션, 문장은 남기지 않는다.
- 도서관 안내 질문은 등록된 안내로만 답한다. 없는 내용은 지어내지 않고 대표 연락처를 안내한다. 날짜는 tool 결과의 계산 값을 쓴다. "내가 빌린 책 언제까지"는 아직 답하지 않는다(회원번호가 필요해 `add-librarian-actions`에서 다룬다).
- 책 위치는 검색 결과의 서가 위치, 청구기호, KDC 주류 이름(코드가 정함)으로 말한다.

## 에이전트 실행기

공통 실행기는 `app/agent/`에 있다. `.env`의 `OPENAI_API_KEY`가 없어도 서버는 시작하고, 실행만 고정 답으로 끝난다. 기본 모델은 `app/core/config.py`의 `llm_model`이고, 모델별 토큰 가격은 `app/core/config.py`의 `LLM_PRICES`에 있다. 규칙은 [app/agent/README.md](app/agent/README.md)를 참고한다.

## 서지정보 채움 (운영자)

이미 등록한 책의 공식 서지(`books`)는 서비스 운영자가 정보나루·카카오·YES24로 채운다. `.env`에 세 키가 필요하다. 새 책은 기관 관리자가 [도서 등록] 탭의 [도서 정보 확인]으로 찾은 뒤 등록하며, 이때도 같은 세 키를 쓴다.

```bash
uv run python scripts/enrich_books.py --limit 100
```

- 어느 기관이든 소장한 처리 대기 ISBN을 `--limit`개까지 처리한다. 같은 ISBN은 한 번만 조회하고, 공식 서지가 이미 있으면 호출 없이 연결한다.
- 처리 상태는 기관 도서마다 저장한다. 다시 실행하면 남은 ISBN부터 이어서 처리한다.
- 찾지 못한 도서(`not_found`, `mismatch`)는 `--retry-failed`를 줄 때만 처리 대기 뒤에 다시 조회한다.
- 호출 한도는 하루 20,000회, 초당 10회이고 초당 5회 이하로 호출한다. 한도 초과나 외부 장애가 나면 사유를 출력하고 멈춘다.
- 종료 코드: `0` 완료, `1` 키·인자·DB 문제, `2` 외부 장애로 중단.
- 기관 도서의 파일 값과 어린이 구분은 바뀌지 않는다. 연결되면 조회할 때 공식 값과 출처(`external_source`, `external_url`)가 나온다.
- 어린이 구분은 기관 개별 기능이다. 채움 뒤 기관 관리자가 `POST /children/refresh`를 호출하면 자기 기관 도서를 공식 서지의 분류 원문으로 갱신한다. 어린이 구분이 필요 없는 기관은 호출하지 않으면 된다.
- 기관 관리자는 `GET /book-enrichment`로 자기 기관의 처리 현황을 본다.
- YES24 이용 조건에 따라 소장 도서의 ISBN만 조회하고, 판매가와 판매 상태는 저장하지 않는다. 표지는 원본 URL만 저장한다.

### AI 사서 평가

YES24 상품 검색으로 받은 표본 약 100권(`evals/librarian/data/yes24_sample.json`)을 테스트 DB의 가상 기관에 적재해 시나리오를 실제 LLM으로 돌리고, 규칙 검사 표를 낸다. 표본은 YES24 이용 조건(축적·재배포 금지) 때문에 저장소에 없고, 다시 받지 않는다. 실제 LLM 비용이 든다.

```bash
uv run python -m evals.librarian --only dinosaur,not-held
```

- 테스트 DB 트랜잭션 안에서 돌고 되돌린다. 개발 DB는 쓰지 않는다.
- 규칙 검사: 추천 가능하지 않은 책 추천, 어린이 요청의 일반 도서, 이름·연락처를 묻는 문장(대표 연락처 안내 문장은 뺀다), 문장 속 소장하지 않은 도서명, 등록된 안내에 없는 시각·날짜·전화번호. 고정 답 비율과 안내 지표(안내 tool 사용률 등)도 낸다.
- 안내 시나리오는 가상 평가 안내와 고정 날짜(2026-11-11 14:00)로 돈다. 판정 기준값은 결과 JSON의 `guide_basis`에 함께 남는다. 위반이나 기대 불일치가 있으면 종료 코드 1이다.
- 서지는 실제 값이지만 기관과 사본 상태는 가상이다. 수치를 실제 서비스 성능으로 쓰지 않는다.
- **벡터**: 표본을 넣을 때 두 층 벡터(종류 `full`)도 운영자 실행과 같은 적재 코드로 넣는다. 문서 벡터는 `evals/librarian/data/doc_vectors.json`에 캐시해 처음 한 번만 임베딩 서버로 인코딩한다(87권, CPU 약 2분). 평가 중 주제로 찾기의 질의는 LLM 낱말이 실행마다 달라 임베딩 서버가 필요하고, 같은 질의는 `data/query_vectors.json`에서 꺼낸다. 시작할 때 벡터 수와 캐시 적중 수를 출력한다. 서버 없이 돌리려면 `--no-vectors`(벡터 없음, 주제로 찾기는 키워드 순위만)다.

```bash
docker compose --profile embedding up -d embedder   # 평가 동안만 띄우고 끝나면 내린다
uv run python -m evals.librarian
uv run python -m evals.librarian --no-vectors --only dinosaur
uv run python -m evals.librarian.compare <실행> <실행> ...   # 실행끼리 시나리오별로 나란히(LLM 없음, --out 파일)
docker compose --profile embedding stop embedder
```

- 비교(`compare`)는 저장된 기록만 읽어 시나리오마다 기대 일치, 규칙 위반, 어린이 판단, 주제 낱말 일치, 검색 tool 호출 수, 단계 시간 합, 토큰을 실행별로 낸다. 같은 시나리오도 실행마다 흔들리므로 바꾸기 전과 뒤를 두 번씩 돌려 비교한다.

## 테스트와 린트

테스트는 실제 PostgreSQL(`TEST_DATABASE_URL`)에서 돈다. DB 컨테이너가 떠 있어야 한다.

```bash
uv run pytest
```

`tests/samples/`의 표본 테스트(`sample` 표시)는 표본 파일이 있을 때만 돌고, 없으면 건너뛴다. 스펙 시나리오는 표본 없이도 도는 시나리오 테스트가 맡는다. 표본 테스트만 빼려면 다음을 쓴다.

```bash
uv run pytest -m "not sample"
```

```bash
uv run ruff check . && uv run ruff format --check .
```

## 개발 흐름

기능 작업은 OpenSpec change 단위로 한다 (`/opsx:propose` → `/opsx:apply` → `/opsx:archive`). 규칙은 CLAUDE.md의 "OpenSpec 작업 규칙"을 따른다.

코드가 서버에 닿기까지는 이렇다.

1. change 브랜치를 `develop`에서 만든다. 커밋 전에는 고친 곳과 관련된 테스트만 돌린다(`uv run python scripts/test_changed.py`).
2. `develop`으로 pull request → CI(ruff, 전체 pytest) → merge.
3. 배포할 때 `develop` → `main` pull request → 같은 CI에 배포 전 검사([deploy/check_release.sh](deploy/check_release.sh): 지금 main의 데이터 위에서 새 앱 이미지가 뜨는지)가 더해진다 → merge.
4. [Actions]의 [Deploy] 버튼 → 승인 → VM에서 DB 백업·배포·로그인 화면 확인.

main에 merge해도 자동으로 배포하지 않고, 배포 시점은 사람이 정한다. 설정과 실패했을 때는 [deploy/README.md](deploy/README.md) 14번에 있다.
