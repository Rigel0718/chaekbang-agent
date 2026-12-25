# 배포와 운영

클라우드 VM 한 대(메모리 약 8GB)에 docker compose로 띄운다. 서비스는 넷이다.

| 서비스 | 하는 일 | 바깥 포트 |
| --- | --- | --- |
| `caddy` | HTTPS 앞단. 도메인 인증서를 자동으로 받고 갱신한다. `/`는 로그인 화면으로 보낸다. 운영자 경로는 허용한 IP에서만 연다(12번) | 80, 443 |
| `app` | FastAPI 서버. 시작할 때 DB 마이그레이션을 적용한다. API 설명서(`/docs`, `/redoc`, `/openapi.json`)는 닫혀 있다(404, compose의 `API_DOCS_ENABLED: "false"`) | 없음 |
| `db` | PostgreSQL 16 + pgvector | 없음 |
| `embedder` | 임베딩 서버(TEI). 처음에 모델 2.3GB를 내려받고 메모리를 약 4GB 쓴다 | 없음 |

명령은 모두 VM의 저장소 루트에서 실행한다. SSH 창을 새로 열면 홈 폴더에서 시작하므로 `cd ~/chaekbang-agent`부터 한다. 설정은 [docker-compose.yml](docker-compose.yml), 앞단은 [Caddyfile](Caddyfile)이다.

## 1. VM 준비

- Ubuntu 24.04, 메모리 8GB, 디스크 40GB 이상.
- 방화벽(클라우드 콘솔의 보안 그룹)은 들어오는 22(SSH), 80, 443(TCP·UDP)만 연다. 22는 인터넷 전체가 아니라 IAP 범위(`35.235.240.0/20`)에서만 연다(14번). DB(5432)·앱(8000)·임베딩(8090)은 열지 않는다. GCP는 VM을 만들 때 "HTTP 트래픽 허용"·"HTTPS 트래픽 허용"을 체크해야 80·443 규칙이 생긴다(빠뜨렸으면 VM [수정]에서 체크한다).
- VM의 서비스 계정은 백업 버킷에 파일을 만들 수만 있는 전용 계정(`chaekbang-vm`)으로 쓴다(9번).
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
| `LIBRARY_BIGDATA_KEY`, `KAKAO_REST_API_KEY`, `YES24_API_KEY` | 서지정보 채움과 [도서 등록] 탭의 [도서 정보 확인]용(세 키가 모두 있어야 한다). 구매 요청서의 정가 조회는 `YES24_API_KEY`를 쓴다 |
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
- 직원·운영자 로그인은 같은 아이디로 15분 안에 5번 틀리면 15분 동안 막힌다(맞는 비밀번호도 거절, 이미 로그인한 화면은 그대로). 막히면 15분 기다린다. 기록은 앱 메모리에만 있어 앱 컨테이너를 다시 띄우면 풀린다.

## 6. 기관 만들기

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/create_library.py --name "<기관 이름>" --prefix <접두어>
```

- 기본 대출 기간은 14일이고 `--loan-days`로 바꾼다.
- 계정은 `<접두어>-admin`(관리자), `<접두어>-kiosk`(도서관 PC)다. 비밀번호는 계정마다 두 번 입력한다.
- 출력의 `id`를 적어 둔다(7번에서 쓴다).
- 운영 시간은 처음 값(화–토 10:00–18:00, 공휴일 휴관)이다. 고치거나 대표 연락처·이용 안내를 넣으려면 `<접두어>-admin`으로 관리자 화면에 로그인해 [도서관 안내] 탭에서 고치고 [저장]한다(양식 전체가 저장된다).
- 도서관 PC의 크롬에서는 "비밀번호 저장 제안"을 꺼 둔다.

## 7. 도서 넣기

책은 한 권씩 또는 엑셀·CSV 파일로 등록한다. 여기서는 파일로 넣는 순서를 적는다.

1. **파일 올리기**: 그 기관 관리자로 로그인해 [도서 등록] 탭에서 엑셀·CSV를 [올리기]한다. 도서명 열이나 ISBN 열 중 하나는 있어야 하고 등록번호가 비면 등록할 때 매긴다. 파일은 브라우저를 연 PC에 있으면 된다(VM에 올리지 않는다). [도서 정보 확인]으로 책 정보를 찾고(책마다 외부 호출 1~3번) 확인이 필요한 책을 정리한 뒤 [등록]한다.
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
4. **임베딩**: 새로 등록한 책의 벡터는 [도서 등록] 탭이 등록 뒤에 만든다(추천 준비, 한 권에 약 1.5초). 아래 명령은 처음에 책을 많이 넣었을 때, 채움으로 정보가 바뀐 책이 있을 때, 임베딩 모델을 바꿨을 때(`--full`) 쓴다. 벡터가 없거나 정보가 바뀐 책만 만든다.

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/embed_books.py --incremental
```

