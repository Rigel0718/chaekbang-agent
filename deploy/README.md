# 배포와 운영

클라우드 VM 한 대(메모리 약 8GB)에 docker compose로 띄운다. 서비스는 넷이다.

| 서비스 | 하는 일 | 바깥 포트 |
| --- | --- | --- |
| `caddy` | HTTPS 앞단. 도메인 인증서를 자동으로 받고 갱신한다. `/`는 로그인 화면으로 보낸다. 운영자 경로는 허용한 IP에서만 연다(12번) | 80, 443 |
| `app` | FastAPI 서버. 시작할 때 DB 마이그레이션을 적용한다 | 없음 |
| `db` | PostgreSQL 16 + pgvector | 없음 |
| `embedder` | 임베딩 서버(TEI). 처음에 모델 2.3GB를 내려받고 메모리를 약 4GB 쓴다 | 없음 |

명령은 모두 VM의 저장소 루트에서 실행한다. SSH 창을 새로 열면 홈 폴더에서 시작하므로 `cd ~/chaekbang-agent`부터 한다. 설정은 [docker-compose.yml](docker-compose.yml), 앞단은 [Caddyfile](Caddyfile)이다.

## 1. VM 준비

- Ubuntu 24.04, 메모리 8GB, 디스크 40GB 이상.
- 방화벽(클라우드 콘솔의 보안 그룹)은 들어오는 22(SSH), 80, 443(TCP·UDP)만 연다. DB(5432)·앱(8000)·임베딩(8090)은 열지 않는다. GCP는 VM을 만들 때 "HTTP 트래픽 허용"·"HTTPS 트래픽 허용"을 체크해야 80·443 규칙이 생긴다(빠뜨렸으면 VM [수정]에서 체크한다).
- 스왑 2GB를 만든다. 임베딩 서버와 이미지 빌드가 겹치면 메모리가 모자랄 수 있다.

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile && echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

