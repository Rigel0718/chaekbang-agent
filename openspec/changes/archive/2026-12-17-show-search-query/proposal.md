# Proposal

## Why

이용자 화면에서 `소년이 온다`를 치고 Enter를 누르면 무엇을 쳤는지는 나오지 않고 "이 책을 찾으시나요?"와 책 카드만 바로 나온다. 오타를 쳐도 비슷한 책이 말없이 나와, 내가 친 말이 맞게 들어갔는지, 무엇으로 찾은 결과인지 알 수 없다. 검색 엔진처럼 친 말을 그대로 보이고, 비슷한 말로 찾았으면 그 말을 알려 준다.

## What Changes

- Enter를 누르면 결과 맨 위에 친 말 그대로 **"'소년이 온다' 검색 결과"** 제목이 보인다. 찾기를 기다리는 동안에도 카드 뼈대 위에 보인다
- 오타 유사로만 찾았으면 제목 아래에 실제로 맞은 말을 한 줄로 알린다: 제목 "'소년이 온대' 검색 결과", 그 아래 **"비슷한 '소년이 온다'로 찾았어요."**
- 자동완성의 "모두 찾기" 결과에도 같은 줄이 나온다(제목은 이미 있다)
- `GET /catalog/search`의 항목에 `similar_text`(오타 유사로 맞은 책에서 질의와 가장 비슷한 서명·저자 부분, 아니면 null)를 더한다. LLM이 아니라 코드가 계산한다

바꾸지 않는 것: 찾는 책과 순서, "이 책을 찾으시나요?"와 위 단 2권, 관련된 책(주제 검색은 친 말 그대로), 0권이면 AI 사서 대화로 넘어가는 흐름(친 말이 말풍선으로 보인다), 자동완성 후보를 고른 때의 동작, 검색 기록을 남기지 않는 규칙.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `catalog/book-lookup`: "비슷한 말" 추가, "검색 API"의 찾기 결과 항목에 비슷한 말 추가
- `platform/web-ui`: "검색어와 비슷한 말 표시" 추가, "두 단계 결과"의 맨 위에 검색어 제목 추가

## Impact

- 서버: `app/library/recommendation/lookup.py`, `app/library/schemas/catalog.py`, `app/library/api/catalog.py`
- 화면: `app/web/public/librarian/chat.js`, `librarian.css`
- 테스트: `tests/library/test_book_lookup.py`, `tests/library/test_catalog_api.py`, `tests/platform/test_web_ui.py`
- 문서: `app/library/README.md`, `app/web/README.md`, `docs/demo.md`, archive 때 `docs/roadmap.md`
- DB, 프롬프트, AI 사서 tool, LLM 평가에는 영향이 없다
