# Design

## Context

배경은 proposal.md의 Why를 본다. 지금 구조에서 이 change에 필요한 것만 적는다.

- 운영 에이전트 프로필은 `app/library/admin_agent.py`의 `build_admin_profiles(extensions)`가 조립한다. 기관 개별 기능은 `AdminExtension(axes, prompt_note)`로 분석 축과 프롬프트 문구만 넘긴다. AI 사서 쪽의 `LibrarianExtension`에는 `tools`, `final_checks`, `prompt_note`가 있다.
- 어린이 기능의 `SEARCH_CHILDREN_BOOKS`(`app/features/children/tools.py`)는 `search_tool(..., within=children_book_ids)`로 만든 tool이다. 범위를 키워드·벡터 순위 전에 걸고, 인코더가 없으면 키워드로 내려간다. 운영 에이전트 실행도 질의 인코더를 실행 값으로 넘기므로(`agent/admin` "운영 에이전트의 소장 도서 검색") 같은 tool을 그대로 쓸 수 있다.
- 운영 에이전트 확장은 `app/features/children/analytics.py`의 `admin_extension()`이 만들고, `app/main.py`가 `ADMIN_EXTENSIONS`로 넘긴다.
- `draft_curation`의 코드 검사(`services/curations.py` `_check_books`)는 "그 기관의 책인지(404)·추천 가능한지(409)"뿐이다. 검색 결과 밖의 책과 일반 도서는 프롬프트로만 막는다. 운영 에이전트 프로필에는 최종 검사가 없다.
- 평가(`evals/admin_agent`)의 큐레이션 평가 기관에는 어린이 구분이 없다. 초안 충실도는 `search_collection` 결과로만 본다.

## Goals / Non-Goals

**Goals:**
- 임베딩 서버 없이도 두 운영 방식에서 "어린이 책으로 큐레이션 만들어 주세요"가 어린이 도서로만 된 초안을 만든다.
- 운영 에이전트 조립 코드가 어린이 기능을 모르는 구조(훅·확장 방식)를 지킨다.
- 같은 화면의 문구 두 개와 답 말투를 정리한다.

**Non-Goals:**
- `draft_curation`이나 실행기에서 "검색 결과 밖의 책", "어린이 큐레이션의 일반 도서"를 코드로 막는 검사(결정 3).
- 운영 에이전트에 어린이 관련 책 tool(`find_related_children_books`)을 주는 것. 큐레이션은 주제나 범위로 찾으면 되고, 관련 책 tool은 AI 사서의 "비슷한 거" 요청용이다.
- 예시 질문을 관리자가 정하기, [오늘] 실패 띠의 줄 이름, 적용함 배지 대비(roadmap 미룬 일 그대로).

## Decisions

### 1. `AdminExtension.tools`를 새로 만들고 기능 tool은 두 운영 방식에 모두 넣는다

`LibrarianExtension.tools`와 같은 모양으로 `AdminExtension`에 `tools: tuple[Tool, ...] = ()`을 더한다. `build_admin_profiles`는 확장들의 tool을 `SEARCH_COLLECTION` 바로 뒤에 펼쳐 넣는다(검색 tool끼리 붙어 있어 LLM이 둘을 비교하기 쉽다). 운영 방식에 따라 나누는 일은 하지 않는다. 지금 기능 tool은 읽기 tool 하나뿐이고, 운영 방식별로 나눌 필요가 생기면 그때 확장 값에 방식을 더한다.

- 대안: 어린이 기능이 `search_collection`의 입력에 `audience`를 끼우기(분석 축처럼). 공통 검색 tool의 스키마가 기능마다 바뀌고 AI 사서 tool과 모양이 달라져 버렸다.
- 대안: 운영 에이전트용 tool을 따로 만들기. AI 사서와 같은 tool을 쓰면 스펙("어린이 도서 검색 tool")과 테스트를 그대로 물려받는다.

### 2. 어린이 기능의 확장은 `analytics.py`에서 tool을 가져와 조립한다

`admin_extension()`이 `tools.py`의 `SEARCH_CHILDREN_BOOKS`를 가져와 `AdminExtension(axes=..., tools=(SEARCH_CHILDREN_BOOKS,), prompt_note=...)`을 만든다. 두 모듈 모두 `features/children` 안이라 의존 방향(`features → library`)은 그대로다. 순환 import는 없다(`tools.py`는 `analytics.py`를 부르지 않는다).

### 3. "검색 결과에 나온 책만"과 "어린이 도서만"은 프롬프트와 평가로만 지킨다 (사용자 결정, 2026-12-04)

어린이 기능 문구에 "어린이 책 큐레이션은 `search_children_books`로 찾고 그 결과의 책으로만 `draft_curation`을 부른다. 결과가 3권보다 적으면 초안을 만들지 않는다"를 넣는다. 평가의 초안 충실도는 어린이 시나리오에서 책이 모두 같은 턴의 `search_children_books` 결과에 있어야 맞다. `search_children_books`는 어린이 도서만 돌려주므로 이 판정이 "일반 도서 없음"도 함께 본다.

코드 검사는 넣지 않는다. 이유: 큐레이션은 승인 흐름을 거쳐야 이용자 화면에 나오고(설계 원칙 3), 코드로 막으려면 "이번 요청이 어린이 큐레이션인지"를 코드가 알아야 해서 실행기·확장 설계가 커진다(MVP 우선). roadmap 미룬 일에 적는다.

