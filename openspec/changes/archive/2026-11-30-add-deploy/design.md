# Design

## Context

- 지금 compose(`docker-compose.yml`)에는 DB(`pgvector/pgvector:0.8.6-pg16-trixie`)와 임베딩 서버(TEI, `embedding` 프로필)만 있다. DB 포트는 호스트의 모든 주소에 열리고, 첫 생성 때 `chaekbang_test`를 만드는 init 스크립트가 붙어 있다. Dockerfile, `.dockerignore`, CI는 없다.
- 설정은 `Settings` 하나이고 `.env`·환경변수는 `ENV_FIELDS` 10개만 읽는다. 앱은 `.env` 파일이 없어도 환경변수로 뜬다.
- 기관은 시드(`app/seed/library.py`)로만 만들어진다. 계정 만들기(`services/staff.create_staff`)와 안내 바꾸기(`services/guide.replace_guide`)는 이미 service로 있다. 마이그레이션 확인은 `app/seed/runner.check_migrations`에 있다.
- 도서관 안내를 고치는 화면은 없고 `PUT /library/guide`, `POST /children/refresh`는 Swagger로 부른다. 그래서 Swagger는 배포에서도 켜 둔다(사용자 결정).
- 채움(`enrich_books.py`)은 ISBN마다 세 출처를 한 번씩 부르고, 이미 있는 공식 서지는 부르지 않고 연결한다. 시드는 고정 시드 값으로 `97911…` 가짜 ISBN 45개를 공용 `books`에 넣는다(ISBN이 겹치면 건너뜀).

## Goals / Non-Goals

**Goals:**
- VM 한 대에서 `docker compose -f deploy/docker-compose.yml up -d --build` 한 번으로 HTTPS 서비스가 뜬다.
- 운영자가 저장소 문서만 보고 기관을 만들고, 장서를 넣고, 채움·임베딩·백업·되돌리기를 한다.
- 변경마다 CI가 테스트와 린트를 돈다.

**Non-Goals:**
- 이미지 레지스트리, 자동 배포, 무중단 배포. VM에서 저장소를 받아 그 자리에서 빌드한다.
- 앱의 동작·화면·프롬프트 변경. 앱 코드는 새 service 하나(기관 만들기)만 더한다.

## Decisions

### D1. 배포용 compose를 따로 둔다 (`deploy/docker-compose.yml`)
개발 compose는 DB 포트를 열고 테스트 DB init을 붙이며 임베딩 서버가 프로필 뒤에 있다. 프로필로는 기존 서비스의 포트를 뺄 수 없고, 덮어쓰기 파일(`ports: !reset`)은 실행 결과가 두 파일을 합쳐 봐야 보인다. 그래서 혼자 완결된 파일을 따로 둔다. 겹치는 값(DB·TEI 이미지 태그, 임베딩 모델·입력 한도·`TEI_MODEL_ID`)은 테스트가 두 파일을 비교해 어긋나지 않게 한다. compose 프로젝트 이름은 `name: chaekbang`으로 고정해 실행 위치와 상관없이 볼륨 이름이 같게 한다.

서비스:
| 서비스 | 이미지 | 포트 | 메모 |
| --- | --- | --- | --- |
| `app` | 저장소 `Dockerfile` 빌드 | 없음(내부 8000) | `env_file: .env`, `DATABASE_URL`·`EMBEDDING_BASE_URL`은 `environment`로 정한다. `depends_on: db (service_healthy)` |
| `db` | 개발과 같은 pgvector 태그 | 없음 | 볼륨 `pgdata`. init 스크립트 붙이지 않음(테스트 DB 불필요) |
| `embedder` | 개발과 같은 TEI 태그 | 없음 | 프로필 없음. `docker/embedder/start.sh` 그대로. 볼륨 `tei-data` |
| `caddy` | `caddy` 고정 태그(구현 때 2주 이상 된 버전 확인) | 80, 443(+443/udp) | `deploy/Caddyfile`, 볼륨 `caddy-data`·`caddy-config` |

모든 서비스 `restart: unless-stopped`. 앱은 임베딩 서버를 기다리지 않는다(없으면 키워드로 내려간다).

