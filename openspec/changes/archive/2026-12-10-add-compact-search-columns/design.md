# Design

## Context

키워드 순위(`app/library/recommendation/search.py`의 `ranked_query`)는 낱말마다, 칸마다 이렇게 비교한다.

```python
compact_sql(coalesce(Book.title, LibraryBook.title)).like("%낱말%")  # 서명·저자·소개
compact_sql(Book.subtitle).like("%낱말%")  # 부제·시리즈(공식만)
```

`compact_sql`(`app/core/text.py`)은 `lower(regexp_replace(translate(normalize(x, NFC), 전각, 반각), 공백류, '', 'g'))`다. 낱말이 2개면 책마다 이 식을 10번 계산하고, 점수 식이 WHERE와 ORDER BY에 함께 있다. 그 기관의 추천 가능한 책을 모두 훑으므로 49,940권 기관에서 키워드 순위 p50이 1,267ms였고, EXPLAIN ANALYZE에서 85%가 이 맞추기였다(`add-bench-vector-search`).

같은 모양의 선례가 있다. 서명·저자 찾기 키 `title_jamo_starts`·`author_jamo_starts`는 마이그레이션이 만든 SQL 함수(`ko_jamo_starts`)를 부르는 저장 생성 열이고(`d7a3c1e9b5f2`), 모델은 `Computed(..., persisted=True)`로 적으며 코드는 쓰지 않는다. 함수와 코드 규칙이 같은지는 `tests/core/test_text.py`가 DB에서 비교한다.

벤치용 DB 크기(2026-12-10): 공식 서지 260,666건(224MB), 기관 도서 547,685건(426MB), DB 전체 4.2GB. 벤치 장서는 소개가 비어 있다.

## Goals / Non-Goals

**Goals**

- 키워드 순위가 책마다 맞추기를 다시 계산하지 않게 한다.
- 같은 낱말이면 결과와 순서가 지금과 같다.
- 맞추기 규칙은 코드(`compact`)와 SQL에서 각각 한 곳이다.
- 벤치 DB에서 전후를 같은 기관 셋으로 잰다.

**Non-Goals**

- 색인(`pg_trgm`, 2-gram), 검색 엔진, 점수 한 번 계산. 미룰 일로 적는다(proposal).
- 서명·저자 찾기(`lookup.py`)와 사본 찾기(`GET /holdings?q=`)의 비교 방식 바꾸기.
- 가중치·순서 규칙 바꾸기.

## Decisions

### D1. 생성 열은 SQL 함수 `ko_compact`를 부른다

마이그레이션이 함수를 만든다.

```sql
CREATE FUNCTION ko_compact(value text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT lower(regexp_replace(
        translate(normalize(value, NFC), '<전각 U+FF01~U+FF5E>', '<반각 U+0021~U+007E>'),
        '[\s<U+00A0><U+200B><U+FEFF>]', '', 'g'
    ))
$$
```

- 쓰는 내장 함수(`normalize`, `translate`, `regexp_replace`, `lower`)는 모두 IMMUTABLE이다(개발 DB의 `pg_proc`에서 확인). 그래서 생성 열에 쓸 수 있다.
- STRICT라 NULL은 NULL이다. 원래 값이 없는 칸은 맞춘 값도 없다.
- 안에서 우리 함수를 부르지 않으므로 검색 경로가 빈 `pg_restore`에서도 계산된다(요구사항 "덤프에서 복원 가능"에 걸리지 않음). 시나리오로 확인한다.
- 마이그레이션은 앱 코드를 import하지 않고 전각·반각 표와 공백 글자를 `chr` 범위·`\u` 이스케이프로 직접 만든다. 작은따옴표(`'`, 반각 표 안에 있다)는 두 번 적는다. 코드 규칙이 바뀌면 새 리비전으로 함수와 열을 다시 만든다(jamo와 같음).

**대안: 식을 글자로 뽑아 `Computed`에 바로 넣기.** 시험해 보니 SQLAlchemy의 `literal_binds`로 뽑으면 반각 표의 `%`가 `%%`로 적혀 표가 한 칸씩 밀렸다(`Ａ` → `@`). 손으로 이스케이프하면 되지만 같은 식이 모델·마이그레이션 두 곳에 길게 남는다. 함수 이름 하나만 남기는 쪽을 고른다.

### D2. `compact_sql`도 `ko_compact`를 부른다

```python
COMPACT_FUNCTION = "ko_compact"


def compact_sql(expr):
    return getattr(func, COMPACT_FUNCTION)(func.coalesce(expr, ""))
```

