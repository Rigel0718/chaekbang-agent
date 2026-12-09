# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 개발 DB(`chaekbang`) 마이그레이션은 사용자가 직접 한다(백업 뒤 `&&`로 잇는 명령). 벤치용 DB(`chaekbang_bench`)에 올리고 재는 명령도 줄이지 않고 다 채워서, 어느 창(내 PC의 WSL 터미널, 저장소 폴더 `/home/pollux/chaekbang-agent`)에서 하는지 함께 준다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다.

## 1. 전 측정 (코드를 바꾸기 전)

- [x] 1.1 벤치용 DB에서 지금 코드로 검색 시간을 잰다. 기관은 지난 측정과 같은 셋으로 고정한다. 명령(내 PC, 저장소 폴더):
  ```bash
  uv run python -m evals.bench.search --library-code 732228 --library-code 127015 --library-code 111119 --out evals/bench/data/search_before_compact.json
  ```
  확인: 기관마다 전체·키워드·벡터 p50·p95를 표로 알린다. 지난 측정(README의 결과 표)과 크게 다르면 그 차이를 함께 적는다
- [x] 1.2 벤치용 DB의 두 테이블 크기를 적는다(`pg_total_relation_size('books')`, `pg_total_relation_size('library_books')`). 확인: 숫자를 알린다

## 2. 맞추기 함수와 생성 열

- [x] 2.1 `tests/platform/test_database_schema.py`에 요구사항 "비교용 맞춘 값 열"의 테스트 다섯을 쓴다(시나리오 "맞춘 값 열의 자동 계산", "비어 있는 칸", "맞춘 값 열에 직접 쓰기", "검색 경로가 빈 상태의 맞춘 값", "되돌리고 다시 적용"). `tests/core/test_text.py`의 `SAMPLES`에 작은따옴표·역슬래시·`%`·폭 없는 공백·줄바꿈 없는 공백 값을 더한다(design D2). 확인: 새 테스트가 실패한다
- [x] 2.2 마이그레이션을 쓴다(design D1, Migration Plan): `ko_compact` 함수(앱 코드 import 없이 표를 직접 만듦, 작은따옴표 두 번), `books` 생성 열 5개·`library_books` 생성 열 3개, downgrade. 모델에 `Computed("ko_compact(<칸>)", persisted=True)` 열을 더한다(`app/central/models.py`, `app/library/models/catalog.py`, design D3). 확인: 테스트 DB에서 `upgrade head`·`downgrade -1`·`upgrade head`, `test_models_match_migrations` 통과, 2.1 테스트 통과
- [x] 2.3 `app/core/text.py`: `COMPACT_FUNCTION = "ko_compact"`, `compact_sql`이 함수를 부르게 하고 `_nfc_halfwidth_sql`을 지우고 머리 설명을 고친다(design D2). 확인: `uv run pytest tests/core/test_text.py tests/library/test_book_lookup.py tests/library/test_book_lookup_speed.py tests/library/test_chat_lookup.py` 통과(서명·저자 찾기도 `compact_sql`을 쓴다)

## 3. 키워드 순위

- [x] 3.1 `tests/library/test_collection_search.py`에 요구사항 "키워드 비교 값"의 테스트 다섯을 쓴다(시나리오 "그 자리 맞추기와 같은 결과", "전각·분해형 값", "고친 값으로 찾기", "공식 값이 있으면 기관 값은 보지 않음", "공식 값이 비면 기관 값"). 첫 시나리오는 지금 식(칸마다 그 자리에서 `compact_sql`)으로 만든 순위를 테스트 안에 기준으로 두고 `keyword_ranking`(깊이 30)과 id 순서까지 비교한다(design D4). 확인: 첫 시나리오 밖의 넷은 지금도 통과할 수 있다(동작이 같으므로). 통과 여부를 알린다
- [x] 3.2 `search.py`의 `_score`가 저장된 맞춘 값 열을 쓰게 한다(design D4). 머리 설명을 고친다. 확인: 3.1 테스트, `tests/library/test_collection_search.py`, `tests/library/test_topic_recommendation.py` 통과
- [x] 3.3 전체 `uv run pytest`와 `uv run ruff check . && uv run ruff format --check .`가 통과한다. 확인: 통과 수를 알린다

