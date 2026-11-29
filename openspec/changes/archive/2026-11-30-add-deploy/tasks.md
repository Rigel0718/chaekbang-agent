# Tasks

모델 몫마다 끝나면 멈추고 알린다. 확인 절차는 `check-samples/add-deploy.md`(git 제외)에 C1, C2…로 적는다(design D10). docker 컨테이너를 켜는 일, 외부 API·LLM 호출은 먼저 알리고 승인을 받는다.

## 1. 기관 만들기 (Opus, 경계 작업)

- [x] 1.1 `app/library/services/setup.py`를 새로 만든다: `create_library`(design D6). 이름·로그인 아이디 겹침이면 `ConflictError`, 기관·관리자·키오스크·안내 처음 값(화–토 10:00–18:00, 공휴일 휴관, 연락처 없음)을 한 트랜잭션으로. 안내 값은 `GuideUpdate`로 검증한다. 확인: `tests/library/test_library_setup.py`(새로 만든다)에 library-setup의 "새 외부 대출 기관", "대출 기간", "처음 안내", "다른 기관에는 안 생긴다", "이름이 겹친다", "로그인 아이디가 겹친다" 테스트
- [x] 1.2 `scripts/create_library.py`를 새로 만든다: 인자 `--name`, `--loan-mode`, `--loan-days`, `--prefix`, 순서는 인자 → DB·마이그레이션 확인(`check_migrations` 재사용) → 겹침 → 비밀번호 두 번(`getpass`, 주입 가능) → 쓰기. 실패는 한 줄 + 종료 코드 1, 성공 출력은 기관 id·이름·두 로그인 아이디. 확인: "짧은 비밀번호", "두 입력이 다르다", "출력에 비밀번호가 없다"(capsys로 표준 출력·오류 검사), "마이그레이션 전" 테스트
- [x] 1.3 `app/library/README.md`에 기관 만들기 service가 스크립트 전용임을 적고, 루트 `CLAUDE.md`의 자주 쓰는 명령에 스크립트 한 줄을 더한다. 확인: 두 문서에 스크립트 이름이 있다
- [x] 1.4 `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 2. 배포 묶음 (Opus, 경계 작업)

- [x] 2.1 `Dockerfile`, `.dockerignore`, `docker/app/start.sh`를 새로 만든다(design D2, D3). uv와 base 이미지는 고정 태그. 확인: `tests/platform/test_deployment.py`(새로 만든다)에 deployment "잠금 파일대로 실행 의존성만", "비밀과 제외 데이터는 이미지 밖"(`.gitignore`의 `evals/` 데이터 폴더를 읽어 비교), "마이그레이션 뒤 서버" 테스트
- [x] 2.2 `deploy/docker-compose.yml`, `deploy/Caddyfile`, `deploy/.env.example`을 새로 만든다(design D1, D4, D5). 확인: "바깥 포트는 앞단만", "개발 compose와 같은 이미지", "임베딩 서버가 기본으로 뜬다", "도메인은 환경 값", "첫 주소는 로그인 화면"(Caddyfile의 `/` 넘김), "견본 키 집합", "compose가 정하는 주소", "저장소에 배포 `.env`가 없다"(`git check-ignore deploy/.env`) 테스트
- [x] 2.3 `tests/core/test_config.py`의 임베딩 비교를 배포용 compose까지 넓힌다. 확인: app-settings "배포용 compose와 설정이 같다" 테스트(모델 이름·입력 한도·`TEI_MODEL_ID`)
- [x] 2.4 `.github/workflows/ci.yml`을 새로 만든다(design D7, actions·setup-uv 고정 버전). 확인: "CI 작업 내용", "비밀 없이 돈다" 테스트
- [x] 2.5 `check-samples/add-deploy.md`에 C1~C4를 적는다: 어디서(개발 PC 터미널, 브라우저, GitHub), 무엇을 실행하면, 무엇이 보여야 하는지, 앞 단계 의존. C2는 확인용 프로젝트 이름과 확인용 `.env`(`check-samples/add-deploy.env`, `DOMAIN=localhost`)로 개발 DB와 따로 띄운다. 확인: 파일에 C1~C4와 각 단계의 기대 결과가 있다
- [x] 2.6 `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 3. 로컬 확인 (Opus, 사용자와 함께)

- [x] 3.1 컨테이너를 켠다고 먼저 알리고 C1(이미지 빌드, 이미지 안에 `.env`·`check-samples` 없음)을 돈다. 확인: C1 기대 결과와 같다
- [x] 3.2 C2(확인용 배포 compose, 임베딩 서버 빼고) → C3(기관 만들기)를 돈다. 확인: 빈 DB 마이그레이션, `https://localhost` 로그인 화면, `/` 넘김, 호스트 5432·8000 연결 거부, 기관 만들기 성공·실패 사례. 끝나면 확인용 compose를 볼륨과 함께 내린다
- [x] 3.3 C1~C3에서 고친 것을 반영하고 테스트·린트 통과 뒤 멈추고 알린다(C4 CI는 사용자가 push한 뒤 본다)