- SQL 쪽 맞추기 규칙이 함수 하나가 된다. 지금 쓰는 곳(서명·저자 찾기의 `as_typed`, `long_enough`, `jamo_sql`)은 결과가 같다. `coalesce(x, '')`는 그대로라 NULL은 빈 문자열이다(`test_compact_sql_null`).
- 기존 테스트 `test_compact_same_in_python_and_sql`(스펙 `platform/text-normalization` "비교용 키 일치")이 이제 함수를 확인한다. 표본에 작은따옴표·역슬래시·`%`·폭 없는 공백·줄바꿈 없는 공백 값을 더한다(D1에서 표가 밀린 글자들이다).
- 내부 헬퍼 `_nfc_halfwidth_sql`은 `compact_sql`만 쓰므로 지운다. `FULLWIDTH`·`HALFWIDTH`는 코드 쪽 `halfwidth`가 계속 쓴다.
- `app/core/text.py` 머리 설명의 "저장하지 않는다"를 "검색 칸의 비교용 값은 DB가 생성 열로 저장한다(코드는 쓰지 않음)"로 고친다.

### D3. 열 8개, 이름은 `<칸>_compact`

| 테이블 | 열 |
| --- | --- |
| `books` | `title_compact`, `subtitle_compact`, `series_name_compact`, `author_compact`, `description_compact` |
| `library_books` | `title_compact`, `author_compact`, `description_compact` |

- 모두 `Text`, `Computed("ko_compact(<칸>)", persisted=True)`, NULL 허용.
- 기관 도서에는 부제·시리즈 칸이 없다. 지금 검색도 두 칸은 공식 값만 본다(`OFFICIAL_ONLY`). 탐색 때 "5칸씩"이라고 했던 것을 실제 칸에 맞춘다.
- 색인은 만들지 않는다(`LIKE '%…%'`는 B-tree를 못 탄다, Non-Goals).
- 모델 응답 스키마에는 넣지 않는다. 읽는 곳은 `search.py`뿐이다.

### D4. 점수 식

```python
def _compact(field):
    official = getattr(Book, f"{field}_compact")
    if field in OFFICIAL_ONLY:
        return official
    return func.coalesce(official, getattr(LibraryBook, f"{field}_compact"))


matched = _compact(field).like(pattern, escape="\\")
```

**같은 결과인 이유.** 지금 식은 `compact_sql(coalesce(B, L))`이고 새 식은 `coalesce(ko_compact(B), ko_compact(L))`이다.

- B가 NULL이 아니면: 지금은 `compact(B)`, 새 식도 `ko_compact(B)`(STRICT라 NULL이 아님). 같다. B가 빈 문자열이어도 둘 다 `''`이다.
- B가 NULL이고 L이 NULL이 아니면: 둘 다 `compact(L)`.
- 둘 다 NULL이면: 지금은 `'' LIKE '%낱말%'`이라 거짓, 새 식은 `NULL LIKE …`이라 NULL이고 `CASE`에서 0이다. 낱말은 `clean_keywords`가 빈 값을 빼므로 빈 문자열과 맞는 경우가 없다. 점수가 같다.
- 공식 서지가 없는 책(`outerjoin`)은 B 쪽 열이 모두 NULL이라 위의 둘째·셋째 경우다.

`OFFICIAL_ONLY` 칸(부제·시리즈)은 지금 `compact_sql(Book.x)`이고 NULL이면 `''`, 새 식은 NULL이다. 위와 같은 이유로 점수가 같다.

이 동치는 시나리오 "그 자리 맞추기와 같은 결과"로 확인한다. 테스트는 지금 식(그 자리에서 `compact_sql`)으로 만든 순위를 기준으로 두고 새 `keyword_ranking` 결과와 id 순서까지 비교한다.

### D5. 전후 측정

`evals.bench.search`는 고치지 않는다. 같은 기관 셋을 `--library-code`로 고정하고 `--out`으로 파일 이름을 나눈다.

1. **전**: 이 change의 코드 변경 전에 잰다(apply의 첫 태스크). 지금 브랜치에는 아직 코드 변경이 없다.
2. 벤치용 DB에 마이그레이션을 올린다. 벤치용 DB는 백업하지 않는다(4.2GB). PostgreSQL의 DDL은 트랜잭션 안이라 실패하면 그대로 남고, 되돌리기는 `alembic downgrade`(열과 함수만 지움)로 한다.
3. `VACUUM ANALYZE books, library_books`(테이블을 다시 썼으므로 통계를 새로).
4. **후**: 코드 변경 뒤 같은 명령으로 잰다.

결과는 기관마다 전체·키워드·벡터 p50·p95 전후 표로 `evals/bench/README.md`에 적는다. 벤치 장서는 소개가 비어 있어서 실제 서비스(소개가 있는 장서)에서는 줄어드는 몫이 더 클 것으로 본다. 그 재기는 미룬다.

### D6. 개발 DB 적용은 사용자가