### D2. 앱 이미지: `python:3.12-slim` + uv, 실행 의존성만
- 빌드 단계에서 공식 uv 이미지(고정 태그)의 `uv`를 복사하고 `uv sync --frozen --no-dev --no-install-project`로 의존성 층을 먼저 만든 뒤 소스를 복사한다(소스만 바뀌면 의존성 층 재사용).
- 실행 사용자는 root가 아닌 사용자. `PATH`에 `/app/.venv/bin`을 넣어 `python scripts/…`가 바로 돈다.
- `.dockerignore`는 허용 목록이 아니라 제외 목록으로 쓰되, `.env*`(단 견본은 상관없음), `.git`, `.venv`, `check-samples/`, `import-samples/`, `study/`, `evals/*/data/`, `api-guides/`, `tests/`, 캐시를 뺀다. 테스트가 `.gitignore`의 데이터 폴더가 모두 빠졌는지 비교한다.
- 대안: 다단계 빌드로 더 작게. MVP에서는 한 단계 + slim으로 충분하다.

### D3. 시작 스크립트 `docker/app/start.sh`
```sh
set -eu
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*'
```
`set -e`로 마이그레이션이 실패하면 서버를 띄우지 않고 컨테이너가 0이 아닌 코드로 끝난다(재시작 정책이 다시 시도한다). 워커는 하나다(대화 지우기 작업이 프로세스마다 돌고, 사용량이 작다). `--forwarded-allow-ips '*'`는 앱 포트가 compose 안에서만 닿으므로 괜찮다.

### D4. Caddy
```
{$DOMAIN} {
    encode gzip
    redir / /ui/login/ 302
    reverse_proxy app:8000
}
```
- 인증서는 Caddy가 자동으로 받고 HTTP→HTTPS도 자동이다. 도메인은 `.env`의 `DOMAIN`을 compose가 Caddy에 넘긴다.
- 대화 응답(SSE)은 Caddy가 `text/event-stream`을 바로 흘려 보내므로 따로 설정하지 않는다. 확인 절차에서 대화 응답이 끊김 없이 오는지 본다.
- 대안: nginx + certbot. 인증서 갱신을 따로 챙겨야 해서 뺐다(사용자 결정).

### D5. 배포 `.env`
`deploy/.env.example`(새로 만든다)의 키: `DOMAIN`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `LIBRARY_BIGDATA_KEY`, `KAKAO_REST_API_KEY`, `YES24_API_KEY`, `OPENAI_API_KEY`, `SEED_ADMIN_PASSWORD`, `SEED_KIOSK_PASSWORD`. `DATABASE_URL`은 compose가 `postgresql+asyncpg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@db:5432/${POSTGRES_DB}`로 만들고, `EMBEDDING_BASE_URL`은 `http://embedder:80`이다. 같은 값을 두 번 적지 않게 하려는 것이다. DB 비밀번호에는 URL에 문제없는 문자(영문·숫자)만 쓰라고 견본과 운영 문서에 적는다. `.gitignore`의 `.env` 줄이 `deploy/.env`도 이미 막는다(테스트로 확인).

시드 비밀번호는 데모의 햇살 시드에만 쓴다. 실제 기관은 기관 만들기 스크립트로 만든다.

### D6. 기관 만들기: service + 얇은 스크립트
- **새로 만든다** `app/library/services/setup.py`의 `create_library(session, *, name, loan_mode, loan_days, prefix, admin_password, kiosk_password)`. 이름·로그인 아이디 겹침을 먼저 확인해 `ConflictError`를 내고, 기관·계정 두 개(`hash_password`)·안내(`LibraryGuide` + `OpeningHours`)를 한 트랜잭션으로 넣는다. 안내 처음 값은 `GuideUpdate`로 만들어 검증한다. `create_staff`는 안에서 커밋하므로 그대로 쓰지 않고 같은 규칙(겹침 문구)을 따른다.
- **새로 만든다** `scripts/create_library.py`: 인자 `--name`, `--loan-mode {internal,external}`, `--loan-days`(기본 14), `--prefix`. 순서: 인자 검사 → DB 연결·마이그레이션 확인(`check_migrations` 재사용) → 겹침 확인 → 비밀번호 입력(`getpass`, 계정마다 두 번) → 쓰기. 겹침을 비밀번호보다 먼저 보는 이유는 입력을 다 하고 나서 실패하지 않게 하려는 것이다. 비밀번호 입력 함수는 주입할 수 있게 해 테스트가 화면 입력 없이 부른다.
- 운영 시간 처음 값을 파일로 받는 옵션은 두지 않는다(MVP). 기관마다 다르면 관리자가 Swagger의 `PUT /library/guide`로 고친다.
- 대안: 관리자 API로 기관 만들기. 기관 API에 운영자 경로를 두지 않는 규칙(운영자 실행은 `scripts/`) 때문에 뺐다.