## 4. 운영·데모 문서 (Sonnet, 문서)

- [x] 4.1 `deploy/README.md`를 새로 만든다(design D8): VM 준비(Docker, 방화벽 22·80·443, 스왑 2GB), DNS, 저장소 받기, `.env` 채우기(DB 비밀번호는 영문·숫자), 띄우기와 모델 내려받기 기다리기, 기관 만들기, 장서 가져오기 → 채움(호출 수 안내) → `POST /children/refresh` → 임베딩 `--incremental`, 업데이트, 백업(`pg_dump -Fc`, VM 밖으로 내려받기)과 되돌리기(이전 커밋 + 백업 복원), 로그 보기, 실제 기관 DB에는 시드를 돌리지 않는다는 주의. 확인: 명령이 모두 `docker compose -f deploy/docker-compose.yml` 꼴이고 C2에서 쓴 명령과 같다
- [x] 4.2 `docs/demo.md`를 새로 만든다: 데모 기관 두 곳 준비 순서(데모 기관 만들기 → 가져오기 → 시드 ISBN 겹침 수 확인 → 채움 → 어린이 갱신 → 시드 → 임베딩)와 영상 순서(design D8). 확인: 순서가 design과 같고 각 단계에 화면·명령이 있다
- [x] 4.3 루트 `README.md`의 지난 "현재 단계" 문장을 지우고 배포·데모 문서로 잇는다. 확인: 두 링크가 있다
- [x] 4.4 `check-samples/add-deploy.md`에 C5~C9를 적는다(design D10): VM에서 실행할 명령, 브라우저에서 볼 것, 바깥 PC에서 포트 닫힘 확인 명령, 겹침 수 SQL, 호출 수 계산과 승인 지점, 백업 복원 건수 비교. 확인: 단계마다 어디서·무엇을·기대 결과·의존이 있다
- [x] 4.5 `uv run ruff check . && uv run ruff format --check .`와 `uv run pytest tests/platform` 통과 뒤 멈추고 알린다

## 6. 백업 복원 고침 (Opus, 경계 작업. 5번보다 먼저)

4번을 하다가 찾았다(2026-11-27): 지금 스키마의 `pg_dump` 백업은 `ko_jamo_starts`가 `ko_jamo`를 스키마 이름 없이 불러 `pg_restore`가 멈춘다.

- [x] 6.1 마이그레이션 하나를 새로 만든다: `ko_jamo_starts`를 `public.ko_jamo`를 부르게 바꾼다(그 밖의 본문은 지금 head의 정의 그대로, downgrade는 이전 정의). 저장된 값은 다시 계산하지 않는다. 확인: database-schema "검색 경로가 빈 상태의 찾기 키" 테스트, 기존 찾기 키·속도 테스트 통과, upgrade·downgrade·다시 upgrade
- [x] 6.2 임시 DB 둘로 마이그레이션 → 시드 → `pg_dump -Fc` → `pg_restore --exit-on-error`를 돌려 "백업 복원"을 확인한다. 확인: 복원 종료 코드 0, 주요 테이블 건수가 같다
- [x] 6.3 개발 DB를 백업한 뒤(명령은 `&&`로 잇는다) `alembic upgrade head`를 사용자 승인 후 적용한다. 확인: 개발 DB의 리비전이 head, 책 건수 그대로
- [x] 6.4 `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 5. 확인 범위 (A안: 내 PC, 2026-11-30 사용자 결정)

- [x] 5.1 VM 배포(C5~C9: VM·도메인·DNS, 데모 장서 채움, VM의 데모 흐름, VM의 백업 복원)는 이번 change에서 하지 않고 미룰 일로 옮긴다(2026-11-30 사용자 결정: 첫 VM 배포는 배포를 익힌 뒤에, MVP는 내 PC에서 확인). 확인: design "미룰 일"과 `docs/roadmap.md`에 적혀 있다
- [x] 5.2 배포 묶음은 내 PC에서 확인했다(C1~C3: 이미지 내용, 빈 DB 마이그레이션, `/` 넘김·HTTP→HTTPS, 바깥 포트는 Caddy뿐, 기관 만들기 스크립트). 백업 복원은 6번 묶음에서 확인용 DB 둘로 건수가 같음을 확인했다
- [x] 5.3 `docs/demo.md`에 내 PC에서 데모를 띄우는 방법(`DOMAIN=localhost`)을 적는다. 데모 영상은 사용자가 그 순서로 따로 찍는다(change 밖, 외부 API·LLM 호출은 그때 승인). C4(CI 첫 실행)는 사용자가 push한 뒤 본다

## Workflow follow-up

- 사람이 확인한 뒤 archive한다. archive 전에 `docs/roadmap.md`의 25번을 `add-deploy`(Langfuse 뺌)로 고치고 상태, 확정된 기본값(배포 구성, Swagger 켜 둠), 미룰 일(design "미룰 일")을 적는다.
- PR은 제목·본문 텍스트만 준다(push는 사용자가 한다).
