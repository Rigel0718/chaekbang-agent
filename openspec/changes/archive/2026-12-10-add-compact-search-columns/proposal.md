# Proposal

## Why

`add-bench-vector-search`에서 재 보니, 49,940권 기관에서 주제로 찾기가 약 2초(p50 2,064ms)이고 그중 약 60%가 키워드 순위(p50 1,267ms)다. EXPLAIN ANALYZE로 보면 키워드 시간의 85%는 검색할 때마다 책마다 칸 5개(서명·부제·시리즈·저자·소개)를 그 자리에서 비교용으로 맞추는(`compact`: NFC, 전각 → 반각, 공백 지우기, 소문자) 계산이다. 맞춘 값이 이미 저장돼 있다고 본 근사는 466ms → 132ms(서명·저자 2칸, 낱말 2개)였다.

MVP 작은도서관(약 1,000권)은 지금도 키워드 p50 69ms라 급하지 않다. 그래도 바꿀 코드가 작고, 전후를 잴 벤치 도구가 있어서 지금 한다(2026-12-10 탐색 결정). 규칙은 그대로 두고 계산하는 때만 "검색할 때마다"에서 "값을 저장할 때 한 번"으로 옮긴다.

## What Changes

- **맞춘 값 생성 열**: 검색 칸마다 비교용 맞추기(`compact`) 규칙으로 DB가 계산해 저장하는 생성 열을 둔다. 원래 값이 NULL이면 NULL이다. 코드는 이 열에 쓰지 않는다(`title_jamo_starts`와 같은 방식).
  - `books`: 서명·부제·시리즈·저자·소개 5칸(`title_compact`, `subtitle_compact`, `series_name_compact`, `author_compact`, `description_compact`)
  - `library_books`: 서명·저자·소개 3칸(`title_compact`, `author_compact`, `description_compact`). 기관 도서에는 부제·시리즈 칸이 없다(지금 검색도 부제·시리즈는 공식 값만 본다).
- **SQL 함수 `ko_compact(text)`**: 마이그레이션이 만드는 IMMUTABLE 함수로, 코드의 `compact`와 같은 규칙이다. 생성 열이 이 함수를 부른다. `compact_sql`도 이 함수를 부르게 해서 SQL 쪽 규칙을 한 곳에 둔다.
- **키워드 순위 비교**: `ranked_query`의 점수가 칸마다 `coalesce(공식 맞춘 값, 기관 맞춘 값) LIKE '%낱말%'`로 비교한다(부제·시리즈는 공식 맞춘 값만). 공식 값과 기관 값을 한 칸에 합치지 않는다(층 규칙). 같은 낱말이면 결과와 순서가 지금과 같다.
- **전후 측정**: 벤치용 DB(`chaekbang_bench`)에서 `evals.bench.search`로 마이그레이션 전후를 같은 기관 셋에서 잰다. 결과는 `evals/bench/README.md`와 design에 적는다.

**하지 않는 것**(미룰 일로 `docs/roadmap.md`에 적는다):

- `pg_trgm` trigram 색인: 한국어 주제어의 약 80%가 두 글자 이하라 색인을 타지 못한다.
- 2-gram 색인: `pg_bigm`이 지금 DB 이미지(`pgvector/pgvector`)에 없다.
- 검색 엔진(Elasticsearch + nori).
- 점수를 한 번만 계산하기(WHERE와 ORDER BY가 같은 점수 식을 씀): 효과가 작아 이번에 넣지 않는다.
- 소개가 있는 장서로 다시 재기: 벤치 장서는 소개가 비어 있다.
- 서명·저자 찾기(`lookup.py`)의 비교를 생성 열로 바꾸기: 이번 측정 대상이 아니다.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `catalog/collection-search`: 요구사항 "키워드 비교 값"을 더한다(저장된 맞춘 값과 비교, 공식 값이 있으면 기관 값은 보지 않음, 고친 값은 다음 검색부터, 그 자리 맞추기와 같은 결과·순서). 지금 있는 요구사항은 바뀌지 않는다. 결과와 순서가 바뀌지 않기 때문이다.
- `platform/database-schema`: 요구사항 "비교용 맞춘 값 열"을 더한다(생성 열 8개, SQL 함수와 코드 규칙의 일치, NULL 처리, 직접 쓰기 거부, 검색 경로가 빈 상태, 되돌리고 다시 적용). 지금 있는 요구사항은 바뀌지 않는다.

## Impact

- 고치는 파일: `app/core/text.py`(SQL 함수 이름, `compact_sql`), `app/central/models.py`(`Book` 생성 열 5개), `app/library/models/catalog.py`(`LibraryBook` 생성 열 3개), `app/library/recommendation/search.py`(점수 식), `app/library/README.md`, `evals/bench/README.md`, archive 때 `docs/roadmap.md`와 `CLAUDE.md`
- 새 파일: 마이그레이션 하나(`ko_compact` 함수와 생성 열 8개), 테스트
- 마이그레이션: 생성 열을 더하면 `books`·`library_books` 테이블을 한 번 다시 쓴다. 개발 DB는 수백 권이라 금방이고, 벤치용 DB(공식 서지 260,666건, 기관 도서 수십만 건)는 분 단위로 어림한다. 테이블이 다시 써지는 동안 쓰기가 막힌다. 개발 DB 적용은 사용자가 백업 뒤 한다.
- 저장 크기: 소개 칸이 사실상 한 번 더 저장된다(공백만 빠진 값). 실제 서비스 장서는 소개가 있어 늘어나는 크기가 벤치보다 크다.
- 화면, API, 응답 모양, `.env` 값, 외부 호출, LLM 호출은 바뀌지 않는다
- VM은 다음 배포 때 앱 시작의 마이그레이션이 적용한다(`platform/deployment` "시작할 때 마이그레이션")