5. **전국 인기 순위**: 대출 기록이 없는 도서관의 "아무거나 추천해 줘"에 쓴다. 기관마다가 아니라 서버에 한 번이다. **운영자 현황판(12절)의 [서지] 칸에서 [최신 인기 도서로 갱신]을 누른다.** 배포 뒤 처음 한 번, 그다음은 현황판이 갱신할 때라고 알리면(받은 지 30일 넘음) 누른다. 어린이 책이 섞이지 않게 위의 채움과 [도서 분류]를 먼저 끝낸다.

- 정보나루를 두 번 부르고 보통 20초, 길면 2분 걸린다. 하루에 한 번만 받는다. 실패하면 이유가 보이고 이전 순위가 그대로 남으니 나중에 다시 누른다.
- 현황판을 쓸 수 없으면 같은 일을 명령으로 한다.

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/refresh_popular_books.py
```

- 언제 받은 순위인지는 현황판이나 `--status`로 본다(정보나루를 부르지 않는다).

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/refresh_popular_books.py --status
```

**실제 기관을 받는 DB에는 시드(`scripts/seed.py`)를 돌리지 않는다.** 시드는 가짜 책을 기관 공통의 공식 서지에 넣는다. 데모 DB에서만 쓴다([docs/demo.md](../docs/demo.md)).

## 8. 업데이트

보통은 버튼으로 배포한다(14번). 버튼 배포가 아래 순서(백업 → 받기 → 띄우기 → 확인)를 그대로 한다. 여기는 손으로 할 때의 순서다.

항상 백업부터 한다(9번).

**`finish-registration-review`가 든 버전으로 올릴 때 한 번만**: 마이그레이션이 예전 파일 등록 기록을 지운다. 등록한 책은 그대로다.

1. 예전 [도서 등록] 창의 "파일"에 등록하지 않은 미리 보기가 있으면 먼저 [등록]하거나, 올린 뒤 [도서 등록] 탭에 파일을 다시 올린다.
2. 공식 서지에 연결됐고 기관 소개가 있는 책을 센다. 이 책들은 이제 기관 소개가 보이고 새 벡터가 필요하다.

```bash
docker compose -f deploy/docker-compose.yml exec db psql -U chaekbang -d chaekbang -Atc "select count(*) from library_books where book_id is not null and description is not null"
```

3. 올린 뒤 [도서 등록] 탭에 추천 준비가 필요한 책이 보이면 [이어서 준비]를 누르거나, 많으면 7번의 임베딩 명령을 돌린다.

받아서 띄운다.

```bash
git pull
```

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

앱이 시작할 때 새 마이그레이션을 적용한다. 실패하면 앱이 뜨지 않으니 로그(11번)를 본다. 업데이트 전에 지금 커밋을 `git rev-parse HEAD`로 적어 둔다.

## 9. 백업

매일 03:00(서울 시간)에 VM이 [backup.sh](backup.sh)로 DB를 백업한다(아래 "한 번 할 설정"을 마친 뒤). VM이 꺼져 있어 놓치면 켜진 뒤 한 번 한다. 순서는 백업 → GCS 버킷에 업로드 → VM의 오래된 백업 정리다.

| 종류 | 파일 이름 | 남기는 곳 |
| --- | --- | --- |
| 매일 백업 | `chaekbang-daily-날짜-시분초.dump` | VM `~/backups`에 최근 3개, 버킷 `daily/`에 30일 |
| 배포 백업(14번) | `chaekbang-날짜-시분초.dump` | VM `~/backups`에 최근 5개 |
| 손 백업 | `chaekbang-날짜-시분.dump` | VM `~/backups`. 스스로 지워지지 않는다 |

- 업로드가 실패하면 VM의 백업을 하나도 지우지 않는다.
- **실패해도 알림이 없다.** 일주일에 한 번 아래 "확인"을 한다.
- 매일 한 번이므로 최악의 경우 하루치 대출·신청이 사라질 수 있다.
- 백업에는 회원 이름·전화번호가 들어 있다. 공유하지 않는다. 회원을 지워도 백업에는 30일(버킷의 소프트 삭제 7일을 더하면 최대 약 37일) 남는다.
- **`deploy/.env`는 백업에 없다.** API 키와 비밀번호를 비밀번호 관리자에 따로 보관한다. 없으면 새 VM에서 다시 띄울 수 없다.

