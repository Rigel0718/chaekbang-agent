# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. 개발 DB(`chaekbang`)는 건드리지 않는다. 외부 API·LLM 호출은 실행 직전에 승인받는다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다.

# 묶음 1: 저장소 정리 (내 PC)

## 1. 테스트 먼저

- [x] 1.1 `tests/platform/test_deployment.py`에 시나리오 "운영자 경로 넷을 모두 막는다" 테스트를 쓴다(경로 넷, 404, 앱으로 넘기는 줄보다 먼저). 확인: 지금은 실패한다
- [x] 1.2 시나리오 "허용 IP는 환경 값" 테스트를 쓴다(Caddyfile의 `{$OPERATOR_ALLOWED_IPS}` 치환, compose의 Caddy 환경에 키, Caddyfile에 IP 주소 모양 문자열 없음). 확인: 지금은 실패한다
- [x] 1.3 시나리오 "견본 키 집합" 테스트의 키 집합에 `OPERATOR_ALLOWED_IPS`를 더하고 값이 비었는지 본다. 확인: 지금은 실패한다

## 2. 앞단 규칙

- [x] 2.1 `deploy/Caddyfile`에 운영자 경로 IP 제한 규칙을 더한다(design D1). 확인: 1.1 테스트 통과
- [x] 2.2 `deploy/docker-compose.yml`의 Caddy 환경에 `OPERATOR_ALLOWED_IPS`(없으면 빈 값)를 더한다. 확인: 1.2 테스트 통과
- [x] 2.3 `deploy/.env.example`과 `check-samples/add-deploy.env`에 `OPERATOR_ALLOWED_IPS`와 설명 주석을 더한다. 확인: 1.3 테스트 통과
- [x] 2.4 `uv run pytest tests/platform tests/core/test_config.py`와 `uv run ruff check . && uv run ruff format --check .`가 통과한다

## 3. 문서 고치기

- [x] 3.1 `deploy/README.md` 6번: `--loan-mode`와 그 설명 줄을 지운다. 확인: 문서의 명령이 `create_library.py --help`의 인자와 맞다
- [x] 3.2 `deploy/README.md` 7번: "외부 대출 기관만"을 지우고 [도서 목록] → [도서 등록] → "파일" → [올리기] → [등록]으로 고친다. [도서 분류]는 [도서 목록] 칸 머리로 고친다. 확인: 문구가 `app/web/public/admin/index.html`의 버튼 이름과 같다
- [x] 3.3 `deploy/README.md`: 서비스 표의 `caddy` 줄, 4번 표에 `OPERATOR_ALLOWED_IPS`(내 IP 찾는 법, 빈칸으로 여러 개, 비면 모두 404)를 더한다. 확인: 키 이름이 `deploy/.env.example`과 같다
- [x] 3.4 `deploy/README.md`에 새 절 "운영자 계정과 현황판"을 더한다(`create_operator.py` 명령, 주소 `/ui/operator/`, 허용 IP 바꾸기는 `.env` 고친 뒤 `up -d caddy`, 404면 내 IP가 바뀌었는지 먼저 보기). 절 번호가 바뀌면 문서 안과 `docs/demo.md`·`check-samples/add-deploy.md`의 "README N" 참조를 함께 고친다. 확인: `grep -n "README [0-9]"` 결과의 번호가 모두 맞다
- [x] 3.5 `deploy/README.md`에 "VM 지우기" 절을 더한다(백업을 내 PC로 받은 뒤 VM 삭제, 고정 외부 IP 해제, 체험 90일). 확인: 절이 있고 순서가 백업 → VM → IP다
- [x] 3.6 `docs/demo.md`: 데모 장서 설명(110권 파일, git 제외라 내 PC에서 올림), 준비 순서 5의 [도서 분류] 위치, 운영자 계정 단계, 영상 순서 10번(기본 양식으로 [오늘의 연체]), [책 목록] → [도서 목록]을 고친다. 확인: `grep -n "책 가져오기\|책 목록\|loan-mode" deploy/README.md docs/demo.md`가 비어 있다
- [x] 3.7 `check-samples/add-deploy.md`: C3의 `--loan-mode` 셋을 지우고, C5(GCP 순서, 도메인 사기, 예산 알림), C7(지금 화면 문구, 운영자 계정), C9(브라우저 SSH로 내려받기)를 고치고, C10(운영자 로그인, 허용 안 된 IP에서 404, 빈 목록 404, 다른 주소는 그대로)을 새로 쓴다. 확인: 스펙 delta의 "확인 절차로 본다" 시나리오 넷이 C10의 단계에 하나씩 있다

