# Design

## Context

- 두 로그인 service(`app/library/services/auth.py`, `app/operator/services/auth.py`)는 모양이 같다. 아이디로 계정을 읽고(DB, `await`), 없으면 `verify_dummy`로 해시 한 번만큼 시간을 쓰고, 틀리거나 사용 중지면 같은 문구의 `AuthenticationError`(401)다. 실패를 어디에도 남기지 않는다.
- 앱은 uvicorn 워커 1개로 돈다(`docker/app/start.sh`, 끝난 대화 지우기 작업 때문). 그래서 프로세스 메모리 하나가 서버 전체의 기록이 된다.
- `--proxy-headers --forwarded-allow-ips '*'`로 띄워 `request.client.host`가 이미 Caddy가 넘긴 실제 IP다. 이번에는 IP를 쓰지 않지만, 나중에 IP 기준을 더할 때 따로 손볼 곳은 없다.
- `LimitExceededError`는 이미 429로 바뀐다(`app/main.py`). 직원 로그인 화면(`app/web/public/login/`)은 401만 서버 문구를 보이고, 운영자 현황판 로그인 칸은 이미 `error.detail`이 있으면 그대로 보인다.
- 설정은 `Settings` 하나이고 `.env`에서는 `ENV_FIELDS`만 읽는다. 루트 `.env.example`은 환경 필드 전부를 적어야 한다(`platform/app-settings`). 배포 compose는 `EMBEDDING_QUERY_ENABLED`를 `environment:`에 리터럴로 적는 선례가 있다.
- `FastAPI(...)`는 `app/main.py`를 import할 때 한 번 만들어진다. 설명서 경로는 그때 정해진다.

## Goals / Non-Goals

**Goals**

- 같은 아이디로 짐작해 넣는 시도를 15분에 5번으로 묶는다(직원·운영자).
- 막힘 문구와 응답으로 계정이 있는지 드러나지 않는다.
- 배포에서는 설명서 세 경로가 닫히고, 개발에서는 지금처럼 열린다.
- DB 스키마와 VM의 배포 `.env`는 바뀌지 않는다.

**Non-Goals**

- 워커 여러 개, 서버 여러 대에서 기록 나누기
- IP 기준 상한, 잠금 악용 막기, 막힘 알림(관리자에게 알리기)
- 회원 번호 로그인(`POST /auth/member-login`)의 제한

## Decisions

### D1. 실패 기록은 `app/core/login_limit.py`의 메모리 기록 하나

```python
class LoginLimiter:
    def __init__(self, *, max_failures=5, window=timedelta(minutes=15),
                 lock=timedelta(minutes=15), max_entries=10_000): ...
    def check(self, login_id: str) -> None   # 막혔으면 LimitExceededError
    def record_attempt(self, login_id: str) -> None
    def clear(self, login_id: str) -> None
    def __len__(self) -> int                 # 테스트용

STAFF_LOGIN_LIMITER = LoginLimiter()
OPERATOR_LOGIN_LIMITER = LoginLimiter()
```

- 아이디마다 `(첫 실패 시각, 실패 횟수, 막힘이 끝나는 시각)`을 `OrderedDict`에 둔다. 시각은 `clock.now()`로 읽어 테스트가 바꿔 끼울 수 있다.
- 직원과 운영자는 다른 인스턴스라 기록이 섞이지 않는다(스펙 "직원 로그인과 따로 셈").
- `core`에 두는 이유: `library`와 `operator`가 같이 쓰고, 의존 방향(`features → library → central → core`, `operator → core`)상 둘 다 부를 수 있는 곳이 `core`다. 기관 모델이나 계정 테이블을 모르는 순수 기록이라 `core`에 맞다.
- 횟수·시간·상한은 코드값이다. `Settings`에 넣지 않고 모듈 상수로 둔다(스펙상 고정 값이고 테스트는 인스턴스 인자로 작게 만든다).