### 확인

VM의 브라우저 SSH에서 한다. `<사용자>`는 VM에서 `whoami`로 본 이름이다.

마지막 실행이 성공했는지(`status=0/SUCCESS`) 본다.

```bash
systemctl status chaekbang-backup@<사용자>.service --no-pager
```

다음 실행 시각을 본다.

```bash
systemctl list-timers 'chaekbang-backup@*' --no-pager
```

실패했으면 까닭을 본다.

```bash
sudo journalctl -u chaekbang-backup@<사용자>.service -n 30 --no-pager
```

디스크가 모자라지 않은지 본다.

```bash
du -sh ~/backups && df -h /
```

버킷에 올라간 파일과 날짜는 GCP 콘솔의 [Cloud Storage] → 버킷 → `daily/`에서 본다. VM에서는 버킷을 볼 수 없다(만들기 권한만 준다).

### 손 백업

소장 도서를 크게 바꾸기 전처럼 바로 하나가 필요할 때 VM의 저장소 폴더에서 받는다.

```bash
mkdir -p ~/backups && chmod 700 ~/backups && (umask 077 && docker compose -f deploy/docker-compose.yml exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > ~/backups/chaekbang-$(date +%Y%m%d-%H%M).dump) && ls -lh ~/backups
```

내 PC로 내려받으려면 브라우저 SSH 창 오른쪽 위의 [파일 다운로드]에 전체 경로(`/home/<사용자>/backups/<파일 이름>.dump`)를 넣는다. 받은 파일의 크기가 VM의 `ls -l ~/backups`와 같은지 본다.

### 한 번 할 설정: 버킷과 VM의 서비스 계정

**Cloud Shell**에서 한다(창 구분과 `<...>` 자리의 값은 14번의 "한 번 할 설정: GCP"와 같다). 새로 나오는 값은 `<버킷>` 하나다. 전 세계에서 하나뿐이어야 하니 뒤에 임의의 글자를 붙인다(예: `chaekbang-backup-` 뒤에 영문 소문자·숫자 8자).

지금 VM의 서비스 계정, 접근 범위, 외부 IP를 본다. 계정 이메일을 적어 둔다(되돌릴 때 쓴다).

```bash
gcloud compute instances describe <VM 이름> --zone <영역> --format="yaml(serviceAccounts,networkInterfaces[].accessConfigs[].natIP)"
```

그 외부 IP가 고정인지 본다. 목록에 같은 주소가 있고 `IN_USE`여야 한다. 없으면 VM을 멈출 때 주소가 바뀌니 콘솔의 [VPC 네트워크] → [IP 주소]에서 먼저 고정한다.

```bash
gcloud compute addresses list
```

버킷을 서울에 만든다. 인터넷 공개는 막는다.

```bash
gcloud storage buckets create gs://<버킷> --project <프로젝트 ID> --location asia-northeast3 --default-storage-class STANDARD --uniform-bucket-level-access --public-access-prevention
```

30일 지난 매일 백업을 지우는 규칙([backup-lifecycle.json](backup-lifecycle.json))을 받아 적용한다.

```bash
curl -fsSL https://raw.githubusercontent.com/<소유자>/<저장소>/main/deploy/backup-lifecycle.json -o backup-lifecycle.json
```

```bash
gcloud storage buckets update gs://<버킷> --lifecycle-file backup-lifecycle.json
```

VM 전용 서비스 계정을 만든다. 키는 만들지 않는다.

```bash
gcloud iam service-accounts create chaekbang-vm --project <프로젝트 ID> --display-name "chaekbang VM"
```

이 계정에는 버킷에 새 파일을 만드는 권한만 준다. 읽기, 덮어쓰기, 지우기는 할 수 없다.

```bash
gcloud storage buckets add-iam-policy-binding gs://<버킷> --member "serviceAccount:chaekbang-vm@<프로젝트 ID>.iam.gserviceaccount.com" --role roles/storage.objectCreator
```

버튼 배포(14번)가 계속 되도록 배포용 서비스 계정이 새 계정을 쓸 수 있게 한다. **VM을 바꾸기 전에 한다.**

```bash
gcloud iam service-accounts add-iam-policy-binding chaekbang-vm@<프로젝트 ID>.iam.gserviceaccount.com --project <프로젝트 ID> --member "serviceAccount:deploy-demo@<프로젝트 ID>.iam.gserviceaccount.com" --role roles/iam.serviceAccountUser
```