- Docker와 Compose를 설치한다([공식 설치 문서](https://docs.docker.com/engine/install/ubuntu/)). 설치 뒤 `sudo usermod -aG docker "$USER"` 하고 다시 접속한다.

## 2. DNS

도메인의 A 레코드가 VM의 공인 IP를 가리키게 한다. Caddy가 인증서를 받으려면 띄우기 전에 DNS가 맞아야 한다.

```bash
getent hosts <도메인>
```

- `DOMAIN`에 IP 주소를 그대로 넣으면 브라우저가 열지 못한다(IP로 접속하면 브라우저가 이름을 보내지 않아 Caddy가 인증서를 고르지 못한다).
- 도메인을 사기 전에 잠깐 확인할 때는 IP의 점을 하이픈으로 바꾼 `<a-b-c-d>.sslip.io`를 `DOMAIN`에 쓸 수 있다. 남이 운영하는 공개 DNS라 데모 영상과 실제 운영에는 쓰지 않는다.

## 3. 저장소 받기

```bash
git clone <저장소 주소> chaekbang-agent && cd chaekbang-agent
```

비공개 저장소면 VM에 읽기 전용 배포 키를 만들어 등록한다.

## 4. `.env` 채우기

```bash
cp deploy/.env.example deploy/.env && chmod 600 deploy/.env
```

| 키 | 값 |
| --- | --- |
| `DOMAIN` | 2번의 도메인 |
| `OPERATOR_ALLOWED_IPS` | 운영자 현황판을 열 IP. 빈칸으로 나눠 여러 개를 적는다. 비워 두면 운영자 경로는 어디서 열어도 404다(12번) |
| `POSTGRES_USER`, `POSTGRES_DB` | 그대로 `chaekbang` |
| `POSTGRES_PASSWORD` | 영문·숫자만(접속 주소에 그대로 들어간다). `openssl rand -hex 24`의 결과를 쓰면 된다 |
| `LIBRARY_BIGDATA_KEY`, `KAKAO_REST_API_KEY`, `YES24_API_KEY` | 서지정보 채움용. 구매 요청서의 정가 조회는 `YES24_API_KEY`를 쓴다 |
| `OPENAI_API_KEY` | AI 사서·AI 도우미 |
| `SEED_ADMIN_PASSWORD`, `SEED_KIOSK_PASSWORD` | 데모 DB에서 시드를 돌릴 때만. 8자 이상 |

- `DATABASE_URL`과 임베딩 서버 주소는 compose가 정하므로 적지 않는다.
- `deploy/.env`는 저장소에 넣지 않고 VM 밖으로 복사하지 않는다.
- `POSTGRES_PASSWORD`는 DB가 처음 만들어질 때만 적용된다. 나중에 바꾸려면 DB 안에서 `ALTER USER`를 함께 해야 한다.
- 정보나루를 하루 1,000건 넘게 부르려면 정보나루에 VM의 IP를 등록한다.

## 5. 띄우기

임베딩 서버의 모델 내려받기가 빌드와 겹치지 않게 둘로 나눠 띄운다.

```bash
docker compose -f deploy/docker-compose.yml up -d --build app db caddy
```

```bash
docker compose -f deploy/docker-compose.yml up -d embedder
```

```bash
docker compose -f deploy/docker-compose.yml ps
```

- `embedder`가 `healthy`가 될 때까지 기다린다(처음에는 10분 넘게 걸릴 수 있다). 그 전에는 AI 사서의 주제 검색이 키워드 순위로 내려간다.
- 브라우저에서 `https://<도메인>/`을 열면 로그인 화면이 나온다.
- 값을 `.env`에서 바꿨으면 같은 `up -d` 명령으로 컨테이너를 다시 만든다.

## 6. 기관 만들기

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/create_library.py --name "<기관 이름>" --prefix <접두어>
```

- 기본 대출 기간은 14일이고 `--loan-days`로 바꾼다.
- 계정은 `<접두어>-admin`(관리자), `<접두어>-kiosk`(도서관 PC)다. 비밀번호는 계정마다 두 번 입력한다.
- 출력의 `id`를 적어 둔다(7번에서 쓴다).
- 운영 시간은 처음 값(화–토 10:00–18:00, 공휴일 휴관)이다. 고치거나 대표 연락처·이용 안내를 넣으려면 `<접두어>-admin`으로 관리자 화면에 로그인해 [도서관 안내] 탭에서 고치고 [저장]한다(양식 전체가 저장된다).
- 도서관 PC의 크롬에서는 "비밀번호 저장 제안"을 꺼 둔다.

## 7. 장서 넣기

책은 한 권씩 또는 엑셀·CSV 파일로 등록한다. 여기서는 파일로 넣는 순서를 적는다.

1. **파일 등록**: 그 기관 관리자로 로그인해 [도서 목록] → [도서 등록] → "파일"에서 엑셀·CSV를 [올리기]하고 요약을 확인한 뒤 [등록]한다. 필수 열은 등록번호, 도서명, 저자다. 파일은 브라우저를 연 PC에 있으면 된다(VM에 올리지 않는다).
2. **채움**: ISBN으로 세 출처(정보나루, 카카오, YES24)를 조회해 공식 서지를 만든다. ISBN 하나에 외부 호출이 최대 3번이다. 먼저 처리할 ISBN 수를 확인한다.

```bash
docker compose -f deploy/docker-compose.yml exec db psql -U chaekbang -d chaekbang -Atc "select count(distinct isbn) from library_books where enrichment_status = 'pending'"
```

`POSTGRES_USER`·`POSTGRES_DB`를 바꿨으면 `-U`·`-d`도 바꾼다.

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/enrich_books.py --limit 300
```

- `--limit`은 이번에 처리할 ISBN 수다(기본 100). 중간에 멈추면 다시 실행하면 이어서 한다. 못 찾은 책까지 다시 조회하려면 `--retry-failed`.

3. **도서 분류**: 그 기관 관리자로 로그인해 [도서 목록] 칸 머리의 [도서 분류]를 누른다(채운 서지로 어린이 도서 구분을 다시 맞춘다. 직접 정한 구분은 바뀌지 않는다).
4. **임베딩**: 벡터가 없는 책만 만든다. CPU에서 한 권에 약 1.5초다. 새 책을 넣거나 등록할 때마다 채움 뒤에 다시 돌린다.

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/embed_books.py --incremental
```

**실제 기관을 받는 DB에는 시드(`scripts/seed.py`)를 돌리지 않는다.** 시드는 가짜 책을 기관 공통의 공식 서지에 넣는다. 데모 DB에서만 쓴다([docs/demo.md](../docs/demo.md)).

## 8. 업데이트

항상 백업부터 한다(9번).

```bash
git pull
```

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

앱이 시작할 때 새 마이그레이션을 적용한다. 실패하면 앱이 뜨지 않으니 로그(11번)를 본다. 업데이트 전에 지금 커밋을 `git rev-parse HEAD`로 적어 둔다.

## 9. 백업

자동 백업은 없다. 업데이트 전과, 장서를 크게 바꾼 뒤에 받는다.

```bash
mkdir -p ~/backups && chmod 700 ~/backups && docker compose -f deploy/docker-compose.yml exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > ~/backups/chaekbang-$(date +%Y%m%d-%H%M).dump && ls -lh ~/backups
```

백업에는 회원 이름·전화번호가 들어 있다. 내 PC로 내려받고(VM이 없어져도 남게) 공유하지 않는다.

```bash
scp <사용자>@<VM IP>:backups/<파일 이름>.dump .
```

GCP의 브라우저 SSH를 쓰면 `scp` 대신 창 오른쪽 위의 [파일 다운로드]에 전체 경로(`/home/<사용자>/backups/<파일 이름>.dump`)를 넣는다. 받은 파일의 크기가 VM의 `ls -l ~/backups`와 같은지 본다.

## 10. 되돌리기

업데이트 전 커밋과 업데이트 전 백업으로 함께 돌아간다. DB만 낮추는 downgrade에는 기대지 않는다. **복원하면 그 백업 뒤의 대출·신청·승인은 사라진다.**

```bash
docker compose -f deploy/docker-compose.yml stop app
```

```bash
docker compose -f deploy/docker-compose.yml exec -T db sh -c 'dropdb --force -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
```

```bash
docker compose -f deploy/docker-compose.yml exec -T db sh -c 'pg_restore --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < ~/backups/<파일 이름>.dump
```

```bash
git checkout <이전 커밋>
```

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

## 11. 로그와 상태

```bash
docker compose -f deploy/docker-compose.yml ps
```

```bash
docker compose -f deploy/docker-compose.yml logs --tail 100 app
```

- `app` 대신 `caddy`(인증서), `db`, `embedder`를 볼 수 있다. 앱의 접속 기록에는 주소의 경로만 남는다.
- 인증서가 안 나오면 DNS와 80·443 방화벽을 먼저 본다.
- 멈추기는 `docker compose -f deploy/docker-compose.yml down`이다. **`down -v`는 DB를 지우므로 쓰지 않는다.**

## 12. 운영자 계정과 현황판

운영자 현황판(`https://<도메인>/ui/operator/`)은 여러 기관의 수와 시각만 보여 주는 읽기 전용 화면이다. 운영자 계정은 기관에 속하지 않고 스크립트로만 만든다.

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/create_operator.py --login-id <아이디>
```

- 비밀번호(8자 이상)는 두 번 입력한다. 화면에 보이지 않는다.

운영자 경로(`/operator/*`, `/ui/operator/*`)는 `deploy/.env`의 `OPERATOR_ALLOWED_IPS`에 적은 IP에서 온 요청만 받는다. 다른 IP에서는 없는 주소처럼 404다.

- 내 IP는 현황판을 열 PC에서 본다.

```bash
curl -4 ifconfig.me
```

- `deploy/.env`의 `OPERATOR_ALLOWED_IPS=`에 그 값을 적는다. 여러 개는 빈칸으로 나누고 범위(`주소/24`)도 된다. 고친 뒤 앞단을 다시 만든다.

```bash
docker compose -f deploy/docker-compose.yml up -d caddy
```

  `.env`가 바뀌었으므로 앱도 함께 다시 만들어져 몇 초 동안 화면이 열리지 않는다. 이용자가 없을 때 한다.

- **현황판이 갑자기 404면** 고장이 아니라 내 IP가 바뀐 것일 수 있다(집 인터넷의 IP는 가끔 바뀐다). 내 IP를 다시 보고 위 순서대로 고친다.
- 비워 두면 모두 막힌다. 현황판을 쓰지 않을 때는 비워 둔다.

## 13. VM 지우기

클라우드 무료 체험(GCP는 90일)이 끝나면 VM이 멈춘다. 끝나기 전에 아래 순서로 한다.

1. 백업을 받고 내 PC로 내려받는다(9번). 내 PC의 파일 크기가 VM과 같은지 본다.
2. 클라우드 콘솔에서 VM을 지운다.
3. **고정 외부 IP를 해제한다.** VM에 붙어 있지 않은 고정 IP는 요금이 나온다.
4. 도메인의 A 레코드를 지운다.
