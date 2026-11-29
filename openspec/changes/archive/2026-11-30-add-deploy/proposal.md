# Proposal

## Why

MVP 기능은 모두 archive됐지만 서비스는 개발자 PC에서만 돈다. 실제 도서관 PC 브라우저에서 열 수 있는 주소와 데모가 있어야 MVP를 보여 줄 수 있다. 로드맵의 `add-observability-deploy`(Langfuse, 배포, README, 데모)에서 Langfuse를 빼고(실행 기록은 `agent_runs`에 있고, 클라우드 Langfuse는 대화 글을 외부로 보낸다) id를 `add-deploy`로 바꾼 MVP 마지막 change다.

## What Changes

- **새로 만든다** 앱 컨테이너: `Dockerfile`과 `.dockerignore`. 개발 의존성 없이 잠금 파일대로 설치하고, 비밀 값(`.env`)과 저장소에 넣지 않는 데이터 폴더는 이미지에 들어가지 않는다. 컨테이너는 시작할 때 마이그레이션을 적용하고, 실패하면 서버를 띄우지 않는다.
- **새로 만든다** 배포용 compose(`deploy/docker-compose.yml`, 지금 compose와 따로): 앱, DB, 임베딩 서버(TEI), Caddy. 바깥에 여는 포트는 Caddy의 80·443뿐이고 DB·임베딩 서버·앱 포트는 열지 않는다. Caddy는 도메인 인증서를 자동으로 받아 HTTPS로 앱에 넘기고, `/`는 로그인 화면으로 보낸다.
- **새로 만든다** 기관 만들기 스크립트(`scripts/create_library.py`): 기관(이름, 운영 방식, 대출 기간), 관리자·키오스크 계정, 도서관 안내의 운영 시간 처음 값을 한 트랜잭션으로 만든다. 비밀번호는 실행할 때 화면에서 받고 인자·환경변수·출력·로그에 남기지 않는다.
- **새로 만든다** CI(`.github/workflows/ci.yml`): GitHub Actions에서 pgvector DB 서비스로 pytest, ruff 검사와 포맷 확인.
- **새로 만든다** 운영 문서(`deploy/README.md`): VM 준비, `.env` 값, 띄우기, 기관 만들기, 장서 가져오기 뒤 채움·임베딩, 백업과 되돌리기. 루트 README는 지난 "현재 단계" 문장을 고치고 운영 문서로 잇는다.
- **새로 만든다** 데모 문서(`docs/demo.md`): 데모 기관 두 곳(가져온 외부 대출 데모 기관 + 시드의 자체 대출 기관 햇살) 준비 순서와 데모 영상 순서.
- 임베딩 모델 이름·입력 한도의 일치 검사를 배포용 compose까지 넓힌다.
- 백업이 복원되도록 SQL 함수 `ko_jamo_starts`를 고치는 마이그레이션 하나(구현 중 발견, design D11).
- Swagger(`/docs`)는 배포에서도 켜 둔다(안내를 고치는 화면이 없어 `PUT /library/guide`가 Swagger로만 열린다). 바꾸는 코드 없음.

하지 않을 것: Langfuse, Playwright 연기 테스트, 자동 배포(CD), 여러 VM, 자동 백업, 기능·화면·프롬프트 바꾸기.

## Capabilities

### New Capabilities
- `platform/deployment`: 배포 묶음(앱 이미지, 배포용 compose, 바깥 포트, HTTPS 앞단, 시작 때 마이그레이션, 비밀 값 제외)과 CI가 지켜야 할 것
- `platform/library-setup`: 운영자가 새 기관과 첫 계정·운영 시간을 만드는 스크립트

### Modified Capabilities
- `platform/database-schema`: `pg_dump` 백업이 그대로 복원돼야 한다는 요구사항을 더한다
- `platform/app-settings`: "임베딩 서버와 같은 모델·입력 한도"를 배포용 compose의 임베딩 서버에도 적용한다

## Impact

- 새 파일: `Dockerfile`, `.dockerignore`, `docker/app/start.sh`, `deploy/docker-compose.yml`, `deploy/Caddyfile`, `deploy/.env.example`, `deploy/README.md`, `scripts/create_library.py`, `app/library/services/setup.py`, `.github/workflows/ci.yml`, `docs/demo.md`, 테스트(`tests/platform/test_deployment.py`, `tests/library/test_library_setup.py`)
- 고치는 파일: `tests/core/test_config.py`(배포 compose 비교), `README.md`(현재 단계 문장, 운영 문서 링크)
- API·화면·프롬프트 변경 없음. DB는 함수 정의 하나만 바뀐다(테이블·값 그대로). 새 의존성 없음(compose 파일 읽기는 이미 있는 PyYAML 또는 텍스트 읽기)
- 외부: 사용자가 VM(메모리 약 8GB), 도메인, DNS를 준비한다. 데모 장서 채움은 권당 외부 API 최대 3회(100~200권이면 최대 300~600회)이고 실행 전에 승인을 받는다