손 백업을 하나 받아 내 PC로 내려받은 뒤, 이용자가 없을 때 VM을 멈추고 계정을 바꾼다. 다시 켤 때까지 몇 분 동안 화면이 열리지 않는다.

```bash
gcloud compute instances stop <VM 이름> --zone <영역>
```

```bash
gcloud compute instances set-service-account <VM 이름> --zone <영역> --service-account chaekbang-vm@<프로젝트 ID>.iam.gserviceaccount.com --scopes cloud-platform
```

```bash
gcloud compute instances start <VM 이름> --zone <영역>
```

로그인 화면이 열리는지 보고, 버튼 배포를 한 번 해 본다. 문제가 있으면 다시 멈추고 `--service-account`에 적어 둔 예전 계정을 넣어 되돌린다.

### 한 번 할 설정: 타이머

**VM의 브라우저 SSH**에서, `backup.sh`가 든 버전을 배포한 뒤에 한다.

```bash
cd ~/chaekbang-agent && nano deploy/.env
```

`BACKUP_BUCKET=<버킷>` 한 줄을 더하고 저장한다(`gs://`는 붙이지 않는다). 손으로 한 번 돌려 본다. "백업 끝"이 나와야 한다.

```bash
bash ~/chaekbang-agent/deploy/backup.sh
```

타이머를 설치하고 켠다.

```bash
sudo cp ~/chaekbang-agent/deploy/systemd/chaekbang-backup@.service ~/chaekbang-agent/deploy/systemd/chaekbang-backup@.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now "chaekbang-backup@$(whoami).timer"
```

- `deploy/systemd/`의 파일이 바뀐 버전을 배포하면 이 명령을 다시 한다. `backup.sh`만 바뀌면 하지 않아도 된다.
- 끄기: `sudo systemctl disable --now "chaekbang-backup@$(whoami).timer"`

## 10. 되돌리기

지금 VM의 DB 서버가 살아 있을 때의 절차다. VM을 잃어 새로 시작할 때는 15번을 본다.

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

되돌린 뒤에는 저장소가 main 브랜치가 아니다. 이 상태에서는 버튼 배포(14번)가 백업 전에 멈춘다. 문제를 고친 커밋이 main에 들어가면 `git switch main` 뒤에 다시 배포한다.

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

운영자 현황판(`https://<도메인>/ui/operator/`)은 여러 기관의 수와 시각만 보여 주는 화면이다. 여기서 바꿀 수 있는 것은 전국 인기 순위 갱신 하나다. 운영자 계정은 기관에 속하지 않고 스크립트로만 만든다.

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
5. 버튼 배포를 위해 만든 것을 지운다(14번): 배포용 서비스 계정, Workload Identity 풀, 방화벽 규칙. GitHub의 Environment `demo`도 지운다.
6. 매일 백업을 위해 만든 것을 지운다(9번): 버킷, 서비스 계정 `chaekbang-vm`. **버킷을 지우면 안의 백업도 사라진다.** 무료 체험이나 결제가 끝나도 버킷을 쓸 수 없게 되니 1번의 내려받기를 먼저 한다.

## 14. 버튼으로 배포

GitHub의 [Actions] → [Deploy] → [Run workflow]로 배포한다([워크플로](../.github/workflows/deploy.yml)). 승인한 뒤에 돌고, VM에서 [deploy.sh](deploy.sh)가 아래 순서를 한다.

1. VM의 저장소가 main이고 고친 파일이 없는지 본다. 아니면 멈춘다.
2. DB를 `~/backups`에 백업한다(9번과 같은 `pg_dump -Fc`). 실패하거나 비어 있으면 멈춘다.
3. main의 최신 커밋으로 맞춘다(빨리 감기만).
4. 다시 빌드해 띄운다(8번과 같은 명령). 앱이 시작하면서 마이그레이션을 적용한다.
5. 로그인 화면(`/ui/login/`)이 200으로 답하는지 5초마다, 5분까지 본다.

- main에서만, 한 번에 하나만 돈다. 입력 칸은 없고 늘 main의 최신을 배포한다.
- 배포하는 동안 몇 초에서 몇 분 화면이 열리지 않는다. 이용자가 없을 때 누른다.
- 배포할 때마다 백업 파일이 하나 생긴다(소유자만 읽는 권한). 매일 백업이 성공할 때 최근 5개만 남긴다. 내 PC로 내려받기는 9번을 따른다.
- 실행 기록은 누구나 볼 수 있다(공개 저장소). 그래서 앱 로그와 `.env` 값은 실행 기록에 나오지 않는다.

