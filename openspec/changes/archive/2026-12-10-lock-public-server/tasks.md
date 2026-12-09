# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 이 change에는 DB 마이그레이션이 없다. 사용자가 손으로 하는 단계는 명령을 줄이지 않고, 어느 창(내 PC의 WSL 터미널·저장소 폴더 `/home/pollux/chaekbang-agent`, 브라우저, GitHub 화면)에서 하는지 함께 준다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다.

## 1. 실패 기록 (`app/core/login_limit.py`)

- [x] 1.1 `tests/core/test_login_limit.py`에 기록 자체의 테스트를 쓴다: 5번째 시도에서 막힘, 막힌 동안 `check`가 기록을 늘리지 않음, 첫 시도에서 15분 뒤 새로 셈, 막힘이 끝난 뒤 새로 셈, `clear`, 아이디마다 따로, 두 인스턴스가 섞이지 않음, 기한이 지난 칸 지우기(스펙 staff-auth "기한이 지난 기록"), 상한을 넘으면 가장 오래된 칸부터 지우기("기록 수 상한", 상한은 인스턴스 인자로 작게). 시각은 `clock.now`를 바꿔 끼운다. 확인: 새 테스트가 실패한다(모듈 없음)
- [x] 1.2 `app/core/login_limit.py`를 쓴다(design D1·D3·D5): `LoginLimiter`(`check`, `record_attempt`, `clear`, `__len__`), 막힘 문구 상수, `STAFF_LOGIN_LIMITER`·`OPERATOR_LOGIN_LIMITER`. `tests/conftest.py`에 두 기록을 테스트마다 비우는 자동 fixture를 더한다. 확인: 1.1 통과, `tests/platform/test_package_layers.py` 통과

## 2. 직원 로그인

- [x] 2.1 `tests/library/test_auth_api.py`에 요구사항 "로그인 연속 실패 제한"·"막힌 동안의 로그인"·"실패 기록의 보관"의 API 시나리오 테스트를 쓴다(다섯 번째 실패, 없는 아이디도 같음, 사용 중지된 계정, 15분이 지난 실패, 아이디마다 따로, 막힌 동안 맞는 비밀번호와 세션 수, 막힘이 끝난 뒤, 끝난 뒤의 실패, 성공하면 지움, 이미 받은 토큰, DB에 쓰지 않음). "로그인과 토큰"의 "너무 긴 로그인 아이디"도 쓴다. 테스트 docstring에 요구사항 이름을 적는다. 확인: 새 테스트가 실패한다
- [x] 2.2 `app/library/schemas/auth.py`의 `LoginRequest.login_id`에 `max_length=100`, `app/library/services/auth.py`의 `login`에 design D2 순서(`check` → `record_attempt` → 계정 읽기 → 실패면 막힘 여부로 429/401 → 성공이면 `clear`)를 넣는다. 확인: 2.1 통과, `tests/library/test_auth_api.py` 전체 통과

## 3. 운영자 로그인

- [x] 3.1 `tests/operator/test_operator_auth.py`에 요구사항 "운영자 로그인 연속 실패 제한"의 시나리오 넷과 "운영자 로그인과 토큰"의 "너무 긴 로그인 아이디" 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 3.2 `app/operator/schemas.py`의 `OperatorLoginRequest.login_id`에 `max_length=100`, `app/operator/services/auth.py`의 `login`에 `OPERATOR_LOGIN_LIMITER`로 같은 순서를 넣는다. 확인: 3.1 통과, `tests/operator/` 전체 통과

## 4. API 설명서 켜기

- [x] 4.1 `tests/core/test_config.py`에 "처음 값", "API 설명서 켜기는 환경변수를 읽는다"를, 새 테스트(`tests/platform/test_api_docs.py`)에 "켠 설정", "끈 설정"(design D6의 작은 `FastAPI`)을 쓴다. `tests/platform/test_deployment.py`에 "compose의 설명서 끄기", "견본에 없음"을 쓴다. 확인: 새 테스트가 실패한다
- [x] 4.2 `app/core/config.py`에 `api_docs_enabled: bool = True`와 `ENV_FIELDS` 항목, 루트 `.env.example`에 `API_DOCS_ENABLED=true`(설명 한 줄), `app/main.py`에 `api_docs_paths(settings)`와 `FastAPI(..., **api_docs_paths(get_settings()))`, `deploy/docker-compose.yml` 앱 `environment:`에 `API_DOCS_ENABLED: "false"`(설명 한 줄)를 넣는다. 확인: 4.1 통과, `tests/core/test_config.py`(`.env.example` 키 비교 포함)와 `tests/platform/test_web_ui.py`의 `test_api_docs_still_served` 통과

## 5. 화면

