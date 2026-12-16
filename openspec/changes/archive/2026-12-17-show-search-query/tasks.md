# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 찾는 책과 순서, 마이그레이션, 프롬프트 변경은 없다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다. 테스트 docstring에 요구사항 이름을 적는다.

## 0. 준비

- [x] 0.1 `develop`에서 브랜치 `show-search-query`를 만들고 issue 제목·본문을 텍스트로 준다(`gh`가 없어 사용자가 올린다)

## 1. 비슷한 말 (서버)

- [x] 1.1 `tests/library/test_book_lookup.py`와 `test_catalog_api.py`에 "비슷한 말"과 "검색 API"의 새 시나리오 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 1.2 design D1·D2대로 `lookup.py`, `schemas/catalog.py`, `api/catalog.py`를 고친다. 확인: 1.1과 기존 찾기·속도 테스트 통과

## 2. 검색어 표시 (화면)

- [x] 2.1 `tests/platform/test_web_ui.py`에 "검색어와 비슷한 말 표시" 테스트를 쓰고, 제목이 생겨 달라지는 "두 단계 결과"·"기다림 표시" 테스트를 고친다. 확인: 새 테스트가 실패한다
- [x] 2.2 design D3~D5대로 `chat.js`와 `librarian.css`를 고친다. 확인: 2.1과 `tests/platform/test_ui_copy.py` 통과
- [x] 2.3 `app/library/README.md`, `app/web/README.md`, `docs/demo.md`의 찾기 설명을 고친다

## 3. 전체 확인

- [x] 3.1 `scripts/test_changed.py`, `uv run ruff check .`, `uv run ruff format --check .`, `openspec validate show-search-query --strict`와 로컬 표본 테스트 `tests/samples`를 돌린다. 확인: 모두 통과하고 통과 수를 알린다
- [x] 3.2 `uv run python -m evals.catalog_search`(LLM 없음)를 고치기 전후로 돌린다. 확인: 점수가 같다
- [x] 3.3 브라우저로 정확한 서명, 오타, 저자 오타, 0권, "모두 찾기"를 확인한다(AI 사서 응답은 가로채 LLM을 부르지 않는다). 확인: 시나리오마다 결과를 알리고 화면 그림을 보인다
- [x] 3.4 **멈춘다.** 한 일을 요약하고 커밋할지 묻는다

## Workflow follow-up

- 사람이 확인한 뒤 archive하고, `docs/roadmap.md`의 상태와 `CLAUDE.md`의 "현재 단계"를 고친다.