### D7. CI (`.github/workflows/ci.yml`)
- `push`(main)와 `pull_request`. 작업 하나: checkout → `astral-sh/setup-uv`(고정 버전) → `uv sync --frozen` → `ruff check .` → `ruff format --check .` → `pytest`.
- DB 서비스: 개발 compose와 같은 pgvector 이미지, `POSTGRES_DB=chaekbang_test`. `DATABASE_URL`, `TEST_DATABASE_URL`을 그 DB로 준다(`DATABASE_URL`은 필수 필드라 같은 값을 준다). 외부 키·LLM 키는 주지 않는다. 표본(`sample`)과 임베딩 서버(`tei`) 테스트는 지금처럼 건너뛴다.
- 대안: compose로 DB 띄우기. Actions 서비스 컨테이너가 더 단순하다.

### D8. 운영 문서와 데모 문서
- **새로 만든다** `deploy/README.md`: VM 준비(Docker 설치, 방화벽 22·80·443, 스왑 2GB 권장), DNS A 레코드, 저장소 받기, `.env` 채우기, 띄우기, 기관 만들기, 장서 가져오기 → 채움 → 어린이 구분 갱신 → 임베딩, 업데이트, 백업(`pg_dump -Fc`를 VM 밖으로 내려받기)과 되돌리기(이전 커밋으로 다시 빌드 + 업데이트 전 백업 복원), 로그 보기. 명령은 모두 `docker compose -f deploy/docker-compose.yml …` 꼴로 적는다.
- **새로 만든다** `docs/demo.md`: 데모 기관 두 곳 준비 순서와 영상 순서.
  - 데모 순서: 외부 대출 데모 기관 만들기 → [책 가져오기]로 장서 파일 → 채움(호출 수 승인 뒤) → `POST /children/refresh` → **시드(햇살·푸른숲)** → 임베딩 `--incremental`. 시드를 채움 뒤에 두면 시드의 가짜 ISBN과 실제 ISBN이 겹쳐도 데모 기관은 채움으로 만든 진짜 서지에 연결된다(시드는 겹치는 ISBN을 건너뛴다). 그래도 장서 파일 ISBN과 시드 ISBN 45개의 겹침 수를 먼저 확인한다(확인 절차).
  - 영상 순서(안): 로그인 → AI 사서 추천(주제·어린이·비슷한 책) → 소장 없는 책 희망도서 → 햇살에서 회원 로그인·대출·반납 → 관리자 분석 질문 → 큐레이션 초안 승인·게시 → 연체 안내 양식 승인 → 구매 요청서.
- 루트 `README.md`: 지난 "현재 단계" 문장을 지우고 배포는 `deploy/README.md`, 데모는 `docs/demo.md`로 잇는다.

### D9. 시나리오와 확인 방법
파일로 볼 수 있는 시나리오(이미지 설치 명령, `.dockerignore`, 시작 스크립트 순서, compose 포트·이미지·프로필·주소, Caddyfile, `.env` 견본, CI 단계)는 `tests/platform/test_deployment.py`가 파일을 읽어 검사한다. 실제로 띄워야 보이는 것(빈 DB 시작, `/` 넘김, HTTPS, 대화 흐름)은 확인 절차 C로 본다. 기관 만들기는 `tests/library/test_library_setup.py`가 테스트 DB에서 service와 스크립트 진입 함수를 부른다.

### D10. 확인 절차(C) 계획
`check-samples/add-deploy.md`에 자세히 적는다(구현 때). 순서와 의존:
- **C1 로컬 이미지 빌드**(의존 없음): 개발 PC에서 이미지 빌드, 이미지 안에 `.env`·`check-samples` 없음.
- **C2 로컬 배포 compose**(C1): 개발 PC에서 확인용 프로젝트 이름(`-p chaekbang-check`)과 확인용 `.env`(`DOMAIN=localhost`)로 띄운다. 개발 DB와 볼륨이 따로라 개발 데이터는 바뀌지 않는다. 모델 2.3GB를 다시 받지 않게 임베딩 서버는 빼고 `app db caddy`만 띄운다(임베딩 서버는 C6에서 본다). 빈 DB 마이그레이션, `https://localhost`(Caddy 내부 인증서) 로그인 화면, 호스트에서 5432·8000·8090 연결 거부.
- **C3 기관 만들기**(C2): 확인용 compose 안에서 스크립트 실행, 로그인, 겹침·짧은 비밀번호 실패.
- **C4 CI**(브랜치 push 뒤, 사용자가 push): Actions 결과 초록.
- **C5 VM 준비·DNS**(사용자): 도메인이 VM IP를 가리킴.
- **C6 VM 띄우기**(C5): 인증서 발급, 로그인 화면, 바깥에서 DB 포트 닫힘, 임베딩 서버 준비.
- **C7 데모 기관·장서**(C6, 호출 수 승인): 기관 만들기 → 가져오기 → 겹침 수 확인 → 채움 → 어린이 갱신 → 시드 → 임베딩.
- **C8 데모 흐름**(C7, LLM 호출 승인): 영상 순서대로 한 번 돌려 보기.
- **C9 백업·되돌리기**(C6): 백업 받고 확인용 DB에 복원해 건수 비교.

