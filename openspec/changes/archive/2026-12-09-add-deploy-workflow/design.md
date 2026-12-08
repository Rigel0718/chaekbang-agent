# Design

## Context

동기는 proposal.md의 Why에 있다. 설계를 정하는 지금 상태만 적는다.

- 저장소는 **공개**다. 실행 기록(Actions 로그)도 누구나 본다. fork와 pull request를 누구나 만들 수 있다.
- VM은 GCP 무료 체험 `e2-standard-2`(서울) 한 대다. 접속은 GCP 콘솔의 브라우저 SSH만 쓰고, 내 PC에 SSH 키와 `gcloud`가 없다. 방화벽의 22번은 기본 규칙(0.0.0.0/0)으로 열려 있다.
- VM의 저장소는 브라우저 SSH 사용자의 홈(`~/chaekbang-agent`)에 있고, 그 사용자가 docker 그룹에 있다. 값은 `deploy/.env`(저장소에 없음)에 있다.
- 앱은 시작할 때 마이그레이션을 적용하고, 실패하면 뜨지 않는다. 그래서 로그인 화면 응답이 배포 성공의 신호다.
- 손 배포 순서(`deploy/README.md` 8·9절)와 되돌리기(10절)는 이미 문서에 있다. 이 change는 그 순서를 그대로 옮긴다.
- CI(`.github/workflows/ci.yml`)는 액션을 큰 버전 태그로 고정한다(`actions/checkout@v5`).
- 사용자가 정한 것(2026-12-08): VM 접속은 IAP 터널 + OIDC, 실패 때는 알리기만, 배포 대상은 main 최신만.

## Goals / Non-Goals

**Goals:**

- 버튼 한 번과 승인 한 번으로 손 배포와 같은 결과가 난다. 백업을 빠뜨릴 수 없다.
- GitHub와 저장소에 오래 가는 비밀(SSH 키, 서비스 계정 키)이 없다.
- 22번 포트가 지금보다 좁아진다.
- 배포 순서의 판단(백업 실패면 멈춤 등)은 pytest로 확인된다. 실제 VM에서만 보이는 것은 사람이 확인한다.

**Non-Goals:**

- 배포를 빠르게 하거나 끊김 없이 하는 것. 배포 중 몇 초~몇 분 화면이 열리지 않는 것은 그대로다.
- 실패한 배포를 기계가 고치는 것.
- VM을 처음 만드는 일의 자동화(1~7절은 손으로 한다).

## Decisions

### D1. 버튼으로만 시작하고 Environment 승인을 거친다

- `on: workflow_dispatch` 하나, 입력 없음. 작업에 `environment: demo`를 건다.
- Environment `demo`의 설정(사용자가 화면에서): 필수 검토자(본인), 배포 브랜치는 main만. 공개 저장소라 무료로 쓸 수 있다.
- 작업에 `if: github.ref == 'refs/heads/main'`도 둔다. Environment 설정이 빠져도 main 밖에서는 돌지 않게 두 겹으로 막는다.
- `concurrency`는 묶음 이름 `deploy-demo`, `cancel-in-progress: false`. 띄우는 도중에 끊기면 안 된다.
- 이유: 마이그레이션이 앱 시작 때 돌기 때문에 서버 한 대에서는 배포 시점을 사람이 정하는 쪽이 안전하다.
- 안 고른 것: main merge 때 자동 배포(위 이유), 태그로 배포(입력과 검사가 늘어난다).

### D2. VM 접속은 IAP 터널, 로그인은 OIDC

