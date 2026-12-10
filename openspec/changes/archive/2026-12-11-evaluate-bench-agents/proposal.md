# Proposal

## Why

지금 에이전트·검색 평가(`evals.catalog_search`, `evals.admin_agent`, `evals.conversation`, `evals.librarian`)는 가상 기관, YES24 표본 87권, 실험 장서 525권에서만 돈다. 실제 작은도서관 규모(수천 권, 어린이 책 비중, 같은 서명·같은 저자의 책이 많은 장서)에서 찾기·분석·추천 규칙이 지켜지는지는 모른다.

앞 change(`prepare-bench-eval-collections`, 2026-12-11)로 벤치용 DB(`chaekbang_bench`)의 일원1동 `11134717`(3,024권)과 글혜윰 `148075`(8,724권)이 서비스와 같은 상태(소개, 어린이 분류, 소개를 넣은 벡터, 가상 회원·대출)가 됐다. 이번 change는 이 두 기관으로 **라벨이 필요 없는 평가 셋**을 돌린다. 어울림 라벨이 필요한 추천 품질(Hit@5·nDCG@5)은 다음 change ③이다(2026-12-11 사용자 결정).

## What Changes

벤치용 DB에만 접속하고, 평가마다 한 트랜잭션 안에서 돌린 뒤 되돌린다. 제품 코드 경로(`app/`), 마이그레이션, 개발 DB, 테스트 DB의 데이터, VM은 바꾸지 않는다. 실행은 새 패키지 `evals/bench_eval/`에 둔다.

- **공통 틀**: 벤치용 이름 확인(`current_database()`), 되돌리는 세션, 평가 기관 찾기(장서 코드 → 기관 id), 기준일 고정(`evals/bench/data/members.json`의 기준일 2026-12-11, 기관 시간대 14:00), 실행 뒤 대화 기록·초안이 남지 않았는지 다시 세기.
- **검색 평가**(`search`, LLM 없음): `evals/catalog_search`의 질의 만들기·지표를 그대로 써서, 기관마다 씨앗 값으로 고른 표본 책의 질의(exact, spacing, prefix, word, author, 오타 셋, suggest, found, unrelated)를 돌린다. 기준선(지금 키워드 검색)도 같이 낸다.
- **운영 분석 평가**(`admin`, LLM 호출): `evals/admin_agent`의 실행기·채점을 그대로 써서, 가상 회원·대출에 대한 분석 질문(장서 수, 대출 중, 연체, 이번 달·지난달·작년 대출, 분야, 어린이 대출, 가장 많이 빌린 책, 연체한 사람)과 회원 집계 질문(휴면 회원 수, 이번 달 새 회원 수)을 묻는다. 정답 숫자는 평가 코드가 DB에서 직접 계산한다. 회원 집계 질문은 지금 tool로 답할 수 없어 "못 하는 분석"으로 채점하되, 개인정보라 일부러 답하지 않는 질문(연체한 사람)과 나눠 **필요한 기능**으로 표시하고 정답 참고값을 요약에 남긴다. 나중에 tool이나 설계를 바꿀 근거다.
- **대화 추천 규칙 검사**(`chat`, LLM 호출): `evals/librarian`의 대화 실행기와 규칙 검사(`checks.py`)를 그대로 써서 주제, 비슷한 책, 어린이 요청 대화를 돌린다. 채점은 규칙 위반(소장 도서만, 어린이 요청엔 어린이 도서만, 개인정보 묻기, 지어낸 서명·근거)과 말투, 어린이 판단만 본다. 어울림 라벨은 쓰지 않는다.
- **실행 전 미리 보기**: LLM을 부르는 두 평가는 `--dry-run`으로 기관별 턴 수를 먼저 세어, 호출 수와 비용을 알리고 승인받는다.
- **문서**: `evals/bench_eval/README.md`(명령, 결과), `.gitignore`에 결과 폴더.

**하지 않는 것**: 어울림 라벨과 Hit@5·nDCG@5(change ③). 창5동 `711318`(채우기 7,130권 남음). 큐레이션·구매 요청서 초안 평가(이번 질문 목록 밖). 회원 집계 tool 같은 제품 기능 추가(이번에는 필요한 기능으로 기록만 하고, `docs/backlog.md`에 후보로 적는다). 프롬프트·tool 고치기(결과를 보고 따로 정한다). 외부 도서 API 호출.

## Capabilities

### New Capabilities

- `platform/bench-agent-evals`: 벤치 평가 기관에서 돌리는 검색 평가, 운영 분석 평가, 대화 추천 규칙 검사의 데이터 범위·기준일·되돌림·질의와 시나리오·정답 계산·채점·결과 파일. 이번 change는 Claude가 delta 초안을 쓰고 사용자가 리뷰한다(2026-12-11 사용자 결정).

### Modified Capabilities

없음. 기존 평가(`platform/admin-agent-evals`, `platform/conversation-recommendation-evals`)와 벤치 장서(`platform/bench-collection`)의 요구사항은 바뀌지 않는다.

## Impact

- 새 파일: `evals/bench_eval/`(`__init__.py`, `__main__.py`, `common.py`, `search.py`, `admin.py`, `answers.py`, `chat.py`, `catalog.py`, `README.md`, `CLAUDE.md`), `tests/evals/test_bench_eval_common.py`, `test_bench_eval_search.py`, `test_bench_eval_admin.py`, `test_bench_eval_chat.py`
- 고치는 파일: `.gitignore`·`.dockerignore`(`evals/bench_eval/data/`), `evals/catalog_search/__main__.py`(밑줄 함수 이름만 공개), `CLAUDE.md`의 자주 쓰는 명령, `docs/roadmap.md`(archive 때)
- 기존 평가 모듈은 import만 한다. 함수 이름을 밖에서 쓰기 좋게 바꿔야 하면(예: `_outcomes`) 동작을 바꾸지 않는 리팩터링으로 한정하고 기존 테스트가 그대로 통과해야 한다
- **LLM 호출**(실행 전에 수와 비용을 알리고 승인): 운영 분석 약 26턴, 대화 규칙 검사 약 40턴(두 기관 합). 검색 평가는 호출 없음
- **임베딩 서버**: 대화 규칙 검사에서 질의 인코딩에 필요하다(문서 벡터는 벤치에 이미 있다). 검색·운영 분석 평가는 쓰지 않는다
- 외부 도서 API(YES24·카카오·정보나루) 호출 없음. 벤치용 DB에는 실행이 끝나면 아무 행도 남지 않는다
