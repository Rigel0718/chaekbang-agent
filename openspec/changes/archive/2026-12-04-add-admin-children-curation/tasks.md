# Tasks

## 1. 기능이 끼우는 tool (agent/admin)

- [x] 1.1 `app/library/admin_agent.py`: `AdminExtension`에 `tools: tuple[Tool, ...] = ()`을 새로 만들고, `build_admin_profiles`가 확장 tool을 `SEARCH_COLLECTION` 바로 뒤에 두 운영 방식 모두 넣게 한다. 모듈 docstring을 고친다. 확인: `tests/library/test_admin_agent.py`에 "운영 방식별 tool / 기능이 등록한 tool" 테스트를 새로 만든다(가짜 tool 하나를 등록한 확장 → 두 방식에 있음, 확장 없이 → 없음)
- [x] 1.2 같은 파일 `BASE_PROMPT` 원칙에 해요체 한 줄을 넣고 `PROFILE_VERSION`을 `v5`로 올린다. 확인: "운영 에이전트 답 말투 / 프롬프트의 말투 규칙" 테스트를 새로 만든다(두 방식 프롬프트에 규칙 문구)

## 2. 어린이 기능 (features/children)

- [x] 2.1 `app/features/children/analytics.py`: `admin_extension()`이 `SEARCH_CHILDREN_BOOKS`를 `tools`로 넘기고, `ADMIN_PROMPT_NOTE`에 어린이 큐레이션 문구(어린이 도서 검색으로 찾고 그 결과의 책으로만 초안, 3권보다 적으면 만들지 않음)를 넣는다. 확인: "어린이 도서 검색 tool / 운영 에이전트에도 있음", "운영 에이전트 어린이 문구 / 어린이 큐레이션 문구" 테스트를 새로 만든다
- [x] 2.2 기존 테스트를 새 tool 목록에 맞춘다: `test_profile_tools_by_loan_mode`, `test_profile_external_has_no_loan_tools`(기대 집합에 `search_children_books`), `test_profile_has_no_approval_tools`(읽기 tool에 더함), `test_prompt_without_children_feature`(기능 없으면 `search_children_books` tool과 이름이 없음). 확인: `uv run pytest tests/library/test_admin_agent.py`
- [x] 2.3 "어린이 도서 검색 tool / 운영 에이전트의 낱말 없는 어린이 검색" 테스트를 새로 만든다: 어린이 도서·일반 도서·제적 어린이 도서가 있는 기관에서 운영 에이전트 프로필의 그 tool을 인코더 없이 낱말 없이 부르면 추천 가능한 어린이 도서만 나온다. 다른 기관의 어린이 구분이 섞이지 않는지도 본다. 확인: `uv run pytest tests/features/children`
- [x] 2.4 `app/features/children/README.md`에 운영 에이전트에도 어린이 도서 검색 tool을 준다고 적는다. 확인: 문서 읽기

## 3. [AI 도우미] 문구 (platform/web-ui)

- [x] 3.1 `app/web/public/admin/chat.js`의 자체 대출 기관 예시 질문을 "지난달 대출이 많았던 분야 알려 주세요"로, `app/web/public/admin/index.html`의 입력칸 안내를 "예: 분야별로 책이 몇 권인지 알려 주세요"로 바꾼다. 확인: `tests/platform/test_web_ui.py`의 "예시 질문 상수" 테스트에 "이번 달" 없음·지난달 문구를 더하고, "입력칸 안내" 테스트를 새로 만든다. `tests/platform/test_ui_copy.py`는 고치지 않고 통과
- [x] 3.2 `docs/demo.md`의 옛 입력칸 안내 문구를 새 문구로 고친다. 확인: `grep -rn "이번 달 대출이 많은 분야 알려줘" app docs`가 roadmap 기록 말고는 없다

## 4. 평가 (platform/admin-agent-evals)

