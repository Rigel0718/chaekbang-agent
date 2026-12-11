# Spec Delta

## ADDED Requirements

### Requirement: 구매 후보의 기간
구매 후보의 기간은 프리셋 `this_month`, `last_month`, `last_30_days`, `last_90_days`, `this_year`, `last_year`, `last_365_days` 중 하나로 SHALL 받는다. 값이 없으면 `last_90_days`다. 날짜는 기관 시간대의 오늘로 코드가 계산하고, 최근 N일은 오늘을 포함해 N일이다. 구매 후보 API와 tool이 같은 값을 받고, 분석 tool의 기간 입력은 받지 않는다.

#### Scenario: 프리셋 계산
- **WHEN** 오늘이 2026-11-19일 때 일곱 프리셋으로 구매 후보를 조회하면
- **THEN** 결과의 기간은 차례로 11-01~11-19, 10-01~10-31, 10-21~11-19, 08-22~11-19, 01-01~11-19, 2025-01-01~2025-12-31, 2025-11-20~2026-11-19다

#### Scenario: 기본 기간
- **WHEN** 오늘이 2026-11-19일 때 기간 없이 조회하면
- **THEN** 결과의 기간은 2026-08-22~2026-11-19다

#### Scenario: 분석의 기간 값
- **WHEN** 구매 후보 API를 `period=recent`로 호출하면
- **THEN** 422다
