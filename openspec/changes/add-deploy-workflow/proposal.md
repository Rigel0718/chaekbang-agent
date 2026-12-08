# Proposal

## Why

CI(테스트·린트)는 있지만 배포는 VM에서 손으로 한다(`deploy/README.md` 8절: 백업 → `git pull` → `compose up -d --build`). 이 프로젝트는 데모·포트폴리오라 "PR → 검사 → 승인 → 배포 → 확인"이 저장소에 보여야 하고, 손 배포는 백업을 빠뜨리기 쉽다. 자동 배포는 `add-deploy`와 `deploy-demo-vm`에서 미룬 일이다.

## What Changes

작게 한다. 버튼으로 시작하고 승인을 거치는 배포 워크플로 하나다.

- `.github/workflows/deploy.yml`(새 파일): 버튼(`workflow_dispatch`)으로만 시작하고, GitHub Environment `demo`의 승인을 거친 뒤 돈다. main에서만 돌고 한 번에 하나만 돈다. 입력 칸은 없다.
- VM에는 IAP 터널로 들어간다. 러너는 GitHub가 실행마다 주는 짧은 토큰(OIDC)으로 GCP에 로그인한다. 저장소와 GitHub에 SSH 개인 키나 서비스 계정 키 파일을 두지 않는다.
- `deploy/deploy.sh`(새 파일): VM에서 도는 배포 순서다. DB 백업(`pg_dump -Fc`) → main 최신으로 맞추기 → `compose up -d --build` → 로그인 화면(`/ui/login/`) 응답 확인.
- 실패하면 알리기만 한다. 워크플로가 실패로 끝나고 이전 커밋과 백업 파일 이름을 보여 준다. 자동으로 되돌리지 않는다(되돌리기는 `deploy/README.md` 10절대로 사람이 한다).
- 저장소가 공개라 실행 기록도 공개다. 앱 로그와 `.env` 값은 실행 기록에 내보내지 않는다.
- `deploy/README.md`: "버튼으로 배포" 절을 더한다(한 번 하는 GCP·GitHub 설정, 누르는 방법, 실패했을 때). 8절은 손 배포로 남기고 새 절을 가리킨다.
- GCP 방화벽의 22번 포트를 IAP 범위(35.235.240.0/20)로 좁힌다(사용자가 화면에서 한다).
- `tests/platform/test_deployment.py`: 워크플로 파일 검사와 배포 스크립트 동작 테스트를 더한다.

묶음 둘로 나눈다. 묶음 1(저장소: 파일·테스트·문서)이 main에 들어가야 버튼이 보이므로, 묶음 1을 merge한 뒤 묶음 2(사용자의 GCP·GitHub 설정과 버튼 확인)로 간다.

**하지 않는 것**: main merge 때 자동 배포, 이미지 레지스트리(GHCR), 무중단 배포, 자동 되돌리기, 태그·커밋 골라 배포, 자동 백업 일정, 오래된 백업 지우기, Langfuse, self-hosted runner. 앱 코드·API·DB·화면은 바뀌지 않는다.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `platform/deployment`: 배포 워크플로의 요구사항을 더한다(시작과 승인, 인증과 권한, 배포 순서, 실패 때 동작, VM 접속 경로). 지금 있는 요구사항은 바뀌지 않는다.

## Impact

- 새 파일: `.github/workflows/deploy.yml`, `deploy/deploy.sh`
- 고치는 파일: `deploy/README.md`, `README.md`(배포 흐름 한 단락), `tests/platform/test_deployment.py`, `docs/roadmap.md`(archive 때)
- 새 `.env` 값 없음. `platform/app-settings`는 바뀌지 않는다
- 저장소 밖(사용자가 화면에서): GCP의 Workload Identity 풀·공급자, 배포용 서비스 계정과 역할, 방화벽 규칙. GitHub의 Environment `demo`(승인자, main만, 값 다섯 개)
- 의존성: 워크플로가 GitHub 액션 둘을 더 쓴다(GCP 로그인, gcloud 설치). 앱의 Python 의존성은 그대로다
- VM: 배포 때마다 `~/backups`에 백업 파일이 하나 생긴다