- 러너는 `google-github-actions/auth`로 Workload Identity 공급자에게 GitHub의 OIDC 토큰을 내고 배포용 서비스 계정의 짧은 토큰을 받는다. 그 뒤 `gcloud compute ssh --tunnel-through-iap`로 들어간다.
- SSH 키는 `gcloud`가 실행마다 러너에서 새로 만들어 VM의 메타데이터에 넣는다(`--ssh-key-expire-after`로 짧게). 오래 가는 키가 어디에도 남지 않는다.
- 접속하는 리눅스 사용자는 지금 브라우저 SSH로 쓰는 그 사용자다(저장소와 docker 권한이 그 사용자에게 있다).
- 공급자의 조건은 이 저장소의 `demo` 환경에서 온 토큰만 받는 것이다(`assertion.repository == '<소유자>/<저장소>' && assertion.environment == 'demo'`). 처음에는 `assertion.sub` 한 줄로 걸었지만 첫 실행에서 거절됐다(결과 절). fork의 pull request나 다른 브랜치의 워크플로는 이 토큰을 받지 못한다. 승인 없이는 `demo` 환경의 작업이 돌지 않으므로, 승인이 곧 접속의 문이다.
- 워크플로 권한은 `contents: read`, `id-token: write` 둘뿐이다.
- 액션 버전(2026-12-08에 각 저장소의 태그로 확인): `google-github-actions/auth@v3`(최신 v3.0.0), `google-github-actions/setup-gcloud@v3`(최신 v3.0.1). `actions/checkout`은 v7까지 나왔지만 CI와 같은 `@v5`를 쓴다(올리기는 미룬다).
- 22번 방화벽은 IAP 범위(35.235.240.0/20)만 남긴다. 집 IP가 바뀌어도 상관없다.
- 안 고른 것:
  - SSH 키를 Secrets에: 단순하지만 22번을 전체에 열어 둬야 하고 오래 가는 키가 생긴다.
  - self-hosted runner: 공개 저장소에서는 남의 pull request가 VM에서 코드를 돌릴 수 있어 뺀다.
  - OS Login: 켜면 브라우저 SSH의 사용자 이름이 바뀌어 지금 홈의 저장소와 어긋난다.

### D3. GitHub에 두는 값은 다섯 개, 모두 Environment `demo`의 secret

| 이름 | 값 |
| --- | --- |
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | 공급자의 전체 이름(`projects/<번호>/locations/global/workloadIdentityPools/<풀>/providers/<공급자>`) |
| `GCP_SERVICE_ACCOUNT` | 배포용 서비스 계정의 이메일 |
| `GCP_PROJECT_ID` | 프로젝트 ID |
| `GCP_ZONE` | VM의 영역 |
| `DEPLOY_SSH_TARGET` | `<리눅스 사용자>@<VM 이름>` |

- 이 값들은 비밀번호 같은 비밀은 아니다. 그래도 secret으로 두는 이유는 공개 실행 기록에서 가려지기 때문이다. 다만 VM 이름은 `<리눅스 사용자>@<VM 이름>` 한 덩어리의 일부라 따로는 가려지지 않는다(결과 절, 그대로 두기로 함).
- 저장소 파일에는 이름만 있고 값이 없다. 도메인과 VM의 IP도 워크플로에 적지 않는다(D5).
- 새 `.env` 값은 없다.

### D4. 배포 순서는 저장소의 스크립트 하나(`deploy/deploy.sh`)

- 워크플로는 저장소를 체크아웃한 뒤 스크립트를 SSH의 표준 입력으로 보낸다(`--command 'bash -s' < deploy/deploy.sh`). VM에 있는 옛 스크립트가 아니라 main의 스크립트가 돈다.
- 스크립트가 표준 입력으로 들어오므로 두 가지를 지킨다: 본문을 함수 하나에 넣고 마지막 줄에서 부른다(bash가 끝까지 읽은 뒤 실행). 안에서 부르는 명령은 표준 입력을 `/dev/null`로 돌린다(`docker compose exec`가 남은 스크립트를 먹지 않게).
- 순서:
  1. `~/chaekbang-agent`로 간다. 브랜치가 main이 아니거나 추적되는 파일이 고쳐져 있으면 멈춘다.
  2. 이전 커밋을 적는다.
  3. 백업: 9절과 같은 `pg_dump -Fc`를 `~/backups/chaekbang-<날짜-시각>.dump`로. 실패하거나 크기가 0이면 멈춘다.
  4. 맞추기: `git fetch origin main` 뒤 `git merge --ff-only origin/main`.
  5. 띄우기: `docker compose -f deploy/docker-compose.yml up -d --build`.
  6. 응답 확인(D5).
  7. 이전 커밋, 새 커밋, 백업 파일 이름을 출력한다.
- `set -euo pipefail`을 쓰고 `set -x`는 쓰지 않는다(값이 기록에 찍히지 않게).
- 새 커밋이 없어도 3~6을 그대로 한다. 판단이 하나 줄고, `.env`만 바꾼 뒤 다시 띄울 때도 쓸 수 있다.
- 안 고른 것: 순서를 워크플로 YAML 안에 길게 쓰기(pytest로 동작을 볼 수 없다), VM의 스크립트를 그대로 부르기(스크립트를 고친 배포에서 옛 것이 돈다).

### D5. 응답 확인은 VM 안에서 앞단을 거쳐 한다

