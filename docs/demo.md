# 데모

데모는 기관 두 곳을 쓴다. 배포는 [deploy/README.md](../deploy/README.md)대로 먼저 띄운다.

VM 없이 내 PC에서 할 때는 README 4~5만 하고 `deploy/.env`의 `DOMAIN`을 `localhost`로 둔다. 주소는 `https://localhost/`이고, Caddy의 내부 인증서라 브라우저 경고가 처음에 한 번 나온다. 아래 명령은 내 PC의 저장소 루트에서 그대로 쓴다. 개발용 `docker compose up -d db`와 함께 켜 두지 않는다(같은 PC에서 메모리를 나눠 쓴다).

| 기관 | 책 | 보여 주는 것 |
| --- | --- | --- |
| 데모 작은도서관 (`demo-admin`, `demo-kiosk`) | 실제 ISBN 도서 목록 파일 `import-samples/demo-collection.csv`(110권) | 추천, 찾기, 희망도서, 분석, 큐레이션, 구매 요청서 |
| 햇살 작은도서관 (`sunny-admin`, `sunny-kiosk`) | 시드의 가짜 책 | 회원 로그인, 대출·반납, 연체 안내, 대출 분석 |

- 햇살의 책·회원은 만들어 낸 가짜 데이터다. 영상에서 햇살의 서지를 실제 책처럼 말하지 않는다.
- 도서 목록 파일은 `import-samples/demo-collection.csv`다. 저장소에 넣지 않는 파일이라 `git clone`으로는 따라오지 않고, 브라우저를 연 내 PC에서 올린다. 실험용 도서(525권)는 쓰지 않는다([data-sources.md](data-sources.md)).
- 표지는 원본 URL로만 보이고 출처가 함께 보인다.

## 준비 순서

순서를 지킨다. 시드를 채움 **뒤에** 돌려야 시드의 가짜 ISBN이 실제 ISBN과 겹쳐도 데모 기관이 채움으로 만든 진짜 서지에 연결된다. 명령은 VM의 저장소 루트에서 실행한다.

1. **데모 기관 만들기** ([README 6](../deploy/README.md))

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/create_library.py --name "데모 작은도서관" --prefix demo
```

2. **도서 등록**: `demo-admin`으로 로그인 → [도서 등록] 탭 → 파일 [올리기] → [도서 정보 확인](책마다 외부 도서 API를 1~3번 부른다) → 확인이 필요한 도서 정리 → [등록] → 추천 준비가 끝날 때까지 탭에 머문다. 확인 없이 등록하려면 책마다 창에서 [입력한 정보로 등록할게요]를 누른다.

3. **시드와 겹치는 ISBN 수 확인** (0이면 걱정할 것이 없다)

```bash
ISBNS=$(docker compose -f deploy/docker-compose.yml exec -T app python -c "from app.seed.catalog import generate_books; from app.seed.runner import DEFAULT_SEED; print(','.join(repr(b['isbn']) for b in generate_books(DEFAULT_SEED) if b['isbn']))") && docker compose -f deploy/docker-compose.yml exec -T db psql -U chaekbang -d chaekbang -Atc "select count(*) from library_books where isbn in ($ISBNS)"
```

   1 이상이면 그 책들이 5번 뒤에도 `enriched`인지 확인하고, 채움에서 못 찾은 책이 겹치면 알려 준다.

4. **채움**: 호출 수(ISBN 하나에 최대 3번)를 확인하고 실행한다([README 7](../deploy/README.md)).

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/enrich_books.py --limit 300
```

5. **도서 분류**: `demo-admin`으로 관리자 화면에 로그인해 [도서 목록] 칸 머리의 [도서 분류]를 누른다(어린이 도서 구분을 채운 서지에 맞춘다). "N권의 분류가 바뀌었어요."가 보이면 된다.

6. **시드** (`.env`의 `SEED_ADMIN_PASSWORD`, `SEED_KIOSK_PASSWORD`가 채워져 있어야 한다. 바꿨으면 `up -d app`으로 다시 만든다)

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/seed.py
```

   햇살(`sunny-*`)과 푸른숲(`forest-*`)이 생긴다. 푸른숲은 데모에서 쓰지 않는다.

7. **임베딩**

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/embed_books.py --incremental
```