**대안: DB 테이블.** 재시작에도 남고 워커가 여러 개여도 되지만, 마이그레이션, 오래된 줄 지우기 작업, 동시 요청의 행 잠금이 생긴다. 워커 1개인 지금은 이득이 없어 미룬다(탐색 결정).
**대안: 브라우저 쿠키.** 공격자가 지우거나 보내지 않으면 끝이라 막는 장치가 되지 못한다.

### D2. 시도를 먼저 세고, 성공하면 지운다

```text
login(id, pw):
    limiter.check(id)            # 막혔으면 429. DB·해시를 건드리지 않는다
    limiter.record_attempt(id)   # await 전에 센다
    user = await 계정 읽기
    if 실패:
        if limiter가 지금 막혔으면: raise LimitExceededError(LOCKED)   # 5번째부터 429
        raise AuthenticationError(INVALID_LOGIN)
    limiter.clear(id)
    ...토큰 발급
```

- 실패를 응답 뒤에 세면, 동시에 보낸 요청 수십 개가 모두 `check`를 지난 뒤에야 세어져 한 번에 5번보다 많이 넣을 수 있다. 계정 읽기의 `await` 전에 세면 asyncio 한 스레드 안에서 `check`와 `record_attempt` 사이에 다른 요청이 끼지 않아, 6번째 요청부터는 반드시 막힌다.
- 성공하면 `clear`가 그 시도까지 지우므로 결과는 "실패만 센다"와 같다.
- `record_attempt`에서 횟수가 5가 되면 그때 막힘이 끝나는 시각(지금 + 15분)을 정한다. 5번째 시도가 맞는 비밀번호면 성공하고 `clear`된다. 틀리면 막힘 문구로 429다.
- 막힌 동안의 `check`는 기록을 늘리지 않는다(막힘이 늘어나지 않는다).
- 막힘이 끝나거나 첫 시도에서 15분이 지난 기록은 `check`·`record_attempt`가 그 아이디를 볼 때 새로 시작한다.

### D3. 메모리 크기 묶기

- `record_attempt`마다 `OrderedDict` 앞쪽(오래된 것)부터 기한이 지난 칸을 지운다. 기한은 막힌 칸은 막힘이 끝나는 시각, 아닌 칸은 첫 시도 + 15분이다. 칸을 고칠 때마다 뒤로 옮겨(`move_to_end`) 앞쪽이 늘 가장 오래 손대지 않은 칸이다.
- 그래도 1만 칸을 넘으면 가장 앞 칸부터 지운다. 이때 막힌 칸이 밀려날 수 있다. 1만 개의 서로 다른 아이디를 15분 안에 넣어야 생기는 일이고, 그래도 아이디마다 5번 제한은 그대로다.
- 로그인 요청의 `login_id`를 `max_length=100`(계정 열 길이)으로 묶어 칸 하나의 크기를 묶는다. 1만 칸이 차도 몇 MB다.

### D4. 없는 아이디도 똑같이

계정을 읽기 전에 세므로 있는 아이디와 없는 아이디가 같은 길을 간다. 막힘 문구와 응답 코드, 횟수가 같아 계정이 있는지 드러나지 않는다. 막힌 동안은 해시 검증도 하지 않으므로 시간 차이도 없다.

### D5. 막힘 문구

`"로그인을 여러 번 실패해서 잠시 막았어요. 15분 뒤에 다시 해 주세요."` 하나를 `login_limit.py`에 둔다. 남은 분을 계산해 보이지 않는다(문구가 고정이라 테스트·화면이 단순하다). 화면 문구 규칙(해요체, 마침표, "주세요")을 지킨다.

### D6. 설명서 켜기는 환경 필드 `api_docs_enabled`

