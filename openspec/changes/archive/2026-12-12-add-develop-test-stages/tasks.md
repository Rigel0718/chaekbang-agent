# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. GitHub 설정 화면은 사용자가 한다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다.

# 묶음 1: 저장소

## 1. CI 시작 조건

- [x] 1.1 `tests/platform/test_deployment.py`의 CI 테스트를 고친다(시나리오 "CI 작업 내용", "pull request에서만 돈다", "같은 pull request의 이전 실행 취소"). 확인: 새 검사가 실패한다
- [x] 1.2 `ci.yml`에서 main push를 빼고 `concurrency`를 더한다(design D2, D3). 확인: 1.1 통과

## 2. 배포 전 검사

- [x] 2.1 `deploy/check_release.sh`의 테스트를 쓴다(시나리오 "새 이미지가 이전 데이터 위에서 뜸", "이미지를 만들지 못함", "마이그레이션이 실패함", "데이터가 사라짐", "빈 DB가 아님"). `deploy.sh` 테스트처럼 가짜 명령을 쓴다. 확인: 스크립트가 없어 실패한다
- [x] 2.2 `deploy/check_release.sh`를 쓴다(design D4). 확인: 2.1 통과
- [x] 2.3 내 PC의 빈 임시 DB로 실제로 한 번 돌린다. 확인: 종료 코드 0, 걸린 시간을 적고 임시 DB·이미지·worktree를 지운다 (2026-12-12: 종료 코드 0, 22초. 이미지 층이 캐시에 있을 때다)
- [x] 2.4 실제로 실패하는지 본다: 임시로 실패하는 마이그레이션을 넣어 돌린 뒤 되돌린다. 확인: 종료 코드가 0이 아니고 로그가 보인다 (2026-12-12: 빈 DB에서는 되고 데이터가 있으면 실패하는 `NOT NULL` 열 추가를 잡음. 대출을 지우는 마이그레이션과 표가 있는 DB도 실패로 끝남)
- [x] 2.5 `ci.yml`에 `release` 작업을 더하고 시나리오 "main으로 갈 때만" 테스트를 쓴다. "비밀 없이 돈다" 테스트가 새 작업도 보는지 확인한다. 확인: 테스트 통과

## 3. 문서

- [x] 3.1 `CLAUDE.md`에 브랜치 규칙을 더하고(develop에서 만들고 develop으로 PR, main은 배포할 때만), `README.md`의 개발 흐름을 고친다. 확인: 두 문서의 순서가 같다
- [x] 3.2 `deploy/README.md` 14절에 "배포 전에 develop → main PR", "브랜치 칸에서 main 고르기", "급한 수정 뒤 develop 맞추기"를 더한다. 확인: 읽어서 순서가 이어진다

## 4. 묶음 1 마무리

- [x] 4.1 전체 pytest와 린트가 통과하고 시나리오마다 테스트가 있다. **멈춘다.** 커밋 메시지와 PR 텍스트를 준다
- [x] 4.2 이 change의 PR(대상 main)에서 `test`와 `release`가 모두 통과한다. 확인: 사용자가 알려 준다. `release`에 걸린 시간을 적는다 → 통과, `test` 약 3분·`release` 45초

# 묶음 2: GitHub 설정

사용자가 화면에서 한다. 묶음 1이 main에 들어간 뒤에 시작한다.

## 5. 브랜치와 보호 규칙

- [x] 5.1 main에서 develop을 만들어 push하고 기본 브랜치를 develop으로 바꾼다. 확인: 새 PR의 대상이 develop으로 나온다
- [x] 5.2 develop 보호 규칙: PR로만 합치기(승인 0명), 필수 검사 `test`, 최신 상태에서만 합치기. 확인: CI가 도는 동안 합치기 버튼이 막힌다 → 규칙 값은 GitHub API로 확인, 버튼은 5.4에서 함께 본다
- [x] 5.3 main 보호 규칙: PR로만 합치기(승인 0명), 필수 검사 `test`·`release`. 확인: 규칙 화면에 두 이름이 있다
- [ ] 5.4 다음 change의 PR(대상 develop)에서 확인한다: `release`는 건너뛰고, 연달아 push하면 이전 실행이 Cancelled가 되고, 합친 뒤 CI가 다시 돌지 않는다

## Workflow follow-up

- archive 전에 `docs/roadmap.md`(상태, 배포 구성, 미룬 일)와 `CLAUDE.md`의 "현재 단계"를 고친다.
