# Proposal

## Why

지금은 change 브랜치를 바로 main에 합치고, CI는 PR과 main push에서 같은 전체 테스트를 두 번 돌린다(한 번에 약 2분 20초). 반대로 배포 직전에만 드러나는 것(앱 이미지가 만들어지는지, 데이터가 있는 DB에 새 마이그레이션이 되는지)은 아무 데서도 보지 않는다. main에 보호 규칙이 없어 CI가 실패해도 합칠 수 있다.

change를 모으는 develop과 배포할 버전인 main을 나누고, 단계마다 그 단계에서 알아야 할 것만 검사한다.

## What Changes

- **브랜치**: change 브랜치는 develop에서 만들고 PR도 develop으로 보낸다. develop → main PR은 배포할 때만 만든다. 배포([Deploy] 버튼, main만)는 그대로다.
- **`ci.yml`**:
  - PR에서만 돈다. main push에서 도는 것을 뺀다(PR에서 이미 본 코드다).
  - 같은 PR에 새 push가 오면 돌고 있던 이전 실행을 취소한다.
  - main으로 가는 PR에만 도는 `release` 작업을 더한다: 지금 main의 스키마와 시드 데이터를 만든 DB에 새 앱 이미지를 띄워, 마이그레이션이 되고 로그인 화면이 열리고 데이터 수가 그대로인지 본다.
- **`deploy/check_release.sh`**(새 파일): `release` 작업이 부르는 검사 순서.
- **문서**: `CLAUDE.md`(브랜치 규칙), `README.md`(개발 흐름), `deploy/README.md`(버튼을 누를 때 브랜치 `main` 고르기, 급한 수정 뒤 develop 맞추기).
- **GitHub 설정**(사용자가 화면에서): develop 만들기, 기본 브랜치를 develop으로, 두 브랜치의 보호 규칙.

커밋 전에 관련 테스트만 고르는 `scripts/test_changed.py`는 개발 도구라 change 없이 먼저 만들었다. 이 change의 범위가 아니다.

**하지 않는 것**: 자동 배포, CI에서 테스트 골라 돌리기, 로컬 병렬 실행(`pytest-xdist`), CI에서 임베딩 서버·표본·LLM 평가 돌리기, git hook. 앱 코드·API·DB·화면은 바뀌지 않는다.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `platform/deployment`: 요구사항 "CI"의 시작 조건을 바꾸고(PR마다, 이전 실행 취소), "배포 전 검사"를 더한다.

## Impact

- 새 파일: `deploy/check_release.sh`
- 고치는 파일: `.github/workflows/ci.yml`, `tests/platform/test_deployment.py`, `CLAUDE.md`, `README.md`, `deploy/README.md`, `docs/roadmap.md`(archive 때)
- 새 `.env` 값, 새 의존성, 새 비밀 값 없음
- 배포할 때마다 PR이 하나 늘어난다