### 누르기 전: develop을 main에 합치기

1. `develop` → `main` pull request를 **새로** 만든다. 다른 브랜치로 만든 PR의 대상을 `main`으로 바꾸지 않는다(건너뛴 `release`가 통과로 보인다).
2. CI의 `test`와 `release`가 통과하는지 본다. `release`는 [check_release.sh](check_release.sh)가 지금 main의 시드 데이터가 든 DB에 새 앱 이미지를 띄워, 마이그레이션이 되고 로그인 화면이 열리고 행 수가 그대로인지 보는 것이다. VM의 실제 데이터는 보지 않으므로 배포의 백업은 그대로 필요하다.
3. [Create a merge commit]으로 합친다. Squash로 합치면 두 브랜치의 기록이 갈라져 다음 PR에서 충돌한다.

급한 수정은 `main`에서 브랜치를 만들어 `main`으로 PR을 보낸다. 합친 뒤 `develop`도 맞춘다: `develop`에서 브랜치를 만들어 거기에 `main`을 합치고(`git merge origin/main`) `develop`으로 PR을 보낸다. `main`을 바로 `develop`으로 보내는 PR은 "최신 상태에서만 합치기" 규칙에 막힌다.

### 누르는 방법

1. 저장소의 [Actions] 탭 → 왼쪽의 [Deploy] → [Run workflow] → 브랜치를 `main`으로 바꾼다(기본 브랜치인 `develop`이 먼저 나온다) → [Run workflow].
2. 실행이 "Waiting"으로 멈춘다. 실행을 열어 [Review deployments] → `demo` 체크 → [Approve and deploy].
3. 끝나면 실행 기록 끝에 이전 커밋, 새 커밋, 백업 파일 이름이 나온다. 브라우저에서 로그인 화면을 한 번 열어 본다.

실행 기록을 읽을 때 알아 둘 것:

- 색: 노란색은 승인 대기나 진행 중, 초록색은 성공, 빨간색은 실패, 회색은 건너뜀이다. main이 아닌 브랜치를 골라 누르면 승인 요청 없이 회색으로 끝난다. 승인 대기에서 [Reject]를 누르면 배포하지 않고 끝난다.
- "Updating project ssh metadata... failed." 뒤에 "Updating instance ssh metadata... done."이 나오는 것은 정상이다. 배포용 계정이 프로젝트 전체가 아니라 그 VM에만 키를 넣을 수 있어서다.
- 프로젝트 ID와 영역은 `***`로 가려진다. VM 이름과 인스턴스 숫자 ID는 `gcloud`가 찍는 줄에 보인다(비밀이 아니다).
- 새 커밋이 적으면 1~2분쯤 걸린다(의존성이 바뀌면 더 걸린다).

### 실패했을 때

실행이 빨간색으로 끝난다. 자동으로 되돌리지 않는다.

1. 실행 기록 끝의 "실패:" 줄, 이전 커밋, 백업 파일 이름, 서비스 상태를 본다.
2. "멈춤:"으로 끝났으면 코드가 바뀌기 전이다(백업 실패, main이 아님, 고친 파일). 문구대로 고치고 다시 누른다.
3. "실패:"로 끝났으면 브라우저 SSH로 들어가 로그를 본다(11번). 마이그레이션이 실패하면 앱이 뜨지 않는다.
4. 고칠 수 있으면 고친 커밋을 main에 넣고(위의 급한 수정) 다시 누른다. 급하면 이전 커밋과 그 백업으로 되돌린다(10번). **복원하면 그 백업 뒤의 대출·신청·승인은 사라진다.**

### 한 번 할 설정: GCP

러너는 GitHub가 실행마다 주는 짧은 토큰으로 GCP에 로그인하고(Workload Identity), IAP 터널로 VM에 들어간다. SSH 키는 실행마다 새로 만들어 15분만 쓴다. GitHub에 키를 두지 않는다.

아래 명령은 GCP 콘솔 오른쪽 위의 Cloud Shell(`>_` 아이콘)에서 한 줄씩 실행한다. `<...>`는 꺾쇠까지 내 값으로 바꾼다. 콘솔 화면에서 같은 일을 해도 된다.

창이 둘이니 헷갈리지 않게 프롬프트를 본다. 이 절의 `gcloud` 명령은 모두 Cloud Shell에서 한다.

