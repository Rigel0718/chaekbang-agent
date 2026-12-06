## REMOVED Requirements

### Requirement: 대출 상태 시각
**Reason**: 운영 방식(`loan_mode`)을 없애 모든 기관이 이 시스템에서 대출한다(remove-loan-mode). 대출 상태는 늘 지금 기준이라 갱신 시각이 필요 없다
**Migration**: 없음. 검색 결과의 `status_synced_at`이 빠진다