- [x] 5.1 `tests/platform/test_web_ui.py`에 "막힘 문구를 보이는 갈래"(직원 로그인 스크립트의 실패 처리에 `limit`이 서버 문구 갈래에 있음)와 "운영자 로그인의 막힘 문구"(운영자 스크립트가 `error.detail || GENERIC_ERROR`)를 쓴다. 확인: 직원 쪽은 실패, 운영자 쪽은 지금도 통과함을 알린다
- [x] 5.2 `app/web/public/login/` 스크립트의 실패 처리에서 `unauthorized`와 `limit`이 서버 문구를 보이게 하고 주석을 고친다(design D7). 확인: 5.1 통과

## 6. 문서와 전체 확인

- [x] 6.1 `deploy/README.md`(배포에서는 `/docs`가 404이고 개발 PC에서만 열림, 로그인 막힘이 있다는 것과 막혔을 때 15분 기다림), `README.md`의 Swagger 줄(개발 환경에서만), `docker/app/start.sh`의 워커 설명(워커를 늘리면 로그인 실패 기록을 DB로 옮겨야 함), `app/library/README.md`·`app/operator/README.md`의 인증 설명(실패 제한이 `app/core/login_limit.py`에 있음)을 고, `CLAUDE.md` 코딩 규칙의 `.env` 값 목록에 "API 설명서 켜기"를 더한다(구현 중 추가). 확인: 바뀐 줄을 알린다
- [x] 6.2 전체 `uv run pytest`와 `uv run ruff check . && uv run ruff format --check .`가 통과한다. 확인: 통과 수를 알린다
- [x] 6.3 내 PC에서 브라우저로 확인한다(스펙 web-ui "막힌 로그인"). 사용자가 서버를 띄운다(내 PC의 WSL 터미널, 저장소 폴더):
  ```bash
  cd /home/pollux/chaekbang-agent && docker compose up -d db && uv run uvicorn app.main:app --reload
  ```
  브라우저에서 `http://localhost:8000/ui/login/`을 열고 아이디 `no-such-user`, 비밀번호 `wrong-pass-1`로 5번 [로그인]한다. 확인: 1~4번째는 "아이디나 비밀번호를 확인해 주세요.", 5번째는 "로그인을 여러 번 실패해서 잠시 막았어요. 15분 뒤에 다시 해 주세요."가 보이고, `http://localhost:8000/docs`는 열린다. 서버는 터미널에서 Ctrl+C로 끈다(기록도 사라진다)
- [x] 6.4 **멈춘다.** 한 일을 요약하고 커밋할지 묻는다. PR 제목·본문 텍스트를 준다(push와 gh는 쓰지 않는다)

## Workflow follow-up

- 배포(사용자가 PR을 main에 합친 뒤): GitHub 저장소 화면의 [Actions] 탭 → 왼쪽 [Deploy] → [Run workflow] → 브랜치 `main` → [Run workflow] → 실행을 열어 [Review deployments] → `demo` 체크 → [Approve and deploy]. 이번 배포로 VM에 `add-compact-search-columns`의 마이그레이션(생성 열)이 처음 올라간다. 앱이 시작할 때 자동으로 적용하고 그 전에 `deploy.sh`가 백업한다. 실행 기록 끝의 백업 파일 이름을 적어 둔다. VM의 `deploy/.env`는 고치지 않는다.
- 배포 뒤 확인(내 PC의 WSL 터미널). 첫 줄의 주소만 브라우저 주소창에 보이는 지금 데모 주소(`…sslip.io`)로 바꿔 넣는다:
  ```bash
  ADDR=https://여기에-데모-주소.sslip.io
  ```
  ```bash
  for p in /docs /redoc /openapi.json /ui/login/; do echo "$p $(curl -s -o /dev/null -w '%{http_code}' "$ADDR$p")"; done
  ```
  통과: `/docs 404`, `/redoc 404`, `/openapi.json 404`, `/ui/login/ 200`. 그다음 브라우저에서 데모 주소의 로그인 화면을 열고 없는 아이디(`no-such-user`)로 5번 틀려 막힘 문구를 본다(진짜 관리자 아이디로는 하지 않는다. 15분 막힌다).
- archive 때: `docs/roadmap.md`의 이 change 줄과 미룬 일("공개 서버 잠그기"를 끝남으로, 새 미룬 일: 실패 기록을 DB로, IP 기준 상한·(아이디, IP) 짝 기준, 회원 번호 로그인 실패 제한은 문자 인증과 함께 그대로, 진짜 도메인, 비밀번호 규칙 강화, 2단계 인증), 배포 구성 줄의 "Swagger는 켜 둠"을 고친다. `CLAUDE.md` "현재 단계"를 고친다.
