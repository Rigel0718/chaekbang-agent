# Proposal

## Why

[도서 등록] 탭으로 책을 모아 확인하고 등록할 수 있게 됐지만(`add-registration-candidates`), 흐름이 세 군데서 끊긴다. 외부에서 찾은 소개가 틀리거나 비어도 고칠 수 없고, 등록한 책은 운영자가 `scripts/embed_books.py`를 돌릴 때까지 AI 사서의 주제 찾기에 벡터로 걸리지 않으며, 예전 [도서 등록] 창과 `/holding-imports`가 남아 같은 일을 하는 길이 둘이다.

## What Changes

- **소개 고치기**: 등록할 도서 창에서 소개를 고치거나 새로 적는다. 관리자가 적은 소개만 800자까지다. 고친 소개는 그 기관의 기관 도서에 저장하고 공식 서지(`books`)는 바꾸지 않는다. 소개만 기관 값을 먼저 쓴다. 다른 기관에는 보이지 않는다.
- **고친 소개의 벡터**: 공식 서지에 연결된 책이라도 기관 소개가 있으면 기관 도서 벡터를 쓴다.
- **추천 준비(벡터)**: 등록이 끝나면 화면이 새 API를 이어서 불러 벡터를 만들고 "N권 중 M권 준비했어요"를 보인다. 임베딩 서버가 꺼졌거나 탭을 떠나면 남은 권수와 [이어서 준비]가 남는다. 등록은 임베딩 서버와 상관없이 끝난다.
- **외부 장애 때의 길**: 확인 전 책도 도서명·저자가 있으면 [입력한 정보로 등록할게요]를 쓸 수 있다. ISBN은 남겨 운영자 채움이 나중에 연결한다.
- **이미 있는 책 바로 추가**: 이미 가진 책은 외부 확인 없이 기존 도서 정보로 바로 등록할 수 있다. 후보에 권수(1~99)를 두어 한 번에 여러 권을 더한다. 등록 전 확인창이 이미 있는 책이 몇 권인지 알린다.
- **BREAKING** 예전 등록 경로를 없앤다: [도서 목록]의 [도서 등록] 버튼과 창(한 권·파일), `/holding-imports` API 전부, `holding_imports` 테이블과 그 기록. 파일의 열 직접 지정(`column_mapping`)과 지난 파일 등록 기록 보기도 함께 없어진다.

범위 밖:
- 이미 만든 공식 서지의 빈 값(KDC, 표지 등) 채우기. 다음 change 후보로 `docs/roadmap.md`에 적는다
- 등록한 책의 소개·청구기호·자료실 고치기, 파일의 원래 등록일, 도서관별 하루 호출 한도(미룬 일 그대로)
- 운영자 스크립트(`enrich_books.py`, `embed_books.py`)와 `POST /library-books`·`POST /holdings`는 남긴다
- 출처 순서와 등록번호 자동 매김은 바꾸지 않는다

## Capabilities

### New Capabilities

없음

### Modified Capabilities

- `catalog/registration-candidates`: 소개 고치기, 확인 전 책의 입력한 정보로 등록, 등록할 때 소개 저장, 이미 있는 책과 권수
- `catalog/holdings-import`: 미리 보기·적용·기록·권한·열 직접 지정 제거. 파일 읽기와 도서·사본을 만드는 규칙만 남김
- `catalog/library-books`: 표시 값에서 소개만 기관 값 먼저
- `catalog/collection-search`: 키워드 비교에서 소개만 기관 값 먼저
- `catalog/book-embeddings`: 기관 소개가 있는 연결된 책은 기관 도서 층, 관리자의 벡터 준비 API
- `catalog/book-enrichment`: 가져오기와 분리 요구사항 제거
- `catalog/holdings`: 입수 구분·사본 상태에서 파일 등록을 가리키는 말
- `features/children`: 파일 근거를 인식하는 시점
- `platform/operator-dashboard`: 벡터가 없는 기관 도서를 세는 조건
- `platform/database-schema`: 테이블 36개 → 35개, 후보의 소개·권수 열
- `platform/web-ui`: 예전 [도서 등록] 창 제거, 소개 칸, 추천 준비 표시

## Impact

- 코드: `app/library/`(등록 후보, 표시 값, 키워드 검색, 벡터 두 층, 새 API), `app/operator/services/dashboard.py`, `app/web/public/admin/`(`imports.js` 삭제, `collection.js`, `registration.js`, `index.html`), `app/main.py`, `app/models.py`
- API: `GET /book-embeddings/status`, `POST /book-embeddings/build` 추가. `/holding-imports` 아래 전부 제거
- DB: 마이그레이션 하나(열 추가, 테이블 제거). 지운 파일 등록 기록은 백업으로만 되살린다
- 문서: `docs/`(design, glossary, roadmap, ui-ux, data-sources, demo), `deploy/README.md`, 패키지 README, `CLAUDE.md`
- 외부 API·LLM 호출은 늘지 않는다. 확인은 가짜 출처로 한다