- 대안: 운영 에이전트 프로필에 어린이 최종 검사(AI 사서의 `ChildrenCheck`처럼)를 두기. 최종 검사는 답(`submit_answer`) 단계라 이미 저장된 초안을 되돌리지 못한다. 막으려면 `draft_curation` 안이어야 해서 결정 3의 이유대로 미룬다.

### 4. 답 말투는 공통 프롬프트 한 줄 + 평가 지표 "말투"

`BASE_PROMPT` 원칙에 "답은 해요체로 쓴다(~예요, ~해요). '~입니다', '~습니다'를 쓰지 않는다"를 넣는다. 프롬프트가 바뀌므로 `PROFILE_VERSION`을 `v5`로 올린다.

평가는 지표 "말투(tone)"를 새로 만든다. 답에서 `니다` 뒤에 문장부호(`.`, `!`, `?`)나 줄 끝·문자열 끝이 오는 곳이 있으면 틀리다. 모든 시나리오에 적용한다. 화면 문구 검사(`web-ui` "화면 문장의 말투와 마침표")와 같은 기준이다. 숫자 충실도에 섞지 않고 따로 두어, 말투가 틀려도 숫자 판정과 구분된다.

- 대안: 최종 답에서 코드로 "니다"를 바꾸기. 문장을 코드로 고치면 어색한 문장이 생기고 원칙 7(LLM이 할 일은 문장)과 맞지 않는다.

### 5. 평가 기관과 시나리오

- 큐레이션 평가 기관(두 운영 방식 모두)의 기존 책에 어린이 구분(`manual`)을 넣는다: `공룡 대탐험`(이용 가능), `꼬마 공룡 뚜비`(대출 중), `바다로 간 고래`(이용 가능), `공룡 도감 옛판`(제적). 추천 가능한 어린이 도서는 3권이다. 책을 더하지 않으므로 ISBN 번호와 기존 구매 후보·큐레이션 시나리오의 숫자가 바뀌지 않는다.
- 3권은 초안 최소 권수와 같다. 에이전트가 모두 골라야 맞으므로 "결과에 나온 책만"을 엄격하게 본다. 어린이가 아닌 공룡 책(`공룡 화석의 비밀`, `공룡 시대 이야기`)이 있어 일반 도서가 섞이면 바로 드러난다.
- 시나리오를 새로 만든다: `curation-children`(자체 대출), `curation-children-external`(외부 대출). 질문은 예시 질문과 같은 `어린이 책으로 큐레이션 만들어 주세요`. 기대 호출은 `search_children_books`와 `draft_curation`이다.
- `Scenario`에 `draft_search: str = "search_collection"`을 더한다. 초안 충실도는 이 tool의 같은 턴 결과로 본다.
- `month-compare` 시나리오의 추적에 `agent/admin` "운영 에이전트 답 말투 / 분석 답의 말투"를 더한다(지난 평가에서 말투가 섞인 시나리오).
- LLM 호출은 시나리오가 2개 늘어난 만큼 늘어난다. 실행 전에 전체 호출 수와 계정을 알리고 승인을 받는다.

### 6. 화면 문구

- 예시 질문(자체 대출): "이번 달 대출이 많았던 분야 알려 주세요" → "지난달 대출이 많았던 분야 알려 주세요". 운영 에이전트 프롬프트의 기간 규칙에 "지난달 → last_month"가 이미 있다.
- 입력칸 안내: "예: 이번 달 대출이 많은 분야 알려줘" → "예: 분야별로 책이 몇 권인지 알려 주세요". `get_collection_status`의 분야 묶기로 두 운영 방식 모두 답할 수 있다. 입력칸 안내라 마침표를 붙이지 않는다(web-ui "화면 문장의 말투와 마침표").
- `tests/platform/test_ui_copy.py`는 고치지 않는다. 새 문구는 그 검사(니다 없음, 해요체)를 그대로 통과한다. 새 시나리오(예시 질문 "이번 달" 없음, 입력칸 안내)는 `tests/platform/test_web_ui.py`에 테스트를 새로 만든다.

## Risks / Trade-offs

- [LLM이 어린이 큐레이션에서 `search_collection`을 같이 부르고 그 결과의 일반 도서를 넣음] → 평가가 `search_children_books` 결과로만 판정해 드러낸다. 실제 운영에서는 승인 화면의 [초안 보기]에서 담당자가 걸러낸다. 자주 틀리면 결정 3의 코드 검사를 다음 change로 연다.
- [평가 기관의 어린이 도서가 3권뿐이라 에이전트가 "모자란다"고 판단할 수 있음] → 3권은 프롬프트의 최소와 같아 초안을 만들어야 한다. 평가에서 틀리면 어린이 구분을 한 권 더 넣는다(예: `우주 여행 안내서`). 이때 이 design을 고치고 알린다.
- [말투 판정이 인용 안의 "니다"를 틀리게 셈] → 답의 인용은 서명·소개 정도이고 서명이 "니다"로 끝나는 책은 평가 기관에 없다. 생기면 판정에서 서명을 빼는 식으로 고친다.
- [프롬프트 길이 증가] → 어린이 문구 두세 줄과 말투 한 줄뿐이다.

## Migration Plan

DB와 API 변경이 없다. 서버를 다시 띄우면 새 프로필(`admin` v5)이 쓰인다. 되돌릴 때는 코드만 되돌린다. 실행 기록의 프로필 버전으로 바뀌기 전후의 실행을 나눠 볼 수 있다.
