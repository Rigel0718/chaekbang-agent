# Proposal

## Why

대출 기록이 없는 도서관에서 이용자가 "아무거나 추천해 줘"라고 하면 추천 코드가 빈 결과를 낸다. 고르는 근거가 대화에서 본 책과 우리 도서관 인기(최근 180일 대출)뿐이라, 새로 문을 연 도서관은 둘 다 없다. 도서관 정보나루의 전국 인기대출도서 순위를 저장해 두고, 그 도서관이 가진 책만 골라 채운다.

실제로 겹치는지 먼저 셌다(2026-12-17, 정보나루 7회 호출). 2,000위까지면 작은도서관 규모의 벤치용 도서관 28곳의 가운데 값이 일반 책 210권, 어린이 책 327권이다. 10권도 안 되는 곳은 영어책 도서관 한 곳이다(design D1).

## What Changes

- 전국 인기 순위 두 벌(전체, 어린이)을 운영자 층의 새 테이블에 저장한다. 값은 묶음, 순위, ISBN, 대출 수, 받은 날짜뿐이다(마이그레이션 1개)
- 운영자 현황판에 [최신 인기 도서로 갱신] 버튼을 둔다(2026-12-17 사용자 요청으로 더함). 받은 날짜를 함께 보이고, 30일이 넘으면 갱신할 때라고 알린다. 매달 초를 기억해 명령을 치지 않아도 된다. 읽기 전용이던 현황판에 처음 생기는 쓰기이고, 이것 하나만 둔다
- 같은 일을 하는 갱신 스크립트도 둔다. 갱신 한 번에 정보나루를 2회 부르고, 하나라도 실패하면 전 순위를 그대로 둔다. 기관 API에는 실행 경로가 없다
- "아무거나"가 대화의 책과 우리 도서관 인기로 모자라면 저장된 전국 인기 중 그 도서관이 가진 책으로 채운다. [어린이 책] 토글이 켜지면 어린이 순위에서 어린이 책만, 꺼지면 전체 순위에서 일반 책만 낸다
- 전국 인기로 채울 때 같은 책의 여러 권은 한 권만 낸다. 어린이 순위는 앞쪽이 흔한남매 시리즈라, 그대로 두면 다섯 권이 모두 같은 시리즈가 된다(design D6)
- 전국 인기로 고른 책이 카드로 나오면 카드 아래에 출처(국립중앙도서관 도서관 정보나루)와 기준 월을 한 줄로 보인다

바꾸지 않는 것: AI 사서 프롬프트와 추천 권수 규칙(v12), 주제 검색, 비슷한 책, 우리 도서관 인기의 순서. 함께 대출 테이블, 구매 요청서의 전국 인기 근거, 지역별 인기, 개인화는 하지 않는다.

## Capabilities

### New Capabilities

- `catalog/national-popular-loans`: 정보나루 전국 인기 순위의 저장, 운영자 갱신, 실패할 때 전 순위 지키기, 순위표를 내보내지 않는 규칙

### Modified Capabilities

- `catalog/related-recommendation`: 제품 경로가 저장된 전국 인기로 채우고, 채울 때 같은 책의 여러 권은 한 권만 낸다
- `features/children`: 어린이 범위가 어린이 순위를 고른다
- `agent/librarian`: 관련 책 tool의 빈 결과 조건이 바뀌고, 답이 전국 인기 출처를 담는다
- `platform/package-layers`: 책 범위를 등록할 때 인기 순위 묶음의 이름도 줄 수 있다
- `platform/operator-dashboard`: 서지 현황에 전국 인기 순위의 권수와 받은 날짜, 갱신을 시작하는 경로 하나
- `platform/web-ui`: 전국 인기 출처 한 줄, 운영자 현황판의 갱신 버튼
- `platform/database-schema`: 테이블 34개에서 35개로, 기관 공통 테이블에 하나 더함

## Impact

- 운영자 층: `app/central/models.py`, 새 `app/central/popular_loans.py`, `app/central/external/data4library/`(이 호출만 시간 제한을 늘림), 새 `scripts/refresh_popular_books.py`
- 기관 공통: `app/library/services/related.py`, `app/library/recommendation/related.py`·`editions.py`, `app/library/hooks.py`, `app/library/book_scope.py`, `app/library/tools.py`, `app/library/services/chat.py`, `app/library/schemas/librarian.py`
- 기관 개별: `app/features/children/scope.py`·`tools.py`
- 운영자 현황판: `app/operator/api.py`, `schemas.py`, `services/`
- 화면: `app/web/public/librarian/chat.js`, `app/web/public/operator/`, `app/web/public/shared/api.js`
- DB: 새 테이블 하나. 기존 행은 바뀌지 않는다. 벤치용 DB도 마이그레이션을 올려야 벤치 대화 평가가 돈다
- 외부 호출: 갱신 한 번에 정보나루 2회. 버튼은 하루에 한 번만 성공한다. 이용자 요청 중에는 부르지 않는다
- 배포: VM에서 배포 뒤 갱신을 한 번 돌려야 효과가 난다. 그 전에는 지금과 같다
- LLM 호출: 평가 6턴과 화면 확인 2턴, 합쳐서 약 $0.01. 승인받은 뒤에만 돌린다
