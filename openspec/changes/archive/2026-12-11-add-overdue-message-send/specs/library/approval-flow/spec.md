# Spec Delta

## MODIFIED Requirements

### Requirement: 상태 전이
초안의 상태는 정해진 전이로만 SHALL 바뀐다. 제출은 `draft` → `pending_approval`, 승인은 `pending_approval` → `approved` → 실행 상태, 반려는 `pending_approval` → `draft`, 내리기는 `published` → `archived`다. 내용 수정과 삭제는 `draft`에서만 된다. 연체 문자 묶음은 만들 때부터 `pending_approval`이고 제출과 반려가 없으며, 새 묶음을 만들면 승인 대기 중이던 묶음이 없어진다(`library/overdue-messages`). 그 밖의 전이 요청은 409를 돌려주고 초안은 바뀌지 않는다.

#### Scenario: 제출
- **WHEN** 관리자가 `draft` 초안을 제출하면
- **THEN** 상태는 `pending_approval`이다

#### Scenario: 반려
- **WHEN** 관리자가 `pending_approval` 초안을 사유와 함께 반려하면
- **THEN** 상태는 `draft`이고 반려 사유가 초안에 남는다

#### Scenario: 초안을 바로 승인
- **WHEN** `draft` 초안을 승인하려 하면
- **THEN** 409를 돌려주고 상태는 `draft`다

#### Scenario: 승인 대기 중 수정
- **WHEN** `pending_approval` 초안의 내용을 고치거나 지우려 하면
- **THEN** 409를 돌려주고 내용은 그대로다

#### Scenario: 게시본이 아닌 것을 내리기
- **WHEN** `pending_approval` 초안을 내리려 하면
- **THEN** 409를 돌려준다

#### Scenario: 연체 문자 묶음에는 반려 없음
- **WHEN** 서버의 경로 목록에서 `/overdue-messages`로 시작하는 경로를 모으면
- **THEN** 제출, 반려, 내리기, 수정, 삭제 경로가 없다

### Requirement: 승인과 실행
승인은 승인 상태를 남기고 그 종류의 실행을 한 트랜잭션에서 SHALL 마친다. 승인자 직원과 승인 시각, 실행 시각을 초안에 남긴다. 실행이 실패하면 승인도 남지 않고 초안은 `pending_approval`으로 있다. 도서관 밖으로 보내는 종류(연체 문자 묶음)는 되돌릴 수 없으므로 승인을 먼저 저장한 뒤 실행하고, 실행이 멈추면 `approved`로 남는다.

#### Scenario: 승인 기록
- **WHEN** 관리자가 `pending_approval` 큐레이션을 승인하면
- **THEN** 상태는 `published`이고 승인자, 승인 시각, 게시 시각이 있다

#### Scenario: 밖으로 보내는 종류의 실행 실패
- **WHEN** 연체 문자 묶음을 승인했는데 첫 건에서 발송기를 쓸 수 없으면
- **THEN** 상태는 `approved`이고 승인자와 승인 시각이 남아 있으며 실행 시각은 비어 있다