8. **운영자 계정** ([README 12](../deploy/README.md)): 현황판을 볼 계정을 만들고, `deploy/.env`의 `OPERATOR_ALLOWED_IPS`에 내 IP가 들어 있는지 본다.

```bash
docker compose -f deploy/docker-compose.yml exec app python scripts/create_operator.py --login-id <아이디>
```

9. **확인**: `demo-kiosk`로 "공룡 책"처럼 데모용 도서에 맞는 질문을 해 카드가 나오는지 본다(LLM 호출).

## 영상 순서

화면 크기는 도서관 PC 정도(예: 1280×800)로 둔다. 키오스크 토큰은 브라우저마다 하나라서, 데모 기관과 햇살의 이용자 화면은 크롬 프로필을 둘로 나눠 미리 로그인해 둔다. 관리자 화면은 같은 프로필의 새 탭에서 열 수 있다. 영상에 비밀번호 입력 장면이 보이지 않게 한다.

| # | 기관·화면 | 하는 것 | 보여야 할 것 |
| --- | --- | --- | --- |
| 1 | 데모 · 로그인 | `demo-kiosk` 로그인 | 시작 화면 "화면을 눌러 시작하세요" |
| 2 | 데모 · 이용자 | 주제로 묻기(예: "가벼운 에세이 추천해 줘") | 소장 도서 카드와 추천 이유 |
| 3 | 데모 · 이용자 | 어린이 책 묻기(예: "초등 저학년이 읽을 과학 책") | 어린이 도서만 |
| 4 | 데모 · 이용자 | 카드의 비슷한 책 | 근거 문구가 있는 관련 책 |
| 5 | 데모 · 이용자 | 아는 책 제목을 치고 Enter | "'친 제목' 검색 결과", "이 책을 찾으시나요?"와 관련 책 |
| 6 | 데모 · 이용자 | 없는 책 묻기 → [희망도서 신청] (ISBN을 적는다) | 회원 로그인 뒤 신청 완료 |
| 7 | 햇살 · 이용자 | [회원 로그인](휴대폰 번호) → [대출·반납]으로 빌리고 반납 | 대출·반납 완료 |
| 8 | 햇살 · 관리자 | [AI 도우미]에 "분야별로 책이 몇 권인지 알려 주세요" | 표와 막대 |
| 9 | 데모 · 관리자 | [AI 도우미]로 큐레이션 초안 → [초안 보기] → 승인 | 게시됨, 이용자 화면에서 보임 |
| 10 | 햇살 · 관리자 | [오늘의 연체] (양식은 기본 양식 그대로. 고치려면 [도서관 안내]의 연체 안내 양식) | 회원별 문안 |
| 11 | 데모 · 관리자 | [희망도서] 확인 → [AI 도우미]로 구매 요청서 → 승인 | 정가와 총액이 기록된 확정본 |

- 6번과 11번의 희망도서에는 **데모용 도서에 없는 실제 ISBN**을 적는다. 구매 요청서의 정가는 YES24를 그때 조회하므로 햇살의 가짜 ISBN으로는 안 된다.
- 6번의 회원은 데모 기관 [회원] 탭에서 먼저 등록한다(영상용 가상 이름·번호. 실제 사람 번호를 쓰지 않는다).
- 7번의 회원 번호는 햇살 관리자 [회원] 탭에서, 빌릴 책의 등록번호는 [도서 목록]에서 확인해 둔다.
- 대출·반납은 두 기관 모두 된다. 데모 기관에서 보이려면 [회원]에서 회원을 먼저 등록한다.
- 영상 전에 8번까지 한 번 돌려 본다. 실행 수 상한(기관마다 하루 AI 사서 500, AI 도우미 200) 안이다.

## 끝난 뒤

데모에 쓴 회원 정보는 가상이어야 한다. 실제 기관을 받기 전에는 데모 DB를 지우고 새로 시작한다.