### D11. 백업 복원을 위해 `ko_jamo_starts`를 고친다
- 확인(2026-11-27): 개발 DB의 `pg_dump`를 확인용 DB에 `pg_restore`하면 `books` 생성에서 `function ko_jamo(text) does not exist`로 멈춘다. `pg_restore`는 `search_path`를 비우는데, SQL 함수 `ko_jamo_starts`(생성 열이 씀)가 `ko_jamo`를 스키마 이름 없이 부른다.
- 마이그레이션으로 `public.ko_jamo`를 부르게 바꾼다(사용자 결정). 결과 값이 같아 저장된 생성 열은 다시 계산하지 않는다.
- 대안: 함수에 `SET search_path`를 거는 방법은 SQL 함수 인라인을 막아 찾기 속도에 영향이 있어 뺐다. 코드를 두고 복원 때 덤프를 고쳐 넣는 절차는 길고 빠뜨리기 쉬워 뺐다.
- 이 마이그레이션 전에 받은 백업은 표준 명령으로 복원되지 않는다. 필요하면 덤프를 SQL로 풀어 `search_path`를 비우는 줄을 `public`으로 바꿔 넣는다.

## Risks / Trade-offs

- [8GB VM에서 TEI(약 4GB)와 빌드가 겹쳐 메모리 부족] → 스왑 2GB를 문서에 넣고, 처음 띄울 때 모델 내려받기(2.3GB)와 빌드를 나눠 하는 순서를 적는다.
- [VM에서 빌드하므로 배포마다 빌드 시간] → 의존성 층을 먼저 만들어 소스만 바뀌면 빠르다. 레지스트리는 미룬다.
- [Swagger가 바깥에 열림] → 모든 API가 토큰을 요구한다. 끄기와 안내 편집 화면은 미룰 일로 적는다.
- [시드의 가짜 서지가 배포 DB의 공용 `books`에 들어감] → 데모 DB에서만 시드를 돌리고, 채움 뒤에 돌리며, 겹침 수를 먼저 본다. 실제 기관을 받는 DB에는 시드를 돌리지 않는다고 운영 문서에 적는다.
- [자동 백업 없음] → 업데이트 전 수동 백업을 절차의 첫 단계로 둔다. 자동 백업은 미룬다.
- [CI의 시간 의존 테스트·찾기 속도 테스트가 느린 러너에서 흔들림] → 처음 CI 결과를 보고 흔들리는 테스트가 있으면 알린다(테스트 기준을 바꾸려면 따로 묻는다).

## Migration Plan

새 배포라 옮길 데이터가 없다. 업데이트는 `백업 → git pull → up -d --build`(앱이 시작할 때 마이그레이션). 되돌리기는 이전 커밋으로 `up -d --build` 하고, 마이그레이션이 바뀌었으면 업데이트 전 백업을 복원한다(다운그레이드 마이그레이션에 기대지 않는다).

## Open Questions

- Caddy·uv·setup-uv의 정확한 고정 버전: 구현 때 2주 이상 된 최신 버전으로 정한다.
- 데모 장서 파일의 권수와 형식: 사용자가 마련하면 C7 전에 호출 수를 다시 계산해 승인받는다.

## 미룰 일

- Swagger 끄기, 도서관 안내·어린이 구분 갱신 관리자 화면
- 자동 백업, 자동 배포(CD), 이미지 레지스트리
- Langfuse(또는 자체 호스팅 트레이싱)
- Playwright 연기 테스트
- VM 배포 실행(2026-11-30 사용자 결정, A안): VM·도메인·DNS 준비와 C5~C9(VM에 띄우기, 데모 장서 채움, VM의 데모 흐름, VM의 백업 복원). 절차는 `deploy/README.md`와 `docs/demo.md`에 있다
