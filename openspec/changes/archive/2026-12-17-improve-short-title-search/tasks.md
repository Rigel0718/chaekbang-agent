# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 벤치용 DB에는 쓰지 않는다(평가는 트랜잭션을 되돌린다). LLM·외부 API 호출과 마이그레이션은 없다. 평가 질의와 지금 채점은 바꾸지 않는다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다. 테스트 docstring에 요구사항 이름을 적는다.

## 1. 평가 먼저

- [x] 1.1 `tests/evals/`에 "바른 짧은 말 표"의 시나리오 테스트를 쓴다. 확인: 실패한다
- [x] 1.2 design D8대로 `evals/catalog_search/`와 `evals/bench_eval/search.py`에 표를 더한다. 확인: 1.1 통과, 지금 질의·표의 테스트 그대로 통과
- [x] 1.3 검색 코드를 고치기 전에 `evals.catalog_search`, `evals.bench_eval search`, `evals.bench_eval search --sample 300`을 돌린다. 확인: 오타 표가 2026-12-15 기준선과 같고 새 표의 기준선이 남는다

## 2. 짧은 질의 찾기

- [x] 2.1 `tests/library/test_book_lookup.py`에 `catalog/book-lookup` delta의 새 시나리오 테스트를 쓴다(기관 분리, 추천 가능한 책만 포함). 확인: 새 테스트가 실패한다
- [x] 2.2 `app/core/text.py`에 글자 끝과 첫 두 글자의 정규식을 두고 Python과 PostgreSQL이 같은 결과를 내는지 `tests/core/test_text.py`로 본다
- [x] 2.3 design D1~D4대로 `lookup.py`에 두 글자 이하 질의의 찾기를 더한다. `_similarity`, `_best`, `found_in_text`, `suggest_books`는 고치지 않는다. 확인: 2.1의 포함·유사·순서 테스트 통과
- [x] 2.4 design D5대로 비슷한 말을 고른 낱말로 맞춘다. 확인: 비슷한 말 테스트와 `tests/library/test_catalog_api.py` 통과
- [x] 2.5 `test_book_lookup_speed.py`에 두 글자 오타, 두 글자 바른 말, 한 글자 질의를 더한다. 확인: 5,000권에서 각각 200ms 이하

- [x] 2.6 (추가) 한 글자 질의의 포함을 낱말 첫머리로 좁힌다(design D1). 확인: 새 시나리오 "한 글자는 낱말 첫머리만", "한 글자 저자" 테스트 통과

## 3. 전후 비교

- [x] 3.1 1.3과 같은 세 평가를 다시 돌린다. 확인:
  - 두 글자 이하 오타가 design의 값과 같다(일원1동 66.2 / 81.1 / 74.5%, 글혜윰 78.1 / 93.2 / 85.6%)
  - 세 글자 이상 오타와 suggest·found·unrelated 줄이 전과 똑같다
  - 바른 두 글자 낱말(서명)의 섞임이 0%이고 결과 없음이 늘지 않는다
- [x] 3.2 두 기관에서 실제 `find_books`의 전후 시간을 design "시간"과 같은 방법으로 잰다. 확인: 두 글자의 중앙값과 최대가 전보다 늘지 않고, 한 글자의 최대를 알린다
- [x] 3.3 좋아진 질의와 나빠진 질의를 모두 보이고 design에 없는 변화가 있으면 까닭을 적는다

- [x] 3.4 (추가) 2.6 앞뒤로 두 기관의 한 글자 낱말 전체를 견준다. 확인: 빠진 책은 모두 낱말 중간에서 맞은 책이고, 결과가 0권이 되는 질의가 없고, 두 글자 질의의 결과는 똑같다. 한 글자의 시간도 다시 잰다

## 4. 마무리

- [x] 4.1 `app/library/README.md`, `evals/catalog_search/README.md`, `evals/bench_eval/README.md`에 규칙과 새 기준선을 적는다
- [x] 4.2 `scripts/test_changed.py`, 로컬 표본 테스트 `tests/samples`, `uv run ruff check .`, `uv run ruff format --check .`, `openspec validate improve-short-title-search --strict`. 확인: 모두 통과하고 통과 수를 알린다
- [x] 4.3 브라우저에서 `마`, `사과`, `안넝`, `소녀`, `데미ㅇ`(자동완성)을 확인한다(AI 사서 응답은 가로채 LLM을 부르지 않는다)
- [x] 4.4 **멈춘다.** 한 일을 요약하고 커밋할지 묻는다

## Workflow follow-up

- 사람이 확인한 뒤 archive하고 `docs/roadmap.md`의 상태·미룬 일과 `CLAUDE.md`의 "현재 단계"를 고친다.