## 4. 내 PC에서 띄워 보기 (`chaekbang-check`, 임베딩 서버 뺌, 외부 호출 없음)

- [x] 4.1 80·443을 쓰는 다른 프로그램이 없는지 보고, `check-samples/add-deploy.env`를 `deploy/.env`로 복사해 `docker compose -p chaekbang-check -f deploy/docker-compose.yml up -d --build app db caddy`로 띄운다. 확인: 셋이 Up이고 `https://localhost/ui/login/`이 200
- [x] 4.2 허용 목록이 빈 값일 때: Caddy가 오류 없이 뜨고 `curl -sk`로 `/ui/operator/`, `/operator/auth/login`(POST), `/operator`가 모두 404, `/ui/login/`은 200이다. 확인: 응답 코드 넷. Caddy가 뜨지 않으면 멈추고 design D2대로 알린다
- [x] 4.3 Caddy 접속 기록에서 내 PC 요청이 어떤 주소로 보이는지 확인하고, 그 주소를 `OPERATOR_ALLOWED_IPS`에 넣어 `up -d caddy`로 다시 만든다. 확인: `/ui/operator/`가 200, 운영자 로그인 화면
- [x] 4.4 `create_operator.py`로 확인용 운영자 계정을 만들고 `POST /operator/auth/login`이 200인지 본다. 다시 다른 주소 하나만 넣어 다시 만들면 404이고 앱 로그에 그 요청이 없다. 확인: 200 → 404, `logs app`에 `/operator` 줄 없음
- [x] 4.5 고친 문서의 명령을 위 compose에서 한 번씩 돌려 본다(기관 만들기, 운영자 계정). 확인: 문서 그대로 실행되어 성공한다
- [x] 4.6 정리: `docker compose -p chaekbang-check -f deploy/docker-compose.yml down -v`, `rm deploy/.env`. 확인: 볼륨이 지워지고 `git status`에 `deploy/.env`가 없다. 개발 DB 컨테이너는 그대로다
- [x] 4.7 `check-samples/add-deploy.md`에 4.2~4.5의 실행 결과를 날짜와 함께 적는다. 확인: 결과 줄이 있다

## 5. 묶음 1 마무리

- [x] 5.1 `uv run pytest` 전체와 `uv run ruff check . && uv run ruff format --check .`가 통과한다. 확인: 통과 수와 건너뜀 수를 알린다
- [x] 5.2 **멈춘다.** 한 일을 요약하고 커밋 메시지와 PR 제목·본문을 텍스트로 준다(push·gh는 쓰지 않는다). 확인: 사용자가 main에 병합했다고 알려 준 뒤에만 6번으로 간다

# 묶음 2: VM 실행 (사용자가 한 줄씩 실행, design D4)

항목마다 Claude가 명령 한 줄, 하는 일, 이유, 보여야 할 것을 주고, 사용자가 실행한 결과를 붙여 넣으면 판정한다. 키·비밀번호·도메인·IP는 가리고 붙인다.

## 6. C5 VM·도메인·DNS

- [x] 6.1 GCP 무료 체험을 시작하고 프로젝트를 만든다. 예산 알림을 건다. 확인: 콘솔의 결제 화면에 체험 크레딧과 남은 날 수가 보이고, 그 끝 날짜를 적어 둔다
- [x] 6.2 고정 외부 IP를 서울(`asia-northeast3`)에 예약한다. 확인: IP 주소 목록에 "고정"으로 보인다
- [x] 6.3 VM을 만든다(`e2-standard-2`, 서울, Ubuntu 24.04 x86, 디스크 40GB, 6.2의 IP, HTTP·HTTPS 허용 체크). 확인: 상태가 실행 중이고 브라우저 SSH로 접속된다
- [x] 6.4 방화벽 규칙을 본다. 확인: 들어오는 규칙이 22, 80, 443뿐이다(UDP 443은 없어도 된다고 알린다)
- [x] 6.5 스왑 2GB를 만든다(README 1). 확인: `free -h`의 `Swap:`이 2.0Gi
- [x] 6.6 Docker와 Compose를 설치하고 다시 접속한다. 확인: `docker compose version`이 v2이고 `docker ps`가 `sudo` 없이 된다
- [ ] 6.7 도메인을 사고 하위 도메인의 A 레코드를 6.2의 IP로 만든다(Cloudflare면 "DNS only"). 확인: VM에서 `getent hosts <도메인>`이 그 IP를 보여 준다. 보이기 전에는 7번으로 가지 않는다

