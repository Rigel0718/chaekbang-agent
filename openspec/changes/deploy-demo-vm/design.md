# Design

## Context

동기는 proposal.md의 Why에 있다. 설계에 영향을 주는 지금 상태만 적는다.

- 배포 묶음은 있다: `deploy/docker-compose.yml`(앱·DB·임베딩 서버·Caddy), `deploy/Caddyfile`(10줄, 모든 요청을 앱으로 넘김), `deploy/.env.example`(키 10개). 스펙은 `platform/deployment`, 테스트는 `tests/platform/test_deployment.py`(파일을 읽어 검사)다.
- 운영자 API는 `/operator/*`(`app/operator/api.py`), 화면은 `/ui/operator/`(정적 파일)다. 앱은 운영자 토큰이 없으면 401을 주지만, 로그인 주소 자체는 누구나 부를 수 있다.
- `scripts/create_library.py`의 인자는 `--name`, `--prefix`, `--loan-days`뿐이다. 문서의 `--loan-mode`는 실패한다.
- `import-samples/`는 git 제외다. VM에서 `git clone`해도 `demo-collection.csv`는 없다. 장서 등록은 브라우저로 올리므로 파일은 사용자의 PC에만 있으면 된다.
- 앞단 앞에 다른 프록시는 없다(DNS는 A 레코드만, Cloudflare를 쓰면 "DNS only").
- 사용자는 배포와 GCP가 처음이다.

**문서에서 찾은 낡은 곳** (묶음 1의 tasks로 옮긴다)

| 파일 | 위치 | 지금 | 고칠 내용 |
| --- | --- | --- | --- |
| `deploy/README.md` | 서비스 표 `caddy` 줄 | 운영자 경로 이야기 없음 | 운영자 경로는 허용 IP만 |
| | 4. `.env` 표 | 키 10개 | `OPERATOR_ALLOWED_IPS` 줄과 내 IP 찾는 법 |
| | 6. 기관 만들기 | `--loan-mode external`, 설명 줄 | 지운다 |
| | 7. 장서 넣기 | "외부 대출(`external`) 기관만", [책 가져오기] → [적용] | [도서 목록] → [도서 등록] → "파일" → [올리기] → [등록] |
| | 7-3 도서 분류 | "[책 가져오기] 칸 머리" | "[도서 목록] 칸 머리" |
| | 없음 | 운영자 계정 단계 없음 | 새 절: 운영자 계정 만들기, 허용 IP 바꾸기 |
| `docs/demo.md` | 기관 표, 13줄 | "장서 파일(100~200권)을 직접 마련" | `import-samples/demo-collection.csv` 110권(git 제외, 내 PC에서 올림) |
| | 준비 순서 5 | "[책 가져오기] 칸 머리" | "[도서 목록] 칸 머리" |
| | 준비 순서 | 운영자 계정 없음 | 운영자 계정 단계 |
| | 영상 순서 10 | "[AI 도우미]로 연체 안내 양식 → 승인" | 기본 양식 그대로 [오늘의 연체] (고치려면 [도서관 안내]) |
| | 영상 순서 아래 | "[책 목록]" | "[도서 목록]" |
| `check-samples/add-deploy.md` | C3 명령 셋 | `--loan-mode` | 지운다(다시 돌릴 수 있게) |
| | C5 | 클라우드 이름 없음 | GCP 순서, 도메인 사기 |
| | C7 | [책 가져오기] 기록 "적용함", `/children/refresh` 응답 | 지금 화면 문구, 운영자 계정 |
| | C9 | 내려받기 한 줄 | 90일 안에 내 PC로 받기 |
| | 없음 | C10 없음 | 새로 쓴다 |
| `check-samples/add-deploy.env` | 키 | 10개 | `OPERATOR_ALLOWED_IPS` |

## Goals / Non-Goals

**Goals:**

- 허용 안 된 IP에서는 운영자 로그인 화면과 운영자 API가 있는지도 알 수 없다(404).
- 문서의 명령을 위에서 아래로 그대로 실행하면 데모가 뜬다.
- 사용자가 각 명령이 무엇을 하는지 알고 실행한다.

**Non-Goals:**

- 직원·이용자 화면의 IP 제한
- 앱 코드에서의 IP 검사
- Swagger 끄기, 자동 백업, 자동 배포, Langfuse (proposal 참고)

## Decisions