- `deploy/.env`에서 `DOMAIN` 한 줄만 읽어 `curl --resolve "<도메인>:443:127.0.0.1" https://<도메인>/ui/login/`을 5초 간격으로 60번(5분)까지 한다. 200이면 성공이다.
- Caddy와 인증서를 거치므로 손으로 브라우저를 여는 것과 같은 길이다. GitHub에 도메인 값을 둘 필요가 없다.
- 횟수와 간격은 환경변수(`DEPLOY_CHECK_TRIES`, `DEPLOY_CHECK_INTERVAL`)로 바꿀 수 있게 한다. 테스트가 기다리지 않게 하려는 것이다.
- 임베딩 서버가 준비됐는지는 보지 않는다. 준비 전에는 주제 검색이 키워드로 내려갈 뿐이고, 다시 만들어지는 일도 드물다.
- 안 고른 것: 러너에서 바깥 주소로 확인(도메인 값을 GitHub에 둬야 한다. 바깥에서 열리는지는 사람이 확인하는 단계에서 본다).

### D6. 실패하면 알리기만 한다

- 응답 확인이 실패하면 `docker compose ps`(서비스 상태)와 이전 커밋, 백업 파일 이름, "되돌리기는 `deploy/README.md` 10절"을 출력하고 1로 끝난다.
- **앱 로그는 출력하지 않는다.** 실행 기록이 공개인데 오류 문장에 회원 값이 섞일 수 있다. 로그는 브라우저 SSH로 VM에서 본다(11절). (propose 전 대화에서는 "앱 로그 끝부분을 보여 준다"고 했지만 공개 저장소라 뺐다.)
- 스크립트에는 DB 복원(`pg_restore`, `dropdb`), `git checkout <커밋>`, `git reset`, `down`이 없다.
- 이유: 자동 복원은 백업 뒤의 대출·신청을 지운다. 코드만 되돌리면 이미 적용된 마이그레이션과 어긋날 수 있다. 데모 서버 한 대에서는 사람이 로그를 보고 정하는 쪽이 낫다.

### D7. 테스트는 셋으로 나눈다

| 무엇 | 어떻게 |
| --- | --- |
| 워크플로 파일의 내용(시작 조건, 환경, 권한, 버전 고정, 표현식 없음, 터널 옵션) | `tests/platform/test_deployment.py`에서 YAML을 읽어 검사 |
| 배포 스크립트의 판단(순서, 백업 실패, 빈 백업, 브랜치, 고친 파일, 빨리 감기 실패, 응답 없음, 되돌리지 않음, 로그를 내보내지 않음) | 임시 폴더에 가짜 `git`·`docker`·`curl`을 두고 스크립트를 실제로 돌려, 부른 명령의 기록과 종료 코드와 출력을 본다 |
| 실제로 돌려야 보이는 것(승인 대기, 거절, main 밖, 실제 배포, 방화벽) | 사용자가 버튼을 눌러 확인하고 `check-samples/add-deploy-workflow.md`에 결과를 적는다 |

- 가짜 명령은 부른 인자를 파일에 한 줄씩 남기고, 환경변수로 "어느 명령에서 실패할지"를 받는다. `HOME`을 임시 폴더로 바꿔 스크립트가 진짜 저장소를 건드리지 않게 한다.
- 스크립트 테스트는 bash가 필요하다. CI 러너(Ubuntu)와 개발 PC(WSL)에 있다.
- 스펙의 시나리오마다 테스트 이름이나 docstring에 `[platform/deployment] 요구사항 / 시나리오`를 적는다(지금 파일의 방식).

### D8. 묶음을 둘로 나눈다

- 묶음 1(저장소): 테스트, 워크플로, 스크립트, 문서. 내 PC에서 끝난다. **버튼은 워크플로 파일이 main에 있어야 보이므로** 묶음 1을 merge해야 묶음 2를 할 수 있다.
- 묶음 2(사용자): GCP 설정 → GitHub Environment 설정 → 버튼 확인 → 방화벽 좁히기. Claude는 VM과 GCP·GitHub 화면에 닿지 않는다. 무엇을 어디에 넣을지만 알려 주고, 사용자가 결과를 알려 준다.
- 방화벽은 맨 뒤에 좁힌다. 순서는 IAP 범위 규칙을 먼저 더하고 → 버튼 배포와 브라우저 SSH가 되는지 보고 → 전체 허용 규칙을 끈다. 안 되면 규칙을 콘솔에서 다시 켠다(방화벽은 SSH 없이 콘솔에서 고칠 수 있다).

