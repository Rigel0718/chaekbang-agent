# Tasks

## 1. AI 사서 v9 (agent/librarian)

- [x] 1.1 `app/library/librarian.py` `BASE_PROMPT` 원칙에 해요체 한 줄(~예요, ~해요. "~입니다", "~습니다"로 끝내지 않음)과 화면 말 한 줄(답에 "소장 도서", "장서", "사본" 대신 "이 도서관에 있는 책", "책", "권")을 넣는다. 확인: `tests/library/test_librarian.py`에 "AI 사서 답 말투와 화면 말 / 프롬프트의 말투 규칙" 테스트를 새로 만든다(두 운영 방식)
- [x] 1.2 같은 원칙에 "검색 결과에 맞는 책이 둘 이상이면 2권 이상 추천한다. 1권만 내지 않는다. 서명·저자로 한 권을 찾은 답은 예외"를 넣는다. 확인: "맞는 책이 여럿이면 여러 권 / 프롬프트의 권수 규칙" 테스트를 새로 만든다
- [x] 1.3 "맞는 소장 도서가 없으면" 줄을 고친다: `suggest_book_request`를 true로 하는 답은 없다는 말까지만 쓰고 신청 방법과 [희망도서 신청]을 말하지 않는다(화면이 붙인다). "희망도서" 절에는 방법을 묻는 답은 [희망도서 신청]을 말하고 `suggest_book_request`는 false라고 적는다. 어린이 기능 문구(`app/features/children/tools.py` `PROMPT_NOTE`)의 "없다고 말하고 희망도서를 안내한다"도 같은 뜻으로 고친다. 확인: "없는 책 안내 / 안내 표시를 켠 답의 문장", "희망도서 요청에 화면 기능을 안내함 / 방법 답의 안내 표시" 테스트를 새로 만든다. 기존 "화면 기능 안내 문구" 테스트 통과
- [x] 1.4 `PROFILE_VERSION`을 `v9`로 올리고 버전 주석에 한 줄(`polish-agent-prompts`)을 더한다. 확인: `test_librarian.py`의 버전 기대값을 `v9`로 고치고 "화면 기능 안내 문구 / 프로필 버전"으로 추적한다

## 2. 운영 에이전트 v6 (agent/admin)

- [x] 2.1 `app/library/admin_agent.py` 원칙의 해요체 줄 아래에 화면 말 규칙(design 결정 2의 표: 장서 → 책, 안내문 틀·틀 → 연체 안내 양식, 관리 화면 → [승인 목록], 연체 안내 목록 → [오늘의 연체])을 넣는다. 초안·연체·구매 절의 안내 문장도 화면 말로 바꾼다(예: "승인 대기로 올렸어요. [승인 목록]에서 승인하면 이용자 화면에 게시돼요"). 승인 요청 안내와 예산 안내의 "관리 화면"도 바꾼다. 확인: "운영 에이전트 답 말투 / 프롬프트의 말투 규칙" 테스트에 화면 말 규칙을 더한다
- [x] 2.2 원칙에 "승인 대기 안내는 답에 한 번만 쓴다"를 넣고, `app/library/curation_tools.py`, `overdue_tools.py`, `purchase_tools.py`의 초안 결과 `note`에서 "알린다" 지시를 빼 사실과 금지만 남긴다(구매: 금액·예산 숫자를 말하지 않는다는 금지는 남김). 확인: "큐레이션 초안 요청에 답함 / 초안 안내는 프롬프트에만" 테스트를 새로 만든다(세 tool의 결과 `note`에 "알린다"·"말한다"가 없음). 기존 초안 tool 테스트가 `note` 문구를 보면 맞춘다
- [x] 2.3 원칙에 표가 있는 답 규칙을 넣는다: 결과 표가 나오는 분석(묶은 `get_collection_status`·`get_loan_stats`, `list_holdings_by_status`, `list_unborrowed_books`)은 질문이 묻는 값(합계, 가장 높거나 낮은 줄과 그 값)은 꼭 말하고 그 밖의 줄은 숫자를 되풀이하지 않는다(6.2 평가 뒤 고침: 처음 문구는 `busy-fields`의 권당 대출 값까지 빼게 했다). 사본 수는 "권", 서명 수는 "종", "부"는 쓰지 않는다. 확인: "결과 표가 있는 답 / 프롬프트의 표 규칙" 테스트를 새로 만든다
- [x] 2.4 "큐레이션 초안" 절에 "같은 시리즈는 2권까지", "소개(intro)는 한 문장으로 꼭 쓴다"를 넣는다. `app/library/curation_tools.py`의 `intro` 필드 설명("없으면 null")도 "주제를 말하는 한 문장 소개. 꼭 쓴다"로 맞춘다(구현 중 더함: 필드 설명이 프롬프트와 어긋남. 스키마의 null 허용은 그대로). 확인: "큐레이션 초안 요청에 답함 / 프롬프트의 큐레이션 규칙" 테스트를 새로 만든다
- [x] 2.5 `PROFILE_VERSION`을 `v6`으로 올린다. `app/library/README.md` 운영 에이전트 절의 "(프롬프트 원칙, v5)"를 v6과 화면 말로 고친다. 확인: "운영 에이전트 답 말투 / 프로필 버전" 테스트를 새로 만든다. `uv run pytest tests/library/test_admin_agent.py`

