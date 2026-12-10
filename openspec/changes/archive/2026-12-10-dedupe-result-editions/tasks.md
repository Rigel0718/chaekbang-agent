# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고, PR은 제목·본문 텍스트만 준다. DB 변경과 마이그레이션은 없다. 추천 실험이 부르는 순위 함수(`find_by_topic`, `find_similar`, `find_from_history`)의 결과는 바꾸지 않는다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다. 테스트 docstring에 요구사항 이름을 적는다. 사용자가 손으로 하는 단계는 명령을 줄이지 않고, 어느 창(내 PC의 WSL 터미널, 저장소 폴더 `/home/pollux/chaekbang-agent`, 브라우저)에서 하는지 함께 준다.

## 1. 같은 책 판정 모듈

- [x] 1.1 `app/library/recommendation/editions.py`를 만들고 `editions_of`를 지금 동작 그대로 옮긴다. `related.py`는 이 모듈에서 불러 쓴다. 확인: 기존 `tests/library/test_related_recommendation.py`, `test_related_books.py`가 통과한다(스펙 "기준 책과 다른 판본 제외" 그대로)
- [x] 1.2 `merge_editions`(결과 id에서 같은 책은 앞의 한 권만)를 쓰고 테스트한다. 서명만 같은 책, 지은이 키가 이어져 셋이 한 묶음이 되는 경우, 다른 기관의 판본을 넣는다. 확인: 새 테스트 `tests/library/test_editions.py` 통과

## 2. 제품 경로의 결과 합치기

- [x] 2.1 테스트를 먼저 쓴다. "제품 경로 결과의 판본 합치기"의 여섯 시나리오, 고친 "비슷한 책 API"의 "기본 설정과 같은 결과"·"판본을 합친 결과", 고친 "제품 경로의 주제로 찾기"의 여섯 시나리오다. 확인: 새 테스트가 실패하고, 실험 순위 시나리오 둘은 통과한다
- [x] 2.2 design 결정 2대로 `services/related.py`(`similar_for_book`, `related_for_session`)와 `services/topic.py`(`search_by_topic`의 순위, 키워드 순위로 내려가기, 둘러보기)에서 두 배를 받아 합친 뒤 자른다. 확인: 2.1 전부 통과, 기존 `test_related_books_api.py`, `test_related_tool.py`, `test_search_tool.py`, `test_catalog_api.py` 통과

## 3. 다른 판본 보이기 (뺌)

- [x] 3.1 판본 줄(카드 아래 "다른 판본 1권: 2007 · 대출 가능")과 책갈피(누르면 카드가 그 판본으로)를 차례로 만들어 브라우저에서 봤으나, 경우의 수가 많아 사용자 결정으로 뺐다. 책 값의 `other_editions`, 스키마 `EditionNote`·`BookFields`·`published_year`, `cards.py`·`curations.py`·`card.js`·CSS의 변경과 그 테스트를 되돌리고, delta `catalog/book-lookup`·`agent/librarian`·`platform/web-ui`를 지운다. `editions.py`의 `other_editions`도 지운다. 확인: `other_editions`가 코드·테스트에 없고 `openspec validate --strict` 통과

## 5. 문서와 전체 확인

- [x] 5.1 `app/library/README.md`(또는 추천 코드 규칙이 있는 README)에 판본 합치기는 제품 service에서 하고 실험 순위는 그대로라는 규칙을, `docs/roadmap.md` 미룬 일에 "다른 판본 보이기(판본 줄·책갈피를 해 보고 뺀 까닭), 대출 가능한 판본을 대표로, 한 답의 추천 카드끼리 판본 합치기, 실험 점수에 판본 합치기 반영"을 적는다. 확인: 바뀐 줄을 알린다
- [x] 5.2 전체 `uv run pytest`와 `uv run ruff check . && uv run ruff format --check .`, `openspec validate dedupe-result-editions --strict`가 통과한다. 확인: 통과 수를 알린다
- [x] 5.3 브라우저 확인("화면에서 보기"): 같은 책의 판본이 둘인 기관(데모 장서의 "채식주의자")에서 주제 검색과 [비슷한 책 찾기]를 한다. 사용자가 서버를 띄운다(내 PC의 WSL 터미널, 저장소 폴더):
  ```bash
  cd /home/pollux/chaekbang-agent && docker compose up -d db && uv run uvicorn app.main:app --reload
  ```
  확인: 카드가 한 장인지 결과를 알린다
- [x] 5.4 **멈춘다.** 한 일을 요약하고 커밋할지 묻는다. PR 제목·본문 텍스트를 준다(push와 gh는 쓰지 않는다)

## Workflow follow-up

- archive 때 `docs/roadmap.md`의 change 표에 이 change를 더하고 상태를 고친다. `CLAUDE.md` "현재 단계"를 고친다.