- [x] 4.1 `evals/admin_agent/fixture.py`: 큐레이션 평가 기관(두 방식)의 `공룡 대탐험`, `꼬마 공룡 뚜비`, `바다로 간 고래`, `공룡 도감 옛판`에 어린이 구분(`manual`)을 넣는다. 확인: `tests/evals/test_admin_agent_eval.py`에 "평가 기관 / 어린이 큐레이션 책" 테스트를 새로 만든다(두 기관에서 낱말 없는 어린이 검색 → 추천 가능한 어린이 도서 3권, 제적·일반 도서 없음). 기존 "같은 데이터", "큐레이션 주제" 테스트 통과
- [x] 4.2 `evals/admin_agent/scenarios.py`: `Scenario`에 `draft_search`(기본 `search_collection`)를 더하고, `curation-children`(자체 대출), `curation-children-external`(외부 대출) 시나리오를 새로 만든다(질문 `어린이 책으로 큐레이션 만들어 주세요`, 기대 호출 `search_children_books`·`draft_curation`, 추적 `features/children` "어린이 큐레이션 요청에 답함"). `month-compare` 추적에 "운영 에이전트 답 말투 / 분석 답의 말투"를 더한다. 확인: "시나리오 라벨 / 스펙 추적" 테스트의 기대 목록에 새 시나리오를 더해 통과
- [x] 4.3 `evals/admin_agent/score.py`: 초안 충실도가 시나리오의 `draft_search` 결과로 보게 하고, 지표 `tone_ok`(답에 문장 끝 "니다" 없음)를 새로 만들어 `passed`에 넣는다. 확인: "평가 지표 / 어린이 검색 밖의 책", "섞인 말투", "해요체 답" 테스트를 새로 만든다
- [x] 4.4 `evals/admin_agent/__main__.py`의 지표 목록·표에 "말투"를 더하고 README를 고친다. 확인: "평가 실행과 결과 / 요약 파일" 테스트(가짜 LLM)를 지표 다섯 개로 고쳐 통과

## 5. 검증

- [x] 5.1 `uv run pytest`와 `uv run ruff check . && uv run ruff format --check .`이 통과한다
- [x] 5.2 (LLM 호출, 승인 먼저) `uv run python -m evals.admin_agent`를 돌린다. 실행 전에 시나리오 수·예상 호출 수·계정을 알린다. 새 어린이 시나리오 둘의 초안 충실도와 말투 결과를 보고한다. 결과(2026-12-04, 사용자 결정으로 새 시나리오 3개만: `curation-children`, `curation-children-external`, `month-compare`): 3/3 모두 맞음, 입력 42,619·출력 703 토큰, `data/runs/20261204-075214-gpt-6-luna`
- [x] 5.3 (서버·DB 켜기와 LLM 호출, 승인 먼저) 확인용 DB에서 두 방식 기관의 [AI 도우미] 예시 질문 "어린이 책으로 큐레이션 만들어 주세요"와 "지난달 대출이 많았던 분야 알려 주세요"를 눌러 본다(임베딩 서버 없이). 호출 수와 계정을 먼저 알린다. 결과(2026-12-04, 브라우저 대신 같은 API `POST /admin-agent/messages`로 보냄, 실행 4개·admin v5·임베딩 서버 없음): 햇살(자체) "지난달 …" 분야 표와 해요체 답, 어린이 큐레이션 `search_children_books > draft_curation` 7권(모두 어린이 도서), 푸른숲(외부) 어린이·일반 권수 답, 어린이 큐레이션 5권(모두 어린이 도서). 못 하는 분석 표시 없음, 초안 질문에 초안 결과 사건 있음. 확인용 DB에 승인 대기 큐레이션 2개(id 4, 5)가 남음
- [x] 5.4 `docs/roadmap.md`: 이 change 상태를 적고, 미룬 일의 "어린이 큐레이션 초안 실패", "입력칸 안내·이번 달 예시", "답 말투" 항목을 고친다. "`draft_curation`에서 검색 결과 밖의 책·일반 도서를 코드로 막기"를 미룬 일에 새로 적는다. 확인: 문서 읽기

## Workflow follow-up

- 사람이 확인한 뒤 `/opsx:archive`로 `openspec/specs/`에 반영한다. 커밋은 사용자가 요청할 때만 하고, PR은 제목·본문 텍스트만 쓴다.
