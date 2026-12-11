# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. LLM을 부르는 평가는 턴 수와 비용을 알리고 승인받은 뒤 돌린다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다. 테스트 docstring에 요구사항 이름을 적는다.

## 1. 채점 고치기와 기준선

프롬프트와 입력을 바꾸기 전에 채점부터 고쳐, 지난 실행을 같은 자로 다시 잰다.

- [x] 1.1 `tests/evals/test_admin_agent_eval.py`에 "지어낸 숫자로 보지 않는 표기"의 시나리오 넷, "시나리오 라벨"의 "어린이와 일반을 나눠 셈", "저장된 실행 다시 채점"의 시나리오 셋을 쓴다. 확인: 새 테스트가 실패한다
- [x] 1.2 `evals/admin_agent/score.py`에 순위 표기와 제안한 기간 규칙(design D7)을, `scenarios.py`에 `by-audience`의 두 길과 `purchase-draft`의 `absent`(design D8)를 넣는다. 확인: 1.1의 채점 테스트와 `tests/evals/test_bench_eval_admin.py`가 통과한다
- [x] 1.3 `evals/admin_agent/rescore.py`를 design D9대로 만들고 `evals/admin_agent/README.md`에 명령과 라벨 규칙을 적는다. 확인: 1.1 전부 통과
- [x] 1.4 `uv run python -m evals.admin_agent.rescore evals/admin_agent/data/runs/20261211-054533-gpt-6-luna`를 돌려 기준선을 이 태스크 아래에 적는다(LLM 없음). 확인: 판정이 바뀐 시나리오마다 까닭이 있고, 예상(`by-audience` 맞음, `purchase-draft` 틀림)과 다르면 알린다
  - 2026-12-11 기준선(v10, 41개): 모두 맞음 38, tool 선택 41, 숫자 충실도 39, 못 하는 분석 40, 초안 충실도 41, 말투 41. 바뀐 것은 예상한 둘뿐이다(`by-audience` 맞음, `purchase-draft` 틀림: "직접 추가"). 지금 틀린 셋은 `by-field`(문학 16권이 답에 없음), `kids-science`(`topic_count`), `purchase-draft`

## 2. 기간 계산

- [x] 2.1 `tests/library/test_analytics_periods.py`를 만들어 `library/collection-analytics`의 "분석 기간 입력"(달력 기간 계산, 기간 없음, 두 모양을 섞음, 예전 프리셋 값), "최근 기간", "달 하나", "시작과 끝" 시나리오를 날짜를 지정해 쓴다. 확인: 새 테스트가 실패한다
- [x] 2.2 `app/library/analytics/periods.py`에 입력 모델 넷과 union(`PeriodInput`), `resolve_period(input, today)`, `resolve_preset(preset, today)`를 design D1·D2대로 만든다. 확인: 2.1 가운데 tool이 필요 없는 테스트가 통과한다
- [x] 2.3 `loan_stats`와 `unborrowed_books`가 계산된 `Period`를 받게 바꾸고(design D3), 부르는 곳(`purchase_candidates.py`, `evals/bench_eval/answers.py`, 테스트)의 인자를 고친다. 확인: `tests/library/`, `tests/features/children/`, `tests/evals/`에서 기대 숫자를 바꾸지 않고 통과한다(벤치의 최근 3개월은 4.3)
- [x] 2.4 `tests/library/test_purchase_candidates.py`에 "구매 후보의 기간"의 시나리오 셋을 쓴다. 확인: 통과하고, 구매 후보 tool의 입력 스키마와 REST의 `period` 값이 바꾸기 전과 같다

## 3. 분석 tool과 프롬프트 v11