## 7. C6 띄우기

순서 바꿈(2026-12-08, 사용자 결정): 도메인(6.7)을 나중에 한다. 그동안 `DOMAIN`에 임시 이름을 넣어 띄우고(고정 IP를 그대로 넣으면 브라우저가 TLS 오류로 못 연다. Docker 안의 Caddy가 IP 접속에 맞는 인증서를 못 고른다. IP를 이름으로 바꿔 주는 공개 DNS `<IP를 -로 이은 값>.sslip.io`를 쓴다) 7.1~7.3, 7.5, 7.6과 8번을 먼저 한다. 7.4(진짜 인증서)와 9~11번은 6.7 뒤에 한다.

- [x] 7.1 저장소를 받는다(비공개면 읽기 전용 배포 키). 확인: `git log -1 --oneline`이 묶음 1이 병합된 커밋이다
- [x] 7.2 `deploy/.env`를 채운다(`DOMAIN`, DB 비밀번호, 키 넷, 시드 비밀번호 둘, `OPERATOR_ALLOWED_IPS`에 집 PC의 IP). 확인: `grep -c '=$' deploy/.env`가 0이고 권한이 600이다(값은 붙이지 않는다)
- [x] 7.3 앱·DB·Caddy를 띄운다. 확인: `ps`에서 셋이 Up, `logs app`에 `Running upgrade`와 `Uvicorn running`
- [x] 7.3a 임시 주소 확인: `DOMAIN`이 `<IP>.sslip.io` 꼴일 때 그 주소가 "직원 로그인"으로 열린다. 확인: 로그인 화면이 보이고 `logs caddy`에 `certificate obtained successfully`가 있다(실패가 반복되면 멈추고 도메인부터 산다)
- [ ] 7.4 (6.7 뒤) `DOMAIN`을 도메인으로 바꾸고 `up -d caddy`로 다시 만든 뒤 인증서를 본다. 확인: `logs caddy`에 `certificate obtained successfully`, 브라우저에서 `https://<도메인>/`이 경고 없이 "직원 로그인"으로 넘어간다
- [x] 7.5 임베딩 서버를 띄우고 기다린다. 확인: `ps embedder`가 `healthy`, `free -h`에 남은 메모리가 있다
- [x] 7.6 내 PC에서 바깥 포트를 본다. 확인: 5432, 8000, 8090이 모두 `닫힘`

## 8. C7 데모 DB 준비

- [x] 8.1 데모 기관을 만든다(`--name "데모 작은도서관" --prefix demo`). 확인: `demo-admin`, `demo-kiosk`가 출력되고 `demo-admin`으로 관리자 화면이 열린다
- [x] 8.2 내 PC의 `import-samples/demo-collection.csv`를 [도서 목록] → [도서 등록] → "파일"로 올려 등록한다. 확인: 요약이 110권이고 [도서 목록]에 110권이 보인다
- [x] 8.3 시드와 겹치는 ISBN 수를 센다(demo.md 3). 확인: 숫자 한 줄(0이 보통)을 적어 둔다
- [x] 8.4 `pending` ISBN 수 N을 세고 **호출 승인을 받는다**(최대 N × 3, 110권이면 최대 330). 확인: 사용자가 승인했다
- [x] 8.5 채움을 돌리고 상태별 수를 센다. 확인: 대부분 `enriched`, `not_found`·`mismatch`·`no_isbn` 수를 적어 둔다
- [x] 8.6 [도서 목록] 칸 머리의 [도서 분류]를 누른다. 확인: "N권의 분류가 바뀌었어요."
- [x] 8.7 시드를 돌린다. 확인: `생성 N건` 줄들, `sunny-admin`으로 로그인된다
- [x] 8.8 임베딩을 적재한다. 확인: 오류 없이 끝나고 데모 기관의 연결된 책 수와 벡터 수가 같다(다르면 그 수를 알린다)
- [x] 8.9 운영자 계정을 만든다(`create_operator.py --login-id <아이디>`). 확인: 만들었다는 출력, 비밀번호는 화면에 안 보인다