- `Settings.api_docs_enabled: bool = True`, `ENV_FIELDS`에 더하고 루트 `.env.example`에 `API_DOCS_ENABLED=true`로 적는다. 설치마다 다른 값이라 환경 필드 규칙에 맞다.
- `app/main.py`는 작은 함수 `api_docs_paths(settings) -> dict`로 `docs_url`, `redoc_url`, `openapi_url`을 정해 `FastAPI(**...)`에 넘긴다. 꺼지면 셋 다 `None`이라 FastAPI가 경로를 만들지 않아 404다.
- 테스트는 이 함수에 켠·끈 설정을 넣어 만든 작은 `FastAPI`(직원 인증 라우터 포함)로 세 경로와 `GET /auth/me`를 확인한다. `app.main`을 다시 import하지 않는다.
- 배포 compose의 앱 `environment:`에 `API_DOCS_ENABLED: "false"`를 리터럴로 적는다. 배포 `.env`와 `deploy/.env.example`에는 적지 않는다(`EMBEDDING_QUERY_ENABLED`와 같은 자리).

**대안: Caddy에서 세 경로를 404.** 앱 코드는 안 바뀌지만 pytest로 동작을 확인할 수 없고, 앱을 다른 앞단 뒤에 두면 다시 열린다. 앱에서 끄는 쪽을 고른다. 운영자 경로처럼 허용 IP에만 설명서를 여는 것은 필요해지면 그때 한다.

### D7. 화면

- 직원 로그인 화면 스크립트의 실패 처리: `error.kind`가 `unauthorized` 또는 `limit`이고 `detail`이 있으면 서버 문구, 아니면 `GENERIC_ERROR`. 저장은 하지 않는다(지금과 같다).
- 운영자 현황판 로그인 칸은 이미 `error.detail || GENERIC_ERROR`라 고치지 않는다. 스펙에 적은 동작을 스크립트 검사 테스트로 묶는다.

## Risks / Trade-offs

- [남이 일부러 틀려서 진짜 관리자를 15분 막을 수 있다] → 이미 받은 토큰은 그대로라 도서관 PC 키오스크(토큰 720시간)는 멈추지 않는다. 관리자는 15분 기다린다. (아이디, IP) 짝 기준은 미룰 일로 적는다.
- [IP를 바꿔 가며 여러 아이디를 넣는 공격] → 아이디마다 15분에 5번이라 계정 하나에 하루 약 480번까지다. 8자 이상 비밀번호에는 충분하다고 본다. IP 기준 상한은 미룰 일.
- [재시작하면 기록이 사라진다] → 재시작은 배포 때뿐이고 바깥에서 일으킬 수 없다.
- [워커를 늘리면 기록이 나뉜다] → `start.sh`의 워커 1개 설명 옆에 "늘리면 실패 기록을 DB로"를 적고 미룰 일로 남긴다.
- [1만 칸이 넘치면 막힌 칸이 밀려날 수 있다] → D3. 그래도 아이디당 5번 제한은 유지된다.
- [테스트 사이에 전역 기록이 남는다] → 테스트 `conftest`에 두 기록을 비우는 자동 fixture를 둔다.

## Migration Plan

- DB 마이그레이션 없음. 개발 DB에 할 일이 없다.
- 배포는 배포 버튼(GitHub Actions의 `Deploy` 워크플로, Environment `demo` 승인)으로 한다. `deploy.sh`가 DB 백업 → main 맞추기 → 다시 빌드해 띄우기 → 로그인 화면 확인을 한다.
- **이번 배포로 VM에 처음 올라가는 마이그레이션**: `add-compact-search-columns`의 생성 열 마이그레이션(`books`·`library_books` 테이블을 한 번 다시 씀). 데모 DB는 작아 금방이다. 앱 시작 때 `alembic upgrade head`가 적용하고, 실패하면 앱이 뜨지 않아 배포가 실패로 끝난다. 이때는 출력된 백업 파일로 손 복원한다(`deploy/README.md`).
- 배포 뒤 확인(사람): 바깥에서 `/docs`, `/openapi.json` 404, 로그인 화면 200, 없는 아이디로 5번 틀려 막힘 문구 보기.
- 되돌리기: 이전 커밋으로 손 배포하면 설명서가 다시 열리고 제한이 없어진다. DB는 건드리지 않는다.
