# Proposal

## Why

비슷한 책, 최근 기록, 주제로 찾기의 결과에 같은 책의 다른 판본이 따로 나온다. 데모 리허설(2026-12-04)에서 "채식주의자" ISBN 두 개가 비슷한 책 결과에 함께 나왔다. 몇 권 안 되는 결과 자리를 같은 책이 둘 차지해 추천 품질(이 프로젝트의 핵심 지표)이 떨어진다.

## What Changes

- **결과 합치기**: 제품 경로의 비슷한 책, 최근 기록 추천, 주제로 찾기는 같은 책의 판본이 여럿 오르면 순위가 가장 높은 한 권만 남기고, 빈 자리는 다음 순위의 책으로 채운다. 같은 책 판정은 기준 책의 판본을 뺄 때 쓰는 지금 규칙을 그대로 쓴다. 판본·묶음 표기를 지운 서명의 맞춤 값이 같고, 지은이가 한 명 이상 겹치면 같은 책이다.
  - 주제로 찾기 REST(`GET /catalog/topic`), 비슷한 책 REST(`GET /catalog/books/{id}/similar`), AI 사서의 소장 도서 검색 tool과 관련 책 tool이 모두 이 경로를 쓴다. tool 결과에서 합치므로 LLM이 한 결과에서 두 판본을 함께 고를 수 없다.
  - 추천 실험이 부르는 순위 함수(`find_by_topic`, `find_similar`, `find_from_history`)는 바꾸지 않는다. 확정된 기본값과 실험 점수는 그대로다.
- 서명·저자 찾기(`GET /catalog/search`, 찾은 책 카드)는 합치지 않는다. 이용자가 그 서명을 찾은 것이라 판본이 모두 보인다. 다른 판본이 보고 싶으면 서명으로 찾으면 된다.
- 비슷한 책과 최근 기록에서 기준 책의 판본을 빼는 지금 규칙은 그대로 둔다.
- 카드에 다른 판본을 보이는 일(판본 줄, 책갈피)은 이 change에서 하지 않는다. 판본 줄과 책갈피를 차례로 만들어 브라우저에서 봤으나, 판본마다 경우의 수(대출 상태, 서가, 담기·비슷한 책)가 많아 화면이 복잡해지고 그때마다 구현할 일이 늘어 뺐다(roadmap 미룬 일).

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `catalog/related-recommendation`: 제품 경로 결과의 판본 합치기(추가), 비슷한 책 API가 기본 설정 결과에서 판본을 합친 결과를 낸다(수정).
- `catalog/topic-recommendation`: 제품 경로의 주제로 찾기가 판본을 합친 앞 10권을 낸다(수정).

## Impact

- 코드: 같은 책 판정을 새 모듈 `app/library/recommendation/editions.py`로 옮긴다(`related.py`의 `editions_of`는 이 모듈을 쓴다). 결과 합치기는 `app/library/services/related.py`, `app/library/services/topic.py`에서 한다.
- API: 응답 필드는 그대로다. 같은 책의 판본이 겹치던 결과에서 한 권이 빠지고 다음 순위가 들어온다.
- 화면·DB·마이그레이션·LLM 프롬프트 변경 없음. 추천 실험과 평가의 순위 함수는 그대로다.
- 테스트: `tests/library/test_editions.py`, `tests/library/test_result_editions.py`.
