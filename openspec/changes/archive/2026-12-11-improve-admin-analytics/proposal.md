# Proposal

## Why

운영 에이전트의 기간 입력이 프리셋 7개와 달 숫자뿐이라 "최근 2개월"을 최근 90일로 바꿔 답하고 "작년 9월"이나 날짜 범위는 받지 못한다. 분야로 셀 수 있는 "과학책 몇 권"을 주제로 세는 질문으로 보아 거절하기도 한다. 다음 change(자연어 SQL)가 기존 답을 나쁘게 했는지 알려면, 정해진 분석의 답과 그 채점부터 믿을 수 있어야 한다.

## What Changes

- **분석 기간 입력**: 네 모양 가운데 하나만 받는다. 이번 달·지난달·올해·작년, 최근 N일·N주·N달, 달 하나(연도 선택), 시작과 끝. 날짜는 모두 코드가 계산한다. 끝이 오늘을 넘으면 오늘까지로 자르고, 시작이 미래이거나 순서가 거꾸로면 오류다.
- **"최근 N달"은 달력으로 센다**: "최근 3개월"이 90일이 아니라 달력으로 세 달이 된다. 분석 tool에서 `last_30_days`·`last_90_days`·`last_365_days`와 `month` 칸을 뺀다.
- **분야 질문**: 분야 낱말 표에 있는 말이면 분야로 센다. `topic_count`는 표에 없는 주제("공룡")에만 쓰고, 분석 tool로 답했으면 못 하는 분석의 종류는 null이다.
- **이어지는 분야 질문**: "많이 빌린 책 종류" 뒤의 "그럼 분야로 알려 줘"를 같은 기간의 분야 묶기로 답한다.
- **안내 문구**: 부족 분야의 책을 ISBN으로 직접 넣으라는 안내를 뺀다(화면에 그 입력 칸이 없다).
- **프로필**: admin v11.
- **평가 채점**: 기간은 계산된 날짜로 판정한다. 어린이·일반을 나눠 두 번 세어도 맞다. 순위 표기("1위")와 제안한 기간("최근 90일")은 지어낸 숫자로 보지 않는다. 저장된 실행을 LLM 없이 다시 채점하는 명령을 둔다.
- **평가 시나리오 4개**: 최근 2개월, 작년 9월, 날짜 범위, 이어지는 분야 질문(두 턴). 41 → 45개.

하지 않는 것: 구매 후보의 기간(프리셋과 기본 90일 그대로), 주제로 세기, KDC 세부 분류, 회원 집계(휴면·새 회원 수)와 자연어 SQL(다음 change `add-admin-sql-analytics`), 화면 변경, 마이그레이션.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `library/collection-analytics`: 분석의 기간 입력과 계산 규칙.
- `library/purchase-requests`: 구매 후보가 받는 기간 값을 이 스펙에 적는다. 지금까지는 분석의 "기간"에만 적혀 있었다. 동작은 그대로다.
- `agent/admin`: 분석 질문의 기간·분야 고르기, 이어지는 분야 질문, `topic_count`의 범위, 구매 요청서 안내 문구, 프로필 버전 v11.
- `platform/admin-agent-evals`: 기간 판정, 숫자 판정의 예외 둘, 두 턴 시나리오, 저장된 실행 다시 채점.
- `platform/bench-agent-evals`: "최근 3개월" 정답을 분석 tool과 같은 달력 계산으로.

## Impact

- 서버: `app/library/analytics/periods.py`, `app/library/analytics_tools.py`, `app/library/services/analytics.py`(계산된 기간을 받음), `app/library/services/purchase_candidates.py`(부르는 모양만), `app/library/admin_agent.py`(프롬프트 v11). 분석 service를 부르는 테스트의 인자도 바뀐다.
- API: 바뀌지 않는다. 분석에는 REST가 없고 구매 후보 REST의 `period` 값은 그대로다.
- 실행 기록: `agent_steps.detail`의 `period`가 문자열에서 객체로 바뀌고 `month`가 없어진다. 옛 행은 고치지 않는다. 이 값을 읽는 화면은 없다.
- 평가: `evals/admin_agent/`, `evals/bench_eval/`(`admin.py`, `answers.py`). 운영 평가는 LLM을 부른다(약 45개, 약 $0.06). 실행 전에 승인받는다.
- 문서: `app/library/README.md`, `docs/design.md`, `docs/glossary.md`, 평가 README 둘, `docs/roadmap.md`(archive 때).
- 새 의존성, `.env` 값, 마이그레이션은 없다.