### D9. GCP에서 한 번 할 설정(문서에 적을 내용)

1. API 켜기: IAM Service Account Credentials, Security Token Service, Cloud IAP.
2. 서비스 계정 하나(배포용).
3. Workload Identity 풀과 OIDC 공급자: 발급자 `https://token.actions.githubusercontent.com`, 매핑 `google.subject = assertion.sub`와 `attribute.repository = assertion.repository`, 조건은 D2의 한 줄.
4. 서비스 계정에 "이 풀에서 이 저장소로 온 토큰이 이 계정을 쓸 수 있음"(`roles/iam.workloadIdentityUser`, 대상은 `attribute.repository`). `demo` 환경이 아닌 토큰은 3의 조건에서 걸러진다.
5. 서비스 계정의 역할: IAP 터널 사용(`roles/iap.tunnelResourceAccessor`), 프로젝트의 Compute 정보 읽기(`roles/compute.viewer`, 첫 실행에서 더함), VM에 SSH 키 넣기(그 VM의 `roles/compute.instanceAdmin.v1`), VM에 붙은 서비스 계정 쓰기(`roles/iam.serviceAccountUser`).
6. VM의 OS Login이 꺼져 있는지 확인한다(켜져 있으면 멈추고 알린다, D2).
7. 방화벽(D8의 순서).

정확한 역할 묶음은 첫 실행에서 확인한다(Risks). 문서에는 콘솔 화면 기준으로 적는다(내 PC에 `gcloud`가 없다). 콘솔의 Cloud Shell에서 쓸 명령도 함께 적는다.

## Risks / Trade-offs

- **역할이 모자라 첫 실행이 실패할 수 있다**(`gcloud compute ssh`가 프로젝트 정보를 읽거나 프로젝트 메타데이터에 키를 쓰려 할 때) → 묶음 2의 첫 단계를 "접속만 해 보는 확인"으로 둔다. 실패 문장에 빠진 권한 이름이 나오므로 그 권한만 더한다. 더한 것은 문서에 적는다.
- **실행마다 만드는 키 방식이 끝내 안 되면** → 멈추고 알린다. 대안은 "배포 전용 SSH 키를 Environment secret에 두고 IAP 터널로만 쓰기"다(22번은 그대로 IAP 범위만). 이 경우 스펙의 "SSH 개인 키 값이 없다" 시나리오를 먼저 고친 뒤 구현한다.
- **배포용 서비스 계정은 VM의 메타데이터를 고칠 수 있다**(키를 넣을 수 있으면 사실상 VM의 관리자다) → 권한을 프로젝트가 아니라 그 VM 하나에 주고, 공급자 조건을 `demo` 환경으로 좁히고, 환경에 승인을 건다.
- **22번을 좁힌 뒤 브라우저 SSH가 안 될 수 있다** → 콘솔의 브라우저 SSH는 IAP를 거칠 수 있지만 실제로 눌러 확인한다(D8). 안 되면 규칙을 콘솔에서 되돌린다.
- **버튼을 누른 뒤 승인 전에 main이 바뀌면 더 새 커밋이 배포된다** → 스크립트가 배포한 커밋을 출력한다. 혼자 쓰는 저장소라 받아들인다.
- **VM의 저장소가 main이 아닌 상태**(되돌리기 뒤 `git checkout <커밋>`) → 스크립트가 백업 전에 멈추고 지금 상태를 알린다. 10절 끝에 "다시 버튼 배포를 쓰려면 `git switch main`"을 적는다.
- **백업 파일이 쌓인다**(배포마다 하나, 디스크 40GB) → 데모 DB는 작다. 지우기는 미룬다.
- **액션의 큰 버전 태그는 움직인다**(`@v3`이 새 커밋을 가리킬 수 있다) → CI와 같은 방식으로 두고, 커밋 해시 고정은 미룬다.
- **이미지 빌드가 VM의 메모리를 쓴다** → 지금 손 배포와 같다. 스왑 2GB가 있다.
- **GCP 무료 체험이 2027-03-07쯤 끝난다** → VM을 지울 때 서비스 계정, 풀, 방화벽 규칙도 지운다(13절에 한 줄 더한다).

## Migration Plan