| 창 | 프롬프트 | 쓰는 일 |
| --- | --- | --- |
| Cloud Shell | `…@cloudshell` | 프로젝트 설정(계정, 역할, 방화벽). 콘솔에 로그인한 내 권한으로 돈다 |
| VM의 브라우저 SSH | `…@<VM 이름>` | VM 안의 저장소와 앱 보기. VM의 서비스 계정 권한이라 설정 명령은 실패한다 |

명령을 복사할 때 프롬프트(`…$`)까지 붙이지 않는다.

- `<프로젝트 ID>`, `<프로젝트 번호>`: 콘솔 첫 화면의 프로젝트 정보.
- `<소유자>/<저장소>`: GitHub 저장소 주소의 두 부분.
- `<VM 이름>`, `<영역>`: `gcloud compute instances list`의 `NAME`과 `ZONE`.

먼저 VM의 OS Login이 꺼져 있는지 본다. 아무것도 나오지 않거나 `FALSE`여야 한다. `TRUE`면 여기서 멈춘다(브라우저 SSH의 사용자 이름이 달라져 이 방법이 맞지 않는다).

```bash
gcloud compute instances describe <VM 이름> --zone <영역> --format="value(metadata.items.enable-oslogin)"
```

프로젝트 단위로 켜져 있을 수도 있으니 이것도 본다. 기준은 같다.

```bash
gcloud compute project-info describe --format="value(commonInstanceMetadata.items.enable-oslogin)"
```

API 셋을 켠다.

```bash
gcloud services enable iamcredentials.googleapis.com sts.googleapis.com iap.googleapis.com
```

배포용 서비스 계정을 만든다. 이메일은 `deploy-demo@<프로젝트 ID>.iam.gserviceaccount.com`이 된다.

```bash
gcloud iam service-accounts create deploy-demo --display-name "demo deploy"
```

Workload Identity 풀과 공급자를 만든다. 조건은 "이 저장소의 `demo` 환경에서 온 토큰만"이다. 승인 없이는 `demo` 환경의 작업이 돌지 않으므로 승인이 곧 접속의 문이다. `<소유자>/<저장소>`는 대소문자까지 GitHub 주소와 같게 적는다.

조건은 토큰의 `sub` 한 줄이 아니라 `repository`와 `environment` 두 값으로 건다. GitHub가 `sub`의 모양을 바꿔서(새 저장소는 이름 뒤에 ID가 붙는다) `sub == 'repo:<소유자>/<저장소>:environment:demo'`로 걸면 "rejected by the attribute condition"으로 로그인이 막힌다.

```bash
gcloud iam workload-identity-pools create github --location global
```

```bash
gcloud iam workload-identity-pools providers create-oidc github-actions --location global --workload-identity-pool github --issuer-uri "https://token.actions.githubusercontent.com" --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository" --attribute-condition "assertion.repository == '<소유자>/<저장소>' && assertion.environment == 'demo'"
```

그 토큰이 서비스 계정을 쓸 수 있게 한다. 대상은 "이 저장소에서 온 토큰"이고, `demo` 환경이 아닌 토큰은 앞의 조건에서 이미 걸러진다. `projects/` 뒤는 프로젝트 ID가 아니라 번호(숫자)다.

```bash
gcloud iam service-accounts add-iam-policy-binding deploy-demo@<프로젝트 ID>.iam.gserviceaccount.com --role roles/iam.workloadIdentityUser --member "principalSet://iam.googleapis.com/projects/<프로젝트 번호>/locations/global/workloadIdentityPools/github/attribute.repository/<소유자>/<저장소>"
```

서비스 계정에 역할 넷을 준다: IAP 터널 쓰기, 프로젝트의 Compute 정보 읽기, 그 VM에 SSH 키 넣기, VM에 붙은 서비스 계정 쓰기. `<VM의 서비스 계정>`은 VM 세부 정보의 "서비스 계정" 칸에 있는 이메일이다(9번의 설정을 했으면 `chaekbang-vm@…`).

```bash
gcloud projects add-iam-policy-binding <프로젝트 ID> --member "serviceAccount:deploy-demo@<프로젝트 ID>.iam.gserviceaccount.com" --role roles/iap.tunnelResourceAccessor --condition=None
```

읽기 역할이 없으면 `gcloud compute ssh`가 "Required 'compute.projects.get' permission"으로 멈춘다. 볼 수만 있고 바꾸지는 못하는 역할이다.

