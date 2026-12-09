# Proposal

## Why

데모 VM이 공개 주소(sslip.io 임시 이름)에 떠 있고, `deploy-demo-vm` 때 모르는 방문자가 로그인 화면을 열어 본 기록이 있다. 지금 공개 서버에는 구멍이 둘 있다.

1. **API 설명서**: `app/main.py`의 FastAPI가 기본값이라 `/docs`, `/redoc`, `/openapi.json`이 누구에게나 열려 있다. 데이터가 새지는 않지만 모든 경로와 입력 모양이 보인다.
2. **로그인 연속 실패**: 직원 로그인(`POST /auth/login`)과 운영자 로그인(`POST /operator/auth/login`)은 몇 번을 틀려도 막지 않는다. 기관 계정 아이디가 `<접두어>-admin`, `<접두어>-kiosk` 규칙이라 짐작하기 쉽다. 운영자 경로는 Caddy가 허용 IP에만 열어 주므로, 실제로 열려 있는 것은 직원 로그인이다.

`docs/roadmap.md` 미룬 일의 "공개 서버 잠그기"(`deploy-demo-vm`에서 미룸)를 이번에 한다(2026-12-10 탐색 결정). MVP 우선이라 가장 단순하게 동작하는 안으로 하고, 품질을 높이는 안은 미룰 일로 적는다.

## What Changes

- **API 설명서 켜기 설정**: 환경 필드 `api_docs_enabled`를 더한다(처음 값은 켬). 꺼지면 `/docs`, `/redoc`, `/openapi.json`이 모두 404다. 내 PC 개발 환경은 지금처럼 켜 두고, 배포 compose(`deploy/docker-compose.yml`)의 앱 `environment:`에 `API_DOCS_ENABLED: "false"`를 리터럴로 적는다. VM의 배포 `.env`는 고치지 않는다.
- **로그인 연속 실패 제한**: 직원 로그인과 운영자 로그인에 같은 규칙을 둔다.
  - 같은 로그인 아이디로 15분 안에 5번 실패하면 그때부터 15분 동안 막는다. 5번째 실패의 응답부터 429와 해요체 문구다.
  - 막힌 동안에는 비밀번호를 확인하지 않고 맞는 비밀번호도 429로 거절한다.
  - 로그인에 성공하면 그 아이디의 실패 기록을 지운다.
  - 없는 아이디도 있는 아이디와 똑같이 센다(막힘 문구로 계정이 있는지 드러나지 않게).
  - 아이디 기준으로만 센다. IP는 세지 않는다.
  - 실패 기록은 앱 프로세스 메모리에 둔다(워커 1개). 기한이 지난 기록은 지우고, 기록 칸 수에 상한(1만)을 둔다. 서버를 다시 켜면 기록이 비워진다.
  - 직원 로그인과 운영자 로그인의 기록은 따로 센다.
  - 이미 받은 토큰은 막힘과 상관없이 계속 쓴다.
- **로그인 아이디 길이**: 두 로그인 요청의 `login_id`를 100자까지로 제한한다(계정 열의 길이와 같다). 더 길면 422다. 메모리에 쌓이는 값의 크기를 묶기 위해서다.
- **로그인 화면의 막힘 문구**: 직원 로그인 화면(`/ui/login/`)과 운영자 현황판 로그인 칸이 429의 서버 문구를 그대로 보인다. 지금 직원 로그인 화면은 401 밖의 실패를 "잠시 뒤 다시 해 주세요."로 바꾼다.

**하지 않는 것**(미룰 일로 `docs/roadmap.md`에 적는다):

- 실패 기록을 DB에 두기: 워커를 늘리거나 재시작에도 기록을 남겨야 할 때
- IP 기준 상한, (아이디, IP) 짝 기준: 남이 일부러 틀려 진짜 관리자를 막는 일을 줄이는 방법
- 회원 휴대폰 번호 로그인의 실패 제한(문자 인증과 함께), 진짜 도메인, 비밀번호 규칙 강화, 2단계 인증

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `library/staff-auth`: 요구사항 "로그인 연속 실패 제한"을 더하고, "로그인과 토큰"에 로그인 아이디 길이(100자)를 더한다.
- `platform/operator-auth`: 요구사항 "운영자 로그인 연속 실패 제한"을 더하고, "운영자 로그인과 토큰"에 로그인 아이디 길이를 더한다.
- `platform/app-settings`: "환경 값과 코드값 분리"의 환경 필드 목록에 API 설명서 켜기를 더하고, 요구사항 "API 설명서 켜기"를 더한다.
- `platform/deployment`: 요구사항 "배포의 API 설명서 닫기"를 더한다.
- `platform/web-ui`: "로그인과 역할별 행선지"와 "운영자 화면 내주기와 로그인"에 막힘(429) 문구 표시를 더하고, "화면 경로가 API를 가리지 않음"의 API 문서 시나리오를 설명서가 켜진 설정으로 한정한다.

## Impact

- 새 파일: `app/core/login_limit.py`(실패 기록과 막기, 직원·운영자가 같이 쓴다), 테스트
- 고치는 파일: `app/core/config.py`(`api_docs_enabled`, `ENV_FIELDS`, 제한 코드값), `.env.example`, `app/main.py`(설명서 경로), `app/library/services/auth.py`, `app/operator/services/auth.py`, `app/library/schemas/auth.py`, `app/operator/schemas.py`, `app/web/public/login/` 스크립트, `deploy/docker-compose.yml`, `deploy/README.md`, `docker/app/start.sh`(워커 설명), `tests/conftest.py`, archive 때 `docs/roadmap.md`와 `CLAUDE.md`
- API: 두 로그인에 새 응답 429가 생기고, 100자가 넘는 아이디는 422다. 성공 응답 모양은 그대로다.
- 마이그레이션, 외부 호출, LLM 호출은 없다.
- 배포: 배포 버튼(Deploy 워크플로)으로 올린다. 이번 배포로 VM에는 `add-compact-search-columns`의 마이그레이션(키워드 검색 생성 열)도 처음 올라간다. 앱이 시작할 때 자동으로 적용하고, 그 전에 배포 스크립트가 DB를 백업한다. VM의 배포 `.env`는 고치지 않는다.
