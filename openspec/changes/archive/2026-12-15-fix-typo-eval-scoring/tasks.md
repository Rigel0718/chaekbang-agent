# Tasks

## 1. 정답 묶음과 지표

- [x] 1.1 `evals/catalog_search/queries.py`의 `Query`와 `metrics.py`의 `Outcome`에 선택 값 `base`를 더하고 오타 질의에만 채운다. 확인: 오타 질의의 `base`가 `query_base`와 같고 나머지는 `None`인 테스트, 질의의 종류·글자·대상이 전과 같은 테스트 통과
- [x] 1.2 `metrics.py`에 정답 묶음 구하기를 순수 함수로 만든다. 확인: "오타 질의의 정답 묶음" 시나리오 중 같은 시리즈, 낱말이 없는 책, 저자에만 든 낱말 테스트 통과
- [x] 1.3 `metrics.py`에 오타 표의 줄(전체, 종류, 길이)과 놓친 오타 질의, 오타가 다른 서명에 든 질의 수를 만든다. 확인: "오타 표" 시나리오 5개 테스트 통과

## 2. 두 평가에 잇기

- [x] 2.1 `evals/catalog_search/__main__.py`가 문턱마다 종류별 표 아래에 오타 표를 내고 `typo-misses-*.json`을 쓴다. 확인: 표 글을 만드는 함수의 테스트 통과, `uv run python -m evals.catalog_search --help`가 돈다
- [x] 2.2 `evals/bench_eval/search.py`가 추천 가능한 책 전체의 서명으로 정답 묶음을 구하고 기관마다 오타 표와 `typo-misses-<코드>.json`을 낸다. 확인: "표본 밖의 책", "다른 기관의 책", "기관별 표", "LLM 없음", "놓친 오타 질의 파일" 시나리오 테스트 통과

## 3. 새 기준선

- [x] 3.1 `uv run python -m evals.bench_eval search`를 돌린다(약 4분, LLM 없음). 확인: 종료 코드 0, "남은 행 0", 종류별 표가 2026-12-11 실행과 같고(검색과 표본이 그대로), 오타 전체의 묶음 5위 안이 design.md의 시험 값과 같다. 다르면 이유를 찾아 적는다
- [x] 3.2 `uv run python -m evals.catalog_search`를 돌린다. 확인: 종료 코드 0, 오타 표가 나온다. 표본 파일이 없으면 건너뛰고 알린다
- [x] 3.3 두 README에 정답 묶음의 뜻, 오타 표 읽는 법(채점이 바뀐 것이고 검색은 그대로, 채움과 1위를 먼저 봄, 작은 차이는 읽지 않음), 새 기준선, 놓친 두 글자 질의의 모습을 적는다. `evals/bench_eval/README.md` "첫 실행"의 오타 설명도 고친다. 확인: 적은 숫자가 3.1·3.2의 `summary.md`와 같다

## 4. 전체 확인

- [x] 4.1 `git diff develop -- app/`가 비어 있다. `uv run python scripts/test_changed.py`, `uv run ruff check .`, `uv run ruff format --check .`, `openspec validate fix-typo-eval-scoring --strict` 통과. 시나리오마다 테스트가 있는지 맞춰 본다

## Workflow follow-up

- 사용자가 확인한 뒤 archive한다. 그때 `docs/roadmap.md`에 이 change의 상태와 새 기준선을 적고, 미룬 일 "서명·저자 찾기의 한두 글자 질의 개선"에 두 글자 오타 기준선과 근거 경로를 더한다. `CLAUDE.md` "현재 단계"를 고친다.