```bash
gcloud projects add-iam-policy-binding <프로젝트 ID> --member "serviceAccount:deploy-demo@<프로젝트 ID>.iam.gserviceaccount.com" --role roles/compute.viewer --condition=None
```

```bash
gcloud compute instances add-iam-policy-binding <VM 이름> --zone <영역> --member "serviceAccount:deploy-demo@<프로젝트 ID>.iam.gserviceaccount.com" --role roles/compute.instanceAdmin.v1
```

```bash
gcloud iam service-accounts add-iam-policy-binding <VM의 서비스 계정> --member "serviceAccount:deploy-demo@<프로젝트 ID>.iam.gserviceaccount.com" --role roles/iam.serviceAccountUser
```

방화벽에 IAP 범위에서 22번을 여는 규칙을 더한다. 전체에 열린 기본 규칙(`default-allow-ssh`)은 버튼 배포가 되는 것을 본 뒤에 끈다(아래 "22번 좁히기").

```bash
gcloud compute firewall-rules create allow-ssh-iap --network default --allow tcp:22 --source-ranges 35.235.240.0/20
```

22번을 여는 규칙이 둘인지 본다(`default-allow-ssh`와 `allow-ssh-iap`).

```bash
gcloud compute firewall-rules list --format="table(name,sourceRanges.list(),allowed[].map().firewall_rule().list(),disabled)"
```

GitHub에 넣을 공급자의 전체 이름은 이 명령으로 본다.

```bash
gcloud iam workload-identity-pools providers describe github-actions --location global --workload-identity-pool github --format="value(name)"
```

### 한 번 할 설정: GitHub

저장소의 [Settings] → [Environments] → [New environment] → 이름 `demo` → [Configure environment]. 아래 셋은 모두 그 화면에서 한다.

- **Required reviewers**: 체크하고, 검색 칸에 내 아이디를 적은 뒤 **목록에서 골라** 넣는다(적기만 하면 들어가지 않고 [Save protection rules]가 눌리지 않는다). "Prevent self-review"는 체크하지 않는다(혼자 쓰는 저장소에서는 아무도 승인하지 못하게 된다). [Save protection rules]를 누른다. 이것이 승인 단계다.
- **Deployment branches and tags**: "Selected branches and tags"를 골라 [Add deployment branch or tag rule]로 `main`만 넣는다.
- **Environment secrets**에 [Add environment secret]으로 아래 다섯 개를 넣는다. 왼쪽 메뉴 [Secrets and variables]의 저장소 secret(Repository secrets)이 아니라 이 환경의 secret이어야 한다. 비밀번호 같은 값은 아니지만, 공개 실행 기록에서 가려지게 secret으로 둔다. Name 칸에는 표의 이름을(영문·숫자·밑줄만), Value 칸에는 값을 넣는다.

| 이름(Name) | 값(Value) |
| --- | --- |
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | 공급자의 전체 이름(`projects/<프로젝트 번호>/locations/global/workloadIdentityPools/github/providers/github-actions`) |
| `GCP_SERVICE_ACCOUNT` | `deploy-demo@<프로젝트 ID>.iam.gserviceaccount.com` |
| `GCP_PROJECT_ID` | 프로젝트 ID |
| `GCP_ZONE` | VM의 영역 |
| `DEPLOY_SSH_TARGET` | `<리눅스 사용자>@<VM 이름>`. 리눅스 사용자는 브라우저 SSH 창의 프롬프트(`사용자@VM`)에 보이는 이름이다. 저장소가 그 사용자의 홈에 있어야 한다 |

### 22번 좁히기

버튼 배포가 한 번 성공한 뒤에 한다. 방화벽은 SSH 없이 콘솔에서 고칠 수 있으므로, 잘못돼도 규칙을 다시 켜면 된다.

1. `default-allow-ssh`(소스 `0.0.0.0/0`, tcp:22)를 **끈다**(지우지 않는다). Cloud Shell에서 한다.

```bash
gcloud compute firewall-rules update default-allow-ssh --disabled
```

2. 브라우저 SSH가 되는지 본다. 열려 있는 창은 두고 새 창으로 연다. 안 되면 규칙을 다시 켠다(Cloud Shell은 22번과 상관없이 된다).

```bash
gcloud compute firewall-rules update default-allow-ssh --no-disabled
```

3. 내 PC에서 22번이 닫혔는지 본다. 접속되지 않아야 한다.

```bash
nc -vz -w 5 <VM IP> 22
```

4. 버튼으로 한 번 더 배포해 본다. 되면 꺼 둔 규칙을 지운다.