1. 묶음 1을 main에 merge한다. 이때는 아무 일도 일어나지 않는다(버튼이 생길 뿐이고, Environment와 GCP 설정이 없으면 실행은 로그인 단계에서 실패한다).
2. 묶음 2의 설정을 하고 버튼으로 한 번 배포한다.
3. 방화벽을 좁힌다.
4. 되돌리기: 워크플로를 쓰지 않으면 된다. 손 배포(8절)는 그대로 남아 있다. 방화벽은 콘솔에서 규칙을 다시 켠다. GCP의 풀과 서비스 계정은 지워도 서비스에 영향이 없다.

## 결과 (2026-12-09, 묶음 2)

확인표는 `check-samples/add-deploy-workflow.md`(저장소에 넣지 않음)이고 여기에 요약한다.

| 번호 | 결과 |
| --- | --- |
| W1 main이 아닌 브랜치 | 됨. 확인용 브랜치로 누르자 승인 요청 없이 건너뜀으로 끝났고 VM이 그대로였다 |
| W2 승인 대기에서 거절 | 됨. 승인 대기로 멈췄고, 거절하자 VM이 그대로였다 |
| W3 승인해서 배포 | 됨(세 번째 시도). VM 커밋이 main 최신이 됐고 백업 파일이 생겼고 로그인 화면이 열렸다. 1분 44초 |
| W4 실행 기록 | 됨. 프로젝트 ID·영역은 가려지고 앱 로그와 `.env` 값이 없다. VM 이름과 인스턴스 숫자 ID는 보인다 |
| W5 새 커밋 없이 한 번 더 | W8과 합쳤다(같은 일) |
| W6 전체 허용 규칙 끄기 | 됨. 브라우저 SSH가 된다 |
| W7 내 PC에서 22번 | 됨. 접속되지 않는다 |
| W8 한 번 더 배포 | 됨. 새 커밋 없이 53초 |

설계와 달랐던 곳:

- **공급자 조건**: `assertion.sub == 'repo:<소유자>/<저장소>:environment:demo'`는 "rejected by the attribute condition"으로 거절됐다. `assertion.repository`와 `assertion.environment` 두 값으로 바꾸고 서비스 계정의 대상을 `attribute.repository`로 바꾸자 로그인이 됐다. 까닭은 GitHub가 2026년에 바꾼 `sub` 형식(새 저장소는 소유자·저장소 이름 뒤에 ID가 붙는다)으로 본다. 실제 토큰을 들여다보지는 않았다.
- **더한 역할**: 프로젝트의 `roles/compute.viewer`. 없으면 `gcloud compute ssh`가 `compute.projects.get` 권한이 없다고 멈춘다.
- **SSH 키가 들어가는 곳**: `gcloud`는 프로젝트 메타데이터에 먼저 쓰려다 권한이 없어 실패하고 그 VM의 메타데이터에 쓴다. 실행 기록에 "failed"가 한 번 찍히지만 의도한 동작이다. `block-project-ssh-keys`는 넣지 않았다.
- **VM 이름이 실행 기록에 보인다**: secret이 한 덩어리라 부분은 가려지지 않는다. 비밀이 아니고 프로젝트 ID가 가려져 있어 그대로 둔다(사용자 결정).
- **백업 파일 권한**: 버튼 배포의 백업이 `-rw-rw-r--`로 만들어졌다. 폴더가 `drwx------`라 읽히지는 않았지만, 스크립트가 파일을 600으로 만들게 고쳤다(스펙에 시나리오 하나를 더함). 이 고침은 다음 배포부터 적용된다.
- **콘솔 화면 이름**: 방화벽 [수정] 버튼을 찾지 못했다. 문서는 Cloud Shell 명령으로 적었다.

## 미룰 일

- 공급자 조건을 저장소 이름 대신 바뀌지 않는 ID(`repository_id`, `repository_owner_id`)로 걸기.
- secret을 나눠 VM 이름까지 가리기.

- main merge 때 자동 배포, 태그·커밋 골라 배포, 버튼으로 되돌리기.
- 이미지 레지스트리(GHCR)에서 받아 띄우기(VM에서 빌드하지 않기), 무중단 배포.
- 자동 백업 일정, 오래된 백업 지우기, 백업을 VM 밖에 두기.
- 러너에서 바깥 주소로 한 번 더 확인하기, 배포 결과 알림(메일 말고 다른 곳).
- 액션을 커밋 해시로 고정하기, Dependabot으로 액션 버전 올리기.
- 임베딩 서버 준비까지 기다리기.
- Langfuse, Playwright 연기 테스트를 배포 뒤에 돌리기.