### D1. 운영자 경로는 Caddy에서 IP로 막는다

Caddyfile에 이름 붙인 조건 하나를 두고, 맞으면 404로 답한다. 조건은 "경로가 운영자 경로 넷 중 하나이고, 보낸 쪽 IP가 `{$OPERATOR_ALLOWED_IPS}`에 없다"이다. `respond`는 `reverse_proxy`보다 먼저 적용되므로 막힌 요청은 앱에 닿지 않는다.

- 왜 Caddy인가: 앱은 Caddy 뒤에 있어 보낸 쪽 IP를 직접 보지 못한다. 앱에서 검사하려면 넘겨받은 헤더를 믿는 코드가 새로 필요하다. Caddy는 연결의 IP를 바로 안다.
- 왜 404인가: 403은 "여기에 무언가 있다"를 알려 준다. 404는 없는 주소와 같아 보인다.
- 왜 `remote_ip`인가: 앞에 다른 프록시가 없으므로 연결의 IP가 곧 사용자의 IP다. `client_ip`(넘겨받은 헤더를 읽음)는 헤더를 꾸며 넣을 수 있어 쓰지 않는다.
- 경로 넷을 모두 적는 이유: Caddy의 `/operator/*`는 `/operator`(끝 빗금 없음)에 맞지 않는다.
- 안 고른 것: SSH 터널(사용자 결정으로 뺌), Caddy 기본 인증(비밀번호가 하나 더 생긴다), GCP 방화벽(경로가 아니라 포트 단위라 못 쓴다).

### D2. 허용 IP는 `OPERATOR_ALLOWED_IPS`, 빈칸으로 나눈 목록

- `deploy/.env`에 `OPERATOR_ALLOWED_IPS=203.0.113.7 198.51.100.0/24`처럼 적는다. 주소 하나 또는 범위(CIDR)를 쓸 수 있다.
- compose의 Caddy 환경에는 `OPERATOR_ALLOWED_IPS: ${OPERATOR_ALLOWED_IPS:-}`로 넘긴다. `DOMAIN`과 달리 없어도 뜨고, 없으면 빈 값이다.
- **빈 값이면 모두 막는다**: Caddy에서 범위가 없는 `remote_ip`는 아무 IP에도 맞지 않고, `not`으로 뒤집으면 모든 요청이 막힌다. 이 동작은 묶음 1에서 실제로 띄워 확인한다(시나리오 "목록이 비면 모두 막는다"). 빈 값에서 Caddy가 뜨지 않으면, 치환의 기본값을 아무도 쓰지 않는 주소 하나로 두는 방법으로 바꾸고 스펙 delta의 "설정 파일에 실제 IP 주소 문자열이 없다"를 먼저 고친 뒤 알린다.
- 앱의 `Settings`에는 넣지 않는다(앱이 쓰지 않는 값이라 `ENV_FIELDS`가 아니다). 앱 컨테이너도 `env_file`로 이 값을 받지만 읽지 않는다.

### D3. 테스트는 파일 검사, 실제 동작은 확인 절차

`platform/deployment`의 지금 방식과 같다. pytest는 Caddyfile과 compose를 읽어 경로 넷, 404, 환경변수 치환, 실제 IP 문자열 없음, 견본 키 집합을 본다. 실제로 막히는지는 띄워야 보이므로 확인 절차로 본다.

- 묶음 1(내 PC): `chaekbang-check` compose에서 본다. 내 PC의 Docker는 Caddy에 사용자의 IP 대신 Docker 안쪽 주소를 보여 주므로, 먼저 Caddy 접속 기록에서 보이는 주소를 확인하고 그 주소를 넣었을 때 열림, 뺐을 때 404, 빈 값일 때 404를 본다.
- 묶음 2(VM, C10): 진짜 IP로 본다. 허용된 IP는 집 PC, 허용 안 된 IP는 휴대폰 데이터 통신이다.

### D4. 묶음 2는 "한 줄씩" 방식