## 9. C8 데모 흐름

- [x] 9.1 **LLM 호출 승인을 받는다**(대화 약 10회, 구매 요청서 항목마다 YES24 정가 조회 1회). 확인: 사용자가 승인했다
- [x] 9.2 `docs/demo.md` 영상 순서 1~11을 차례로 돈다. 확인: 표의 "보여야 할 것"이 단계마다 맞고 대화 응답이 끊김 없이 흘러 나온다. 막힌 단계는 화면 문구와 앱 로그(개인정보 없는 부분)를 붙인다
- [x] 9.3 돌리며 찾은 문서의 틀린 곳을 고친다. 확인: 고친 줄을 알린다(없으면 없다고 적는다)

## 10. C9 백업과 복원

- [x] 10.1 백업을 받는다(README 9). 확인: `~/backups/`의 파일 크기가 0보다 크다
- [x] 10.2 확인용 DB `restore_check`에 복원한다. 확인: `복원성공`
- [x] 10.3 두 DB의 건수(기관, 공식 서지, 기관 도서, 사본, 회원, 대출)를 비교한다. 확인: 두 줄이 같다
- [x] 10.4 `restore_check`를 지운다. 확인: `psql -l`에 없다
- [x] 10.5 백업 파일을 브라우저 SSH의 파일 다운로드로 내 PC에 받는다. 확인: 내 PC의 파일 크기가 VM과 같다. 6.1의 체험 끝 날짜 전에 한 번 더 받을 날을 정해 알린다

## 11. C10 운영자 현황판과 IP 제한

- [x] 11.1 집 PC에서 `https://<도메인>/ui/operator/`를 열고 8.9의 계정으로 로그인한다. 확인: 현황판에 데모 기관과 시드 기관의 수가 보인다
- [x] 11.2 Caddy 접속 기록에서 그 요청이 집 PC의 IP로 보이는지 본다. 확인: Docker 안쪽 주소(172.…)가 아니다. 안쪽 주소면 멈추고 알린다(design 위험)
- [x] 11.3 휴대폰 데이터 통신(와이파이 끔)으로 `/ui/operator/`와 `/ui/login/`을 연다. 확인: 앞은 404, 뒤는 직원 로그인 화면
- [x] 11.4 휴대폰 통신에서 `POST /operator/auth/login`을 부른다(테더링한 PC의 `curl` 또는 휴대폰 브라우저). 확인: 404이고 `logs app`에 그 요청이 없다
- [x] 11.5 `check-samples/add-deploy.md`의 C5~C10에 실행 결과와 날짜를 적는다(도메인·IP는 적지 않는다). 확인: 단계마다 결과 줄이 있다

## 12. 묶음 2 마무리

- [x] 12.1 9.3과 11.5로 바뀐 문서가 있으면 `uv run pytest tests/platform`과 ruff가 통과한다. 확인: 통과
- [x] 12.2 **멈춘다.** 한 일, 적어 둔 수치, 미룬 일을 요약하고 커밋 메시지와 PR 텍스트를 준다. 확인: 사용자에게 알렸다

## Workflow follow-up

- 사용자가 확인한 뒤 archive한다. archive 전에 `docs/roadmap.md`(이 change의 상태, 운영자 경로 IP 제한이라는 확정된 기본값, 미룬 일)와 `CLAUDE.md` "현재 단계"를 고친다.
- GCP 체험이 끝나기 전에 최신 백업을 내 PC로 받는다(10.5에서 정한 날).
- VM을 지울 때 고정 외부 IP를 해제한다(붙어 있지 않은 고정 IP는 요금이 나온다). 도메인의 A 레코드도 지운다.
