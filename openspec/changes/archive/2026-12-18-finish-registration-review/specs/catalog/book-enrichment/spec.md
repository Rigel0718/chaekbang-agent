# Spec Delta

## REMOVED Requirements

### Requirement: 가져오기와 분리
**Reason**: 도서 목록 가져오기(`/holding-imports`)가 없어진다.
**Migration**: 등록이 외부 API를 부르지 않고 공식 서지가 없는 ISBN이 처리 대기로 남는 규칙은 catalog/registration-candidates의 "소장 도서로 등록"에 있다.