```bash
gcloud compute firewall-rules delete default-allow-ssh
```

그 뒤로 이 프로젝트의 VM에는 내 PC의 `ssh`로 바로 들어갈 수 없다. 브라우저 SSH와 `gcloud compute ssh --tunnel-through-iap`은 된다.

## 15. 새 DB 서버에 복원

VM이나 DB 볼륨을 잃었을 때 매일 백업 하나로 새로 시작하는 절차다. **그 백업 뒤의 대출·신청·승인은 돌아오지 않는다.**

필요한 것은 셋이다: 버킷의 백업 파일, 따로 보관한 `deploy/.env` 값(백업에 없다), 이 저장소.

1. 새 VM을 준비하고 저장소를 받고 `.env`를 채운다(1~4번). `POSTGRES_USER`와 `POSTGRES_DB`는 예전과 같게 쓴다.
2. GCP 콘솔의 [Cloud Storage] → 버킷 → `daily/`에서 가장 최근 파일을 내 PC로 내려받는다. 콘솔은 받은 파일 이름 앞에 폴더 이름을 붙인다(`daily_chaekbang-daily-…dump`). 브라우저 SSH 창의 [파일 업로드]로 VM에 올리고 소유자만 읽게 한다.

```bash
mkdir -p ~/backups && chmod 700 ~/backups && mv ~/<파일 이름>.dump ~/backups/ && chmod 600 ~/backups/<파일 이름>.dump
```

3. **DB만** 띄운다. 앱을 먼저 띄우면 빈 DB에 표를 만들어 복원이 겹친다.

```bash
docker compose -f deploy/docker-compose.yml up -d --wait db
```

4. 분석용 DB 역할을 만든다. 역할은 DB 서버에 속해서 백업에 들어 있지 않고, 없으면 다음 단계가 `role "chaekbang_analytics" does not exist`로 멈춘다.

```bash
docker compose -f deploy/docker-compose.yml exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE ROLE chaekbang_analytics NOLOGIN"'
```

5. 복원한다. 아무것도 나오지 않고 끝나면 된 것이다.

```bash
docker compose -f deploy/docker-compose.yml exec -T db sh -c 'pg_restore --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < ~/backups/<파일 이름>.dump
```

6. 행 수를 본다. 0이 아니어야 할 표가 0이면 멈추고 다른 날의 백업을 본다.

```bash
docker compose -f deploy/docker-compose.yml exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select (select version_num from alembic_version), (select count(*) from libraries), (select count(*) from library_books), (select count(*) from holdings), (select count(*) from members), (select count(*) from loans)"'
```

7. 나머지를 띄운다(5번의 명령). 로그인 화면이 열리고 관리자로 로그인되는지 본다.
8. 도메인이 새 VM을 가리키게 하고(2번), 매일 백업(9번)과 버튼 배포(14번)의 설정을 새 VM에 다시 한다.

복원이 중간에 멈췄거나 앱을 먼저 띄웠으면 10번의 `dropdb … createdb` 명령으로 DB를 비우고 5번부터 다시 한다.

### 복원 연습

백업이 실제로 되는지 내 PC에서 가끔 확인한다. 개발 DB를 건드리지 않게 임시 컨테이너를 쓴다. 버킷에서 받은 파일의 이름은 `daily_`로 시작한다. 아래 `<파일 이름>.dump`에는 그 이름을 그대로 쓴다(WSL이면 `/mnt/c/Users/<Windows 사용자>/Downloads/…`).

```bash
docker run -d --rm --name chaekbang-restore -e POSTGRES_USER=chaekbang -e POSTGRES_PASSWORD=restore-only -e POSTGRES_DB=chaekbang pgvector/pgvector:0.8.6-pg16-trixie
```

```bash
docker exec chaekbang-restore psql -v ON_ERROR_STOP=1 -U chaekbang -d chaekbang -c "CREATE ROLE chaekbang_analytics NOLOGIN"
```

```bash
docker exec -i chaekbang-restore pg_restore --exit-on-error -U chaekbang -d chaekbang < <파일 이름>.dump
```

```bash
docker exec chaekbang-restore psql -U chaekbang -d chaekbang -Atc "select (select version_num from alembic_version), (select count(*) from libraries), (select count(*) from library_books), (select count(*) from holdings), (select count(*) from members), (select count(*) from loans)"
```

끝나면 컨테이너와 내려받은 파일을 지운다(회원 정보가 들어 있다).

```bash
docker stop chaekbang-restore
```