- tasks의 한 항목은 사용자가 한 번에 실행할 일 하나다. Claude가 명령 한 줄과 "이 명령이 하는 일, 왜 하는지, 보여야 할 것"을 주고, 사용자가 실행해 결과를 붙여 넣으면 Claude가 판정하고 다음으로 간다.
- Claude는 VM에 접속하지 않는다. VM 접속은 GCP 콘솔의 브라우저 SSH를 쓴다(키 설정이 필요 없다).
- 비밀(키, 비밀번호, 도메인, 내 IP)은 채팅과 저장소에 적지 않는다. 결과를 붙여 넣을 때 가린다.
- 돌리다 문서와 실제가 다르면 그 자리에서 `deploy/README.md`·`docs/demo.md`·`check-samples/add-deploy.md`를 고친다. 동작이 스펙과 달라야 하면 delta를 먼저 고친다.

### D5. 데모 장서와 순서

- 데모 기관에는 `import-samples/demo-collection.csv` 110권을 사용자의 PC에서 브라우저로 올린다.
- 순서는 `docs/demo.md`의 준비 순서 그대로다: 기관 → 파일 등록 → 채움 → 도서 분류 → 시드 → 임베딩. 시드는 채움 뒤다(가짜 ISBN이 겹칠 때 진짜 서지가 먼저 생기게).
- 채움의 외부 호출은 ISBN 하나에 최대 3번, 110권이면 최대 330번이다. 실행 직전에 `pending` ISBN 수를 다시 세어 승인받는다. 정보나루는 IP를 등록하지 않으면 하루 500건이라 한도 안이다.

### D6. 90일 체험이 끝나기 전에 할 일

- C9의 백업 파일을 사용자의 PC로 내려받는다. 브라우저 SSH의 "파일 다운로드"를 쓴다(`scp`는 키 설정이 필요하다).
- VM을 지울 때는 고정 외부 IP도 해제한다. VM에 붙어 있지 않은 고정 IP는 요금이 나온다.
- 예산 알림을 C5에서 건다.

## Risks / Trade-offs

- [집 인터넷의 IP가 바뀌면 현황판이 404가 된다] → README에 내 IP 찾기와 바꾸기(`deploy/.env` 고친 뒤 `up -d caddy`)를 적는다. 404가 "고장"이 아니라 "IP가 바뀜"일 수 있다는 것도 적는다.
- [빈 값에서 Caddy가 뜨지 않을 수 있다] → D2대로 묶음 1에서 먼저 확인한다.
- [Docker가 Caddy에 진짜 IP를 넘기지 않으면 VM에서 허용 IP가 맞지 않는다] → C10에서 Caddy 접속 기록의 주소를 먼저 본다. Docker 안쪽 주소로 보이면 멈추고 알린다(Caddy를 호스트 네트워크로 바꾸는 것은 스펙의 포트 요구사항에 닿으므로 delta가 먼저다).
- [Swagger(`/docs`)에 운영자 API 이름이 보인다] → 부를 수는 없다(404). Swagger 끄기는 미룬다.
- [`e2-standard-2` 8GB에서 빌드와 임베딩 서버가 겹치면 메모리가 모자란다] → 스왑 2GB, 둘로 나눠 띄우기(README 5).
- [도메인의 DNS가 퍼지기 전에 띄우면 인증서 발급이 실패하고, 여러 번 실패하면 발급이 잠시 막힌다] → C5에서 `getent hosts`로 확인한 뒤에만 C6으로 간다.
- [비밀이 채팅에 붙을 수 있다] → 항목마다 가릴 값을 적는다.

## Migration Plan

1. 묶음 1을 내 PC에서 끝내고 멈춘다. 사용자가 커밋·PR·병합한다.
2. 묶음 2는 병합된 main을 VM에서 `git clone`해 시작한다.
3. 되돌리기: Caddyfile의 규칙 블록을 지우면 전과 같다. VM은 `deploy/README.md` 10번대로 한다.

## 미룰 일

- Swagger(`/docs`, `/openapi.json`) 끄기
- 자동 백업, 자동 배포(CD), Langfuse
- 바뀌는 집 IP 대신 쓸 방법(VPN, 고정 IP)
- 허용 IP를 바꿀 때 Caddy를 다시 만들지 않고 반영하기
- 운영자 로그인 시도 횟수 제한
- 파일 등록 요약의 "N권을 등록해요."와 등록 뒤의 "N권을 등록했어요."가 한 글자 차이라 헷갈린다(묶음 2에서 찾음). 문구나 단계 표시 다듬기
- 진짜 도메인 연결(tasks 6.7, 7.4): 묶음 2는 임시 이름(`sslip.io`)으로 확인했다. 도메인을 사면 `DOMAIN`만 바꾸고 Caddy를 다시 만든다