- [x] 3.1 `analytics_tools.py`의 `period`를 `PeriodInput`으로 바꾸고 `month` 칸을 뺀다. `tests/library/`의 tool 테스트에 입력 스키마 확인(`oneOf`·`discriminator`·`month` 없음, 모든 필드 필수), 실행 기록의 기간 값, "다른 기관의 기간 안 대출"을 쓰고 `test_admin_results_privacy.py`·`test_analytics_privacy.py`의 입력을 고친다. 확인: 2.1 전부와 이 테스트들이 통과한다
- [x] 3.2 `tests/library/test_admin_agent.py`의 버전을 v11로 고치고 "받지 못하는 기간을 안내함"의 프롬프트 테스트와 "ISBN으로 직접 넣으라고"가 프롬프트에 없다는 테스트를 쓴다. 확인: 새·고친 테스트가 실패한다
- [x] 3.3 `admin_agent.py`의 프롬프트와 `unsupported` 칸 설명을 design D4대로 고치고 `PROFILE_VERSION`을 v11로 올린다. 확인: `tests/library/`와 `tests/agent/` 통과
- [x] 3.4 `app/library/README.md`의 기간 설명 두 곳, `docs/design.md`의 "정해진 분석 tool", `docs/glossary.md`의 못 하는 분석에 새 기간 입력과 `topic_count`의 범위를 적는다. 확인: 세 문서에 "프리셋 7개"가 분석의 기간 설명으로 남아 있지 않다

## 4. 평가 시나리오

- [x] 4.1 `tests/evals/test_admin_agent_eval.py`에 "시나리오 라벨"의 "같은 기간의 다른 입력"·"비슷하지만 다른 기간"·스펙 추적, "앞 질문이 있는 시나리오"의 둘, 새 라벨의 숫자(36, 0, 8, 문학 11)를 분석 service로 확인하는 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 4.2 `Call`의 기대 기간, `Scenario.before`, `runner.py`의 같은 세션 여러 턴, 시나리오 넷을 design D6·D8대로 만들고 기존 시나리오의 기간을 날짜로 바꾼다. 평가 README의 시나리오 수(45)와 지표 설명을 고친다. 확인: `tests/evals/test_admin_agent_eval.py` 통과
- [x] 4.3 `evals/bench_eval/admin.py`의 기대 기간과 `answers.py`의 최근 3개월을 기준일 기준 세 달로 바꾸고 "최근 3개월의 날짜" 테스트와 `evals/bench_eval/README.md`를 고친다. 확인: `tests/evals/` 전체 통과

## 5. 전체 확인과 평가 실행

- [x] 5.1 `uv run ruff check . && uv run ruff format --check .`, `uv run pytest` 전체, `openspec validate improve-admin-analytics --strict`를 돌린다. 확인: 모두 통과(실패하면 결과를 그대로 알린다)
- [x] 5.2 승인받은 뒤 새 시나리오 하나(`--only recent-months`)를 먼저 돌려 OpenAI가 새 입력 스키마를 받는지 본다. 확인: 실행이 `completed`이고 기간이 2026-09-20~11-19다
  - 2026-12-11 실행 `20261211-232405-gpt-6-luna`: `completed`, 입력 `recent 2 month`, 기간 2026-09-20~11-19, 36건
- [x] 5.3 승인받은 뒤 `uv run python -m evals.admin_agent` 전체(시나리오 45개, 턴 46개, 약 $0.06)를 돌리고, 새 시나리오 넷과 `science-word`·`kids-science`만 두 번 더(턴 14개, 약 $0.02) 돌린다. 확인: 이 여섯이 세 번 모두 맞고, 기존 41개의 맞은 수가 1.4의 기준선보다 적지 않다. 틀린 것은 까닭과 함께 이 태스크 아래에 적는다
  - 2026-12-11 전체 실행 `20261211-232416-gpt-6-luna`(v11): 45/45, 지표 다섯 모두 45. 기존 41개는 41/41(기준선 38). 전체는 한 번 실행이라 기준선에서 틀렸던 `by-field`·`purchase-draft`가 늘 맞는다고는 볼 수 없다
  - 여섯 시나리오 두 번 더(`20261211-232631`, `20261211-232652`): 6/6, 6/6. 여섯 모두 세 번 맞음
  - 토큰(5.2 포함): 입력 977,736, 출력 7,008. 캐시 할인을 빼고 계산하면 많아야 약 $0.10

## Workflow follow-up

- archive 때 `docs/roadmap.md`에 상태, 확정된 기본값(운영 에이전트 분석의 기간 입력, 구매 후보는 프리셋 그대로), 끝난 미룬 일(자유 기간, 이어지는 분야 질문, 분야 고르기, 채점 오탐), 남은 일("지난주"·"어제" 같은 말)을 적고 `CLAUDE.md` "현재 단계"를 고친다.
- 벤치 운영 분석 평가(LLM 호출)는 이 change에서 다시 돌리지 않는다.