## 4. 벤치용 DB 적용과 후 측정

- [x] 4.1 벤치용 DB에 마이그레이션을 올리고 걸린 시간을 잰다. 벤치용 DB는 백업하지 않는다(4.2GB, 실패하면 트랜잭션이 되돌리고 되돌리기는 `downgrade -1`, design D5). 명령(내 PC, 저장소 폴더):
  ```bash
  time uv run python -c "from alembic import command; from app.core.config import get_settings; from app.core.migrations import alembic_config; from evals.bench.load import bench_url; command.upgrade(alembic_config(bench_url(get_settings().database_url)), 'head')" && docker compose exec -T db psql -U chaekbang -d chaekbang_bench -c "VACUUM ANALYZE books" && docker compose exec -T db psql -U chaekbang -d chaekbang_bench -c "VACUUM (PARALLEL 0, ANALYZE) library_books"
  ```
  확인: 걸린 시간과 두 테이블의 새 크기를 적는다(1.2와 비교). (실행 중 고침: `library_books`의 병렬 VACUUM이 Docker `/dev/shm` 64MB에서 실패해 `PARALLEL 0`으로 바꿨다)
- [x] 4.2 후 측정. 명령(내 PC, 저장소 폴더):
  ```bash
  uv run python -m evals.bench.search --library-code 732228 --library-code 127015 --library-code 111119 --out evals/bench/data/search_after_compact.json
  ```
  확인: 1.1과 나란히 기관마다 전체·키워드·벡터 p50·p95 전후 표를 알린다. 49,940권 기관의 키워드 p50이 거의 줄지 않으면(20% 미만) **멈추고 알린다**(design Risks)
- [x] 4.3 49,940권 기관(111119)에서 낱말 2개 질의 하나의 키워드 순위를 EXPLAIN ANALYZE로 보고, 맞추기 계산이 사라졌는지(계획에 `ko_compact`·`normalize`가 없는지) 확인한다. 확인: 실행 시간과 계획의 요점을 알린다

## 5. 문서

- [x] 5.1 `evals/bench/README.md`의 결과 절에 전후 표(1.1, 4.2)와 테이블 크기·마이그레이션 시간(1.2, 4.1)을 더한다. `app/library/README.md`의 "AI 사서" 절 키워드 검색 설명과 서명·저자 찾기 키 규칙 옆에 맞춘 값 열을 적는다(코드는 쓰지 않음, 규칙을 바꾸면 새 리비전으로 열을 다시 만듦). 확인: 두 파일의 바뀐 줄을 알린다
- [x] 5.2 design의 끝에 "결과" 절을 더한다(전후 표, 크기, 시간, 4.3의 계획 요점). 확인: 숫자가 4.x와 같다
- [x] 5.3 **멈춘다.** 여기까지 한 일과 개발 DB 적용 명령을 알린다. 사용자가 개발 DB에 직접 올린다(내 PC, 저장소 폴더):
  ```bash
  mkdir -p /home/pollux/chaekbang-backups && docker compose exec -T db pg_dump -U chaekbang -d chaekbang -Fc > /home/pollux/chaekbang-backups/chaekbang-$(date +%Y%m%d-%H%M)-before-compact-columns.dump && uv run alembic upgrade head && uv run alembic current
  ```
  확인: 사용자가 `alembic current`의 출력(새 리비전 id와 `(head)`)을 알려 준다

## 6. archive 때

- [x] 6.1 `docs/roadmap.md`: 이 change의 줄(상태, 전후 숫자), 미룬 일의 "키워드 순위의 속도" 줄을 고친다(생성 열은 끝남, 남은 것: `pg_trgm`·2-gram·검색 엔진, 점수 한 번 계산, 소개가 있는 장서로 다시 재기, 서명·저자 찾기 비교를 생성 열로). `CLAUDE.md` "현재 단계"를 고친다. 확인: 두 파일의 바뀐 줄을 알린다