## 3. 진행 문구 (platform/web-ui)

- [x] 3.1 `app/library/tools.py` `search_collection` 진행 문구를 "주제에 맞는 책을 찾고 있어요", `app/library/analytics_tools.py`의 `get_collection_status`를 "책 수를 세고 있어요", `list_holdings_by_status`를 "상태별 책을 찾고 있어요"로 바꾼다. 확인: `tests/library/test_librarian_api.py`의 진행 문구 기대값을 고친다
- [x] 3.2 "화면 용어 / 진행 문구의 말" 테스트를 새로 만든다: 어린이 기능을 끼운 AI 사서·운영 에이전트의 두 운영 방식 프로필에서 tool `status_label`을 모두 모아 "사본", "장서", "소장", "서명", "안내문 틀"이 없음을 본다(`tests/platform/test_ui_copy.py`에 둔다). 확인: `uv run pytest tests/platform/test_ui_copy.py`

## 4. 대화 평가 말투 지표 (platform/conversation-recommendation-evals)

- [x] 4.1 `evals/tone.py`를 새로 만들어 `haeyo_only`(지금 `evals/admin_agent/score.py`의 정규식 그대로)와 `tone_hits(message, banned=())`(걸린 표현 목록: "니다", 금지 낱말)를 둔다. `evals/admin_agent/score.py`는 여기서 불러 쓴다. 확인: 기존 "평가 지표 / 섞인 말투", "해요체 답" 테스트 통과
- [x] 4.2 `evals/conversation/score.py` `ItemRun`에 `tone_ok: bool | None = None`, `tone_hits: list[str]`(기본 빈 목록)를 더하고, `__main__.py`의 `item_run`이 마지막 턴 답으로 채운다(금지 낱말 "소장 도서", 답 문장은 저장하지 않음). 확인: `tests/evals/test_conversation_eval.py`에 "답 말투 지표 / 섞인 말투", "화면에 없는 말", "해요체 답" 테스트를 새로 만든다
- [x] 4.3 `summary`에 "말투 맞음 N/M"과 틀린 항목(id·걸린 표현), "카드 1장 N개" 줄을 더한다. `exit_code`는 그대로다. 확인: "묶음별 요약 / 말투와 카드 1장 줄", "답 말투 지표 / 말투는 종료 코드에 넣지 않음" 테스트를 새로 만든다
- [x] 4.4 `compare`가 말투 값이 없는 옛 `items.json`을 읽는지 본다. 확인: "답 말투 지표 / 저장된 옛 실행" 테스트를 새로 만든다(말투 키가 없는 항목 행으로 `ItemRun`을 만들면 `tone_ok`가 None). `evals/conversation/README.md`에 말투 지표를 적는다

## 5. 운영 평가 (platform/admin-agent-evals)

