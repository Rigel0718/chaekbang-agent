# Proposal

## Why

`add-deploy`에서 배포 묶음은 만들었지만 VM 배포(C5~C9)는 미뤘다. 그 뒤 change 셋(`register-books-from-file`, `remove-loan-mode`, `add-operator-dashboard`)이 지나가면서 배포 문서의 명령이 실패하고(`--loan-mode`), 화면 이름이 지금과 다르며, 운영자 현황판 주소(`/operator/*`, `/ui/operator/*`)가 인터넷에 그대로 열린다. 데모를 VM에 올리기 전에 이 셋을 고치고, 고친 문서대로 실제 VM에 띄워 확인한다.

## What Changes

묶음 둘로 나눈다. 묶음 1이 끝나면 멈추고 알린 뒤 묶음 2로 간다.

**묶음 1: 저장소 정리 (내 PC에서 확인)**

- `deploy/Caddyfile`: 운영자 경로(`/operator`, `/operator/*`, `/ui/operator`, `/ui/operator/*`)는 배포 `.env`의 허용 IP 목록에서 온 요청만 앱에 넘기고, 나머지는 404로 답한다. 목록이 비면 모두 404다.
- `deploy/.env.example`, `deploy/docker-compose.yml`, `check-samples/add-deploy.env`: 허용 IP 목록 키 `OPERATOR_ALLOWED_IPS`를 더한다.
- `deploy/README.md`: 기관 만들기의 `--loan-mode`를 지운다. 장서 넣기를 [도서 목록] → [도서 등록] 창의 "파일" 기준으로 고친다. 운영자 계정 만들기(`scripts/create_operator.py`)와 허용 IP 넣기·바꾸기 절을 더한다.
- `docs/demo.md`: [도서 분류] 위치, [책 목록] 이름, 영상 순서 10번(연체 안내는 이제 승인 없이 기본 양식), 데모 장서 설명(110권 파일)을 지금에 맞춘다.
- `check-samples/add-deploy.md`: C3의 `--loan-mode`를 지우고, C5~C9를 지금 화면과 GCP 기준으로 고치고, C10(운영자 현황판 로그인, 허용 안 된 IP에서 404)을 더한다.
- `tests/platform/test_deployment.py`: 새 시나리오의 테스트를 먼저 쓴다.

**묶음 2: VM 실행 (사용자가 명령을 한 줄씩 실행하고 결과를 붙여 넣는다)**

- C5 VM(GCP 무료 체험 `e2-standard-2`, 서울, Ubuntu 24.04, 디스크 40GB, 고정 외부 IP). 도메인 사기·DNS는 2026-12-08 사용자 결정으로 뺐고 주소는 임시 이름(`<IP>.sslip.io`)을 쓴다
- C6 띄우기(인증서, 로그인 화면, 바깥에서 DB 포트 닫힘, 임베딩 서버)
- C7 데모 기관 → 파일 등록(`import-samples/demo-collection.csv` 110권) → 채움 → 도서 분류 → 시드 → 임베딩 → 운영자 계정
- C8 데모 흐름, C9 백업 복원 뒤 건수 비교와 내 PC로 내려받기, C10 운영자 현황판과 IP 제한
- 돌리다 찾은 문서의 틀린 곳은 그 자리에서 고친다.

**하지 않는 것**: Swagger 끄기, 자동 백업, 자동 배포(CD), Langfuse, SSH 터널 방식.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `platform/deployment`: 앞단이 운영자 경로를 허용 IP 목록으로 막는 요구사항을 더하고, 배포 환경 값의 견본 키 집합에 허용 IP 목록 키를 더한다.

## Impact

- 배포 파일: `deploy/Caddyfile`, `deploy/docker-compose.yml`(Caddy 환경에 키 하나), `deploy/.env.example`
- 문서: `deploy/README.md`, `docs/demo.md`, `check-samples/add-deploy.md`, `check-samples/add-deploy.env`, archive 때 `docs/roadmap.md`와 `CLAUDE.md` "현재 단계"
- 테스트: `tests/platform/test_deployment.py`
- 앱 코드(`app/`)와 DB 스키마는 바뀌지 않는다. 운영자 API의 401 규칙(`platform/operator-auth`)도 그대로이고, 그 앞에 IP 제한이 한 겹 더 생긴다.
- 외부: GCP VM 한 대(무료 체험 90일), 외부 API 호출(C7 채움 최대 330회, C8 LLM 호출. 둘 다 실행 직전에 승인받는다)
- 개발 DB(`chaekbang`)는 건드리지 않는다. 묶음 1의 확인은 프로젝트 이름 `chaekbang-check`의 따로 띄운 compose로 한다.
