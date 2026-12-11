# Proposal

## Why

어른이 일반 주제를 물어도 어린이 책이 후보 자리를 차지한다. 어린이 책이 72%인 글혜윰에서 일반 주제 카드 nDCG@5가 0.451로 가장 낮고, 일반 요청 후보의 45%가 어린이 책이다(2026-12-11 저장된 실행). 일반 책 안에서만 찾으면 후보 앞 5권이 0.575에서 0.841로 오른다.

그러나 빼기만 하면 "공룡 책"처럼 일반 책이 거의 없는 주제에서 "없어요"가 된다(글혜윰: 낱말 `공룡`이 맞는 책 58권 중 일반 1권). 지금은 어떤 책을 찾는 중인지 화면에 보이지 않아 이용자가 고칠 수도 없다.

## What Changes

- **책 범위를 코드로 고정한다.** 어린이 토글이 꺼져 있으면 AI 사서의 주제 검색과 "아무거나"는 일반 책만, 켜져 있으면 어린이 책만 낸다. 꺼져 있을 때 일반 기준 책의 비슷한 책도 일반 책만 낸다(AI 사서와 카드의 [비슷한 책 찾기] 모두).
- **이용자 화면에 [어린이 책] 토글**을 입력칸 아래에 둔다. 새 대화와 시작 화면에서는 꺼져 있다.
  - 직접 켠 토글은 이용자가 끌 때까지 켜져 있다.
  - 문장에 어린이 표현이 있거나 AI 사서가 어린이 요청으로 판단하면 자동으로 켜지고, 어른이 읽을 책이라고 밝히면 자동으로 켜진 것만 꺼진다. 바뀌면 화면이 한 줄로 알린다.
- **[어린이 책에서 찾기] 버튼**: 꺼진 채 맞는 일반 책이 거의 없고 어린이 책은 있으면 답 아래에 보인다. 누르면 토글이 켜지고 같은 글을 다시 보낸다.
- 검색창의 "관련된 책"(주제로 찾기 API)도 토글을 따른다. 서명·저자 찾기와 자동완성은 그대로다.
- 어린이 표현에 "조카", "초딩", "꼬맹이"를 더한다.
- **BREAKING**(안쪽 API): `GET /catalog/topic`은 범위를 보내지 않으면 일반 책만 낸다. 부르는 곳은 이용자 화면뿐이다.
- 평가 실행기가 화면처럼 토글 상태를 턴마다 이어 가고, 벤치 대화 40턴을 다시 돌려 지난 실행과 비교한다(LLM 호출, 비용 승인 뒤).

하지 않는 것: 생년월일·어린이 회원 표시(회원 정보를 쓰지 않는다), 어린이 분류 고치기, 연령 나누기, 운영 에이전트와 큐레이션의 범위.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `features/children`: 책 범위(일반·어린이)와 토글을 켜고 끄는 규칙, 어린이 책 안내를 더한다. 어린이 요청 판단·유지·최종 검사가 대화 전체 문장 대신 토글을 따른다. 일반 기준 책의 비슷한 책은 일반 책만 낸다.
- `agent/librarian`: 대화 요청에 범위 두 칸, `scope` 사건, 답의 안내 칸을 더하고 검색·관련 책 tool이 범위를 따른다.
- `agent/runner`: 최종 검사도 실행 값을 읽는다.
- `catalog/topic-recommendation`: 주제로 찾기 API가 범위를 받는다.
- `catalog/related-recommendation`: 기능이 등록한 범위는 부르는 쪽이 범위를 넘기지 않았을 때만 건다.
- `platform/package-layers`: 기관 개별 기능이 책 범위를 등록하는 접점.
- `platform/web-ui`: 토글, 자동으로 바뀐 알림, [어린이 책에서 찾기], 요청에 싣는 값.
- `platform/bench-agent-evals`: 대화 평가가 토글 상태를 이어 가고, 범위 위반을 지표로 낸다.

## Impact

- 코드: `app/library/hooks.py`(책 범위 등록), `app/library/tools.py`, `app/library/services/{chat,topic,related}.py`, `app/library/{schemas,api}/librarian.py`, `app/library/api/catalog.py`, `app/agent/{profile,runner}.py`(검사에 실행 값), `app/features/children/`, `app/web/public/librarian/`, `app/web/public/shared/api.js`
- AI 사서 프롬프트 v10. tool 이름과 입력은 그대로다
- DB 마이그레이션 없음. 범위는 서버에 저장하지 않는다
- 평가: `evals/librarian`(시나리오와 실행기), `evals/conversation`, `evals/bench_eval`
- 문서: `CLAUDE.md` 원칙 4, `app/web/README.md`, `app/library/README.md`, `app/features/README.md`, `docs/recommendation.md`