개발 DB(`chaekbang`)는 사용자가 백업 뒤 `&&`로 이어 올린다(tasks에 명령을 다 채워 둔다). 테스트 DB는 테스트가 올린다. VM은 다음 배포에서 앱 시작의 마이그레이션이 올린다.

## Risks / Trade-offs

- **테이블 다시 쓰기**: 생성 열을 더하면 `books`·`library_books`를 다시 쓰고 그동안 쓰기가 막힌다. 개발 DB·VM(수백 권)은 금방이다. 벤치용 DB(기관 도서 547,685건)는 몇 분으로 어림하고 측정 때 걸린 시간을 적는다.
- **저장 크기**: 소개가 사실상 두 번 저장된다. 벤치는 소개가 없어 이 증가를 보여 주지 못한다. 전후 테이블 크기(`pg_total_relation_size`)를 함께 적는다.
- **규칙이 바뀔 때**: `compact` 규칙을 고치면 함수만 바꿔서는 저장된 값이 그대로다. 새 리비전에서 열을 지우고 다시 만들어야 한다. `app/core/text.py`의 설명과 `app/library/README.md`에 적는다.
- **효과가 기대보다 작을 수 있음**: 근사(466 → 132ms)는 칸 2개였다. 칸 5개, `coalesce`, 행 너비 증가로 덜 줄 수 있다. 측정한 숫자를 그대로 적고, 줄지 않으면 멈추고 알린다(되돌릴지 사용자가 정함).
- **동치 깨짐**: D4의 논리가 틀리면 순서가 바뀐다. 시나리오 테스트가 지금 식을 기준으로 비교해 잡는다.

## Migration Plan

1. 새 리비전(`down_revision = "c4f81a2d7e55"`): `CREATE FUNCTION ko_compact` → 두 테이블에 생성 열 8개 `add_column`.
2. downgrade: 열 8개 지우기 → `DROP FUNCTION IF EXISTS ko_compact(text)`.
3. 확인: `upgrade head && downgrade -1 && upgrade head && alembic check`(테스트 DB 쪽은 기존 스키마 테스트).

## Open Questions

없음. 측정 결과 키워드 순위가 거의 줄지 않으면 그때 사용자에게 묻는다(Risks).

## 결과 (2026-12-10, 내 PC: CPU 8개·WSL2·메모리 7.8GB, PostgreSQL 기본 설정)

벤치용 DB, 같은 기관 셋, 질의 30개 × 5번(준비 1번 버림). 전 측정은 코드를 바꾸기 전에 했다. 단위 ms.

| 기관 | 추천 가능 | 전체 p50 전 → 후 | 전체 p95 전 → 후 | 키워드 p50 전 → 후 | 키워드 p95 전 → 후 | 벡터 p50 전 → 후 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 732228 | 999 | 87 → 32 | 129 → 43 | 64 → 9 | 122 → 13 | 24 → 23 |
| 127015 | 8,877 | 580 → 171 | 882 → 225 | 446 → 44 | 636 → 60 | 129 → 126 |
| 111119 | 49,940 | 2,096 → 747 | 2,977 → 988 | 1,493 → 174 | 2,106 → 244 | 686 → 572 |

- 키워드 순위 p50이 세 기관 모두 약 86~90% 줄었다. 근사(466 → 132ms, 72%)보다 컸다. 근사는 칸 2개만 저장 값으로 바꿨고, 이번에는 칸 5개 모두를 바꿨다.
- 49,940권 기관의 낱말 2개(`공룡`, `그림책`) 키워드 순위 EXPLAIN ANALYZE: 168ms. 계획에 `ko_compact`·`normalize`가 없고 `COALESCE(books.title_compact, library_books.title_compact) ~~ '%공룡%'`처럼 저장된 열만 비교한다. 남은 시간은 기관 도서·사본 훑기와 점수 정렬이다.
- 마이그레이션: 벤치용 DB 1분 29초(공식 서지 260,666건, 기관 도서 547,685건). 테이블 크기 `books` 224 → 248MB(+11%), `library_books` 426 → 471MB(+11%). 소개가 비어 있는 장서라 실제 장서에서는 더 늘어난다.
- 마이그레이션 뒤 `library_books`의 VACUUM은 병렬 작업자가 Docker `/dev/shm`(64MB)을 넘어 실패했다. `VACUUM (PARALLEL 0, ANALYZE)`로 돌렸다(tasks 4.1 명령을 고침).
- 이제 큰 기관에서는 벡터 순위(p50 572ms)가 키워드 순위보다 느리다. 벡터 색인은 `add-bench-vector-search`의 결론대로 제품에 넣지 않는다.
- pytest 2673 통과·7 건너뜀. 동치 테스트는 식을 일부러 틀리게 바꾸면(기관 값을 먼저) 실패하는 것을 확인했다.
