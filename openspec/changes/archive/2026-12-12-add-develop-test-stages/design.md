# Design

## Context

- 저장소는 공개이고 혼자 개발한다. 배포는 main에서만 버튼으로 하고(`deploy.yml`), VM의 `deploy.sh`도 main만 받는다.
- 2026-12-11에 잰 시간: CI 약 2분 20초(pytest 1분 55초), 로컬 전체 pytest 4분 28초. CI는 이미 짧으므로 이 change의 목표는 CI 시간을 줄이는 것이 아니라 단계마다 다른 것을 보는 것이다.
- 앱 이미지는 시작할 때 `alembic upgrade head`를 하고, 실패하면 서버를 띄우지 않는다. 로그인 화면이 열리면 마이그레이션도 된 것이다.
- 지금 마이그레이션 테스트는 시드 데이터가 없는 테스트 DB에서 올리고 내린다.

## Goals / Non-Goals

**Goals:** CI가 통과하지 않은 코드는 develop과 main에 들어가지 않는다. main에 들어가기 전에 "VM에서 뜨는가"를 비슷하게 확인한다.

**Non-Goals:** VM과 똑같은 환경(Caddy, 임베딩 서버, 실제 데이터) 만들기. 실제 데이터의 마이그레이션은 여전히 배포의 백업이 지킨다.

## Decisions

### D1. develop은 모으는 곳, main은 배포할 버전

```text
main ← PR(배포할 때만) ← develop ← PR(change마다) ← change 브랜치
```

- 여러 change를 모아 배포하는 방식이라 맞는다. change마다 바로 배포하게 되면 develop은 절차만 늘리므로 그때 없앤다.
- develop → main은 merge commit으로 합친다. squash하면 두 브랜치의 기록이 갈라져 다음 PR에서 충돌한다.
- 급한 수정은 main에서 브랜치를 만들어 main으로 PR을 보내고, 합친 뒤 develop에서 만든 브랜치에 main을 합쳐 develop으로 PR을 보낸다(main을 바로 보내는 PR은 develop의 "최신 상태에서만 합치기"에 막힌다).
- 안 고른 것: develop에 바로 push하기(CI 결과가 들어간 뒤에 나온다), develop 없이 main만 쓰기(배포 전 검사를 둘 자리가 [Deploy] 안뿐이다).

### D2. CI는 PR에서만 돈다

- `on: pull_request`만 둔다. 대상 브랜치를 거르지 않는다.
- 합친 뒤 다시 돌지 않아도 되는 근거: PR의 CI는 대상 브랜치와 합친 결과를 검사하고, develop의 보호 규칙이 "최신 상태에서만 합치기"를 요구한다. main은 develop과 급한 수정만 받으므로 이 요구를 켜지 않는다.
- 나빠지는 점: uv 캐시가 PR마다 따로 생겨 새 PR의 첫 실행은 내려받기부터 한다. 감수한다.

### D3. 같은 PR의 이전 실행은 취소한다

- `concurrency`의 묶음 이름에 PR 번호를 넣고 `cancel-in-progress: true`.
- `deploy.yml`은 `false` 그대로다. 배포를 중간에 끊으면 안 된다.

### D4. 배포 전 검사는 `ci.yml`의 `release` 작업 하나

- `if: github.base_ref == 'main'`. `test` 작업과 나란히 돈다.
- 순서는 `deploy/check_release.sh`에 둔다. 로컬에서도 돌릴 수 있다.
  1. 대상 브랜치(main)를 임시 worktree로 꺼내, 빈 DB에 그 코드로 마이그레이션과 시드를 넣는다.
  2. 주요 표(기관, 직원, 회원, 사본, 대출)의 행 수를 적는다.
  3. 새 코드로 앱 이미지를 만들고 그 DB에 띄운다. 시작 스크립트가 새 마이그레이션을 적용한다.
  4. 로그인 화면이 정해진 시간 안에 200인지 본다.
  5. 행 수가 2번과 같은지 본다.
- 실패하면 앱 컨테이너의 로그를 보여 준다. 가짜 데이터뿐이라 공개 기록에 나가도 된다(VM에서 도는 `deploy.sh`와 다르다).
- 시드 비밀번호는 워크플로에 적은 가짜 값이다. secret을 쓰지 않는다.
- DB를 지우고 다시 만들지 않는다. 주소를 잘못 주어도 개발 DB를 건드리지 않게, DB에 표가 하나라도 있으면 시작하지 않는다.
- 안 고른 것: 배포 compose 전체 띄우기(임베딩 모델 2.3GB와 HTTPS가 필요하다), 별도 워크플로 파일(보호 규칙에서 보는 검사가 흩어진다).

### D5. 필수 검사 이름

- develop: `test`. main: `test`, `release`.
- GitHub는 조건으로 건너뛴 작업을 통과로 본다. develop으로 만든 PR의 대상을 main으로 바꾸면 `release`가 건너뛴 채 통과로 보일 수 있다. 그래서 main으로 가는 PR은 늘 새로 만든다.

### D6. 기본 브랜치는 develop

- PR의 대상이 기본으로 develop이 되고, PR 본문의 `Close #번호`는 기본 브랜치에 합칠 때만 issue를 닫는다. main을 그대로 두면 change PR이 issue를 닫지 못한다.
- 나빠지는 점: [Deploy]의 브랜치 칸도 develop이 먼저 나온다. 그대로 누르면 건너뛰고 끝나므로 위험하지 않다.

### D7. 들어가는 순서

이 change의 PR은 마지막으로 main에 바로 보낸다. 대상이 main이라 `release` 작업이 스스로를 검사한다. 합친 뒤 main에서 develop을 만들고 보호 규칙을 건다.

## Risks / Trade-offs

- 러너와 VM의 환경이 달라 검사를 통과해도 배포가 실패할 수 있다 → 배포의 백업과 로그인 화면 확인은 그대로 둔다.
- 행 수를 일부러 바꾸는 마이그레이션은 검사에 걸린다 → 그 change의 tasks에 적고 스크립트를 함께 고친다.
- develop과 main이 벌어진다 → 배포할 때마다 맞춰진다. 급한 수정 뒤에는 D1대로 맞춘다.
