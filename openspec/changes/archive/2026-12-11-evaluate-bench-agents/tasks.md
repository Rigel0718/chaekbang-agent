# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 제품 코드 경로(`app/`)와 마이그레이션은 바꾸지 않는다. 벤치용 DB(`chaekbang_bench`)에만 접속하고 평가마다 되돌린다. 개발 DB, 테스트 DB의 데이터, VM은 건드리지 않는다(pytest는 테스트 DB를 늘 쓰던 대로 쓴다). LLM 호출은 `--dry-run`으로 턴 수를 세고 비용을 알려 승인받은 뒤에만 돈다. 외부 도서 API는 부르지 않는다. `evals/bench/data/` 폴더째 지우지 않는다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다.

## 0. 스펙 delta

- [x] 0.1 Claude가 `specs/platform/bench-agent-evals/spec.md` 초안을 쓴다(2026-12-11 사용자 결정: Claude 초안, 사용자 리뷰). 확인: `openspec validate evaluate-bench-agents --strict` 통과
- [x] 0.2 (사용자) delta와 design의 Open Questions(회원 유형 질문의 채점, 검색 표본 수)를 리뷰한다. 2026-12-11 리뷰: 회원 집계 질문은 못 하는 분석 + "필요한 기능" 표시(D6), 표본은 7.1에서 300 → 100으로 줄였다(D4). Claude가 고친 뒤 다시 `--strict`. 이 뒤의 테스트 이름은 확정된 시나리오 이름을 따른다

## 1. 준비

- [x] 1.1 벤치용 DB에서 두 기관의 기관 id, 기관 도서·추천 가능·어린이 도서 수, 회원·대출·대출 중·연체 수, 최근 대출일, 벡터 수와 모델 이름을 읽는다(읽기만). `members.json`의 기준일·씨앗 값과 맞는지 본다. 확인: 숫자를 알리고 앞 change의 결과와 다르면 멈춘다
- [x] 1.2 다시 쓰는 함수(design "다시 쓰는 것")의 인자를 확인한다. 밑줄 함수(`_outcomes`, `_table`)와 `fixed_clock`의 날짜 인자는 동작을 바꾸지 않는 리팩터링으로 연다. 확인: `uv run pytest tests/evals/test_catalog_search_eval.py tests/evals/test_admin_agent_eval.py` 통과

## 2. 공통 틀

- [x] 2.1 `tests/evals/test_bench_eval_common.py`: 요구사항 "벤치 평가 기관과 되돌림"(넷), "기준일 고정"(셋)의 시나리오 테스트. 테스트 DB에 벤치 이름 기관과 회원을 넣고 `allowed`에 테스트 DB 이름을 넘긴다(기존 벤치 테스트 방식). 확인: 실패한다
- [x] 2.2 `evals/bench_eval/common.py`, `__main__.py`(하위 명령 셋, `--library-code`, `--dry-run`), `.gitignore`에 `evals/bench_eval/data/`. 확인: 2.1 통과

## 3. 검색 평가

- [x] 3.1 `tests/evals/test_bench_eval_search.py`: "검색 평가 표본"(셋), "검색 평가 결과"(둘). 확인: 실패한다
- [x] 3.2 `evals/bench_eval/search.py`(design D4). 확인: 3.1 통과

## 4. 운영 분석 평가

- [x] 4.1 `tests/evals/test_bench_eval_admin.py`: "운영 분석 정답 계산"(셋), "운영 분석 시나리오와 채점"(셋), "필요한 기능 질문"(셋), "실행 미리 보기와 결과 파일"의 요약 머리말. 정답 계산은 운영 평가 기관 위에서 서비스·라벨과 비교한다. 채점은 가짜 턴 기록으로 본다(LLM 없음). 확인: 실패한다
- [x] 4.2 `evals/bench_eval/answers.py`(design D5), `evals/bench_eval/admin.py`(D6, 질문 13개, 정답·tool 불일치, 회원 값 absent, 필요한 기능 절과 참고값). 확인: 4.1 통과