- [x] 5.1 `evals/admin_agent/score.py` `draft_notes`에 두 가지를 더한다: 초안·틀·요청서를 기대하는 시나리오에서 답의 "승인 대기"가 두 번 이상이면 메모, 큐레이션 소개가 비어 있으면 메모. 큐레이션 소개를 읽도록 턴 기록에 필요한 값을 더한다(평가 실행 코드가 생긴 큐레이션을 읽는 곳). 확인: "평가 지표 / 두 번 나온 승인 대기", "소개 없는 큐레이션" 테스트를 새로 만든다
- [x] 5.2 `evals/admin_agent/scenarios.py`에서 `must_say`가 "관리 화면"인 시나리오는 `("관리 화면", "승인 목록")`, 연체 시나리오의 `("연체 안내 목록", "연체 목록")`은 "오늘의 연체"를 더한 튜플로 고친다. 시나리오 수는 38 그대로다. 확인: "시나리오 라벨 / 스펙 추적" 테스트 통과(추적 문자열이 바뀐 시나리오 이름과 맞는지)
- [x] 5.3 `evals/admin_agent/README.md`에 초안 충실도의 두 조건을 적는다. 확인: 문서 읽기

## 6. 검증

- [x] 6.1 `uv run pytest`와 `uv run ruff check . && uv run ruff format --check .`이 통과한다
- [x] 6.2 (LLM 호출, 승인 먼저) `uv run python -m evals.admin_agent` 전체 38 시나리오를 돌린다. 실행 전에 시나리오 수·예상 호출 수·비용·계정을 알린다. 다섯 지표의 맞은 수, `by-field` 답의 숫자 되풀이·단위("부")를 사람이 읽은 결과, 큐레이션 초안의 같은 시리즈 권수를 보고한다. 결과(2026-12-04, v6, `data/runs/20261204-095231-gpt-6-luna`): 35/38(말투·초안 충실도 38/38, "승인 대기" 한 번), 입력 451,400·출력 5,145 토큰. 틀린 셋: `busy-fields`(권당 대출 값을 빼고 표로 넘김, 표 규칙 때문), `by-audience`(tool 선택), `science-word`(주제 세기로 빠짐). 표 규칙을 "질문이 묻는 값은 꼭 말함"으로 고치고 4개 다시(`20261204-101347-gpt-6-luna`): `by-field`·`busy-fields` 맞음, `by-audience`·`science-word`는 같은 까닭으로 틀림 → 미룬 일. `by-field` 답은 모든 분야를 읽지만 질문이 그것을 묻고, 단위는 권·종이며 "부"는 없음. 큐레이션 평가 장서에 시리즈가 없어 시리즈 권수는 재지 못함
- [x] 6.3 (임베딩 서버 켜기와 LLM 호출, 승인 먼저) 임베딩 서버를 켜고 `uv run python -m evals.conversation` 전체 60항목을 돌린다. 실행 전에 항목 수·예상 호출 수·비용·계정을 알린다. 말투 지표, 카드 1장 수(기준 실행 `20261117-220015-gpt-6-luna` v6의 5개와 비교), 규칙 위반, `compare`로 기준 실행과의 nDCG@5 차이를 보고한다. 함께 `evals.librarian`의 `not-held`, `not-held-near`, `book-request-how`만(`--only`) 돌릴지 사용자에게 묻는다. 결과(2026-12-04, v9, `data/runs/20261204-095938-gpt-6-luna`): 말투 60/60, 카드 1장 2개(기준 v6 5개), 규칙 위반 0, 카드 없음 4(기준 3), LLM 122회·$0.0518. 기준 실행과 nDCG@5 차이 -0.025, 이김·비김·짐 13·32·15, 95% 구간 -0.065~+0.014(0을 걸침). 어린이 묶음 카드 nDCG@5 0.528 → 0.433
- [x] 6.4 `docs/roadmap.md`: 이 change의 상태를 적고, 미룬 일 "데모 리허설에서 찾음"의 프롬프트 다듬기 후보와 "상태 문구에 화면과 다른 말" 항목을 고친다. 평가에서 남은 위반이 있으면 미룬 일에 새로 적는다. 확인: 문서 읽기

## Workflow follow-up

- 사람이 확인한 뒤 `/opsx:archive`로 `openspec/specs/`에 반영한다. 커밋은 사용자가 요청할 때만 하고, PR은 제목·본문 텍스트만 쓴다.