## 5. 대화 추천 규칙 검사

- [x] 5.1 `tests/evals/test_bench_eval_chat.py`: "대화 추천 규칙 검사 세트"(둘), "대화 추천 규칙 채점"(넷), "실행 미리 보기와 결과 파일"의 미리 보기·임베딩 서버 없음. 규칙 위반은 가짜 턴 결과로 본다. 확인: 실패한다
- [x] 5.2 `evals/bench_eval/catalog.py`(D8), `evals/bench_eval/chat.py`(D7·D9, 기능 등록 `register_related_scope` 포함, 질의 벡터 캐시). 확인: 5.1 통과

## 6. 문서와 검사

- [x] 6.1 `evals/bench_eval/README.md`(명령, 기준일, 되돌림, 긴 트랜잭션 주의, 알려진 한계)와 `CLAUDE.md`(`@README.md`), 루트 `CLAUDE.md`의 자주 쓰는 명령에 세 명령
- [x] 6.2 `uv run pytest`, `uv run ruff check . && uv run ruff format --check .`, `openspec validate evaluate-bench-agents --strict`. 확인: 통과 수를 알린다. **멈춘다.** 7번의 순서와 누가 하는지를 알린다

## 7. 실제 실행

- [x] 7.1 `uv run python -m evals.bench_eval search`(LLM·외부 호출 없음). 확인: 기관별 표와 실행 시간을 알린다. 2026-12-11: 표본 100권(D4), 259초, 남은 행 0. 전체 장서는 돌리지 않는다
- [x] 7.2 `uv run python -m evals.bench_eval admin --dry-run`과 `chat --dry-run`. 확인: 기관별 턴 수, 기존 실행의 턴당 평균 토큰과 `LLM_PRICES`로 계산한 예상 비용을 알리고 **승인을 받는다**. 2026-12-11: admin 26턴·chat 40턴, 예상 각 $0.03~0.07, 사용자가 각각 승인
- [x] 7.3 승인받은 뒤 `uv run python -m evals.bench_eval admin`. 확인: 지표별 맞음 수, 정답·tool 불일치, 남은 행 0, 토큰 합. 2026-12-11: 모두 맞음 23/26(저장한 턴을 지금 규칙으로 다시 채점하면 25/26: 쉼표 든 서명 채점 버그 고침, by-audience 필터 경로를 대안으로 인정(사용자 결정)), 정답·tool 불일치 없음, 남은 행 0, 입력 300,590·출력 3,601 토큰(약 $0.03). 남은 틀림 둘: by-audience는 group_by 대신 어린이·일반 필터 두 번(숫자 맞음), 148075 휴면 회원은 제안 문장의 "90일"이 결과에 없는 숫자로 잡힘
- [x] 7.4 (사용자, 터미널) 임베딩 서버를 띄운다: `docker compose --profile embedding up -d embedder`. 그 뒤 승인받은 범위로 `uv run python -m evals.bench_eval chat`. 확인: 위반 수와 항목, 말투·어린이 판단 지표, 남은 행 0, 토큰 합. 2026-12-11: 위반 0/40, 말투 40/40, 어린이 판단 40/40, 카드 0장 3(아무거나 2는 되묻기, 글혜윰 "위로가 되는 소설"은 검색 두 번 뒤 카드 없음), 입력 303,031·출력 7,478 토큰(약 $0.03), 남은 행 0
- [x] 7.5 결과 숫자를 design "결과"와 `evals/bench_eval/README.md`에 적는다. 프롬프트·tool을 고칠 거리는 고치지 않고 목록으로 알린다. "필요한 기능"(회원 집계)은 archive 때 `docs/backlog.md`에 후보로 적는다. 2026-12-11: design "결과"와 README "결과" 절에 적음
