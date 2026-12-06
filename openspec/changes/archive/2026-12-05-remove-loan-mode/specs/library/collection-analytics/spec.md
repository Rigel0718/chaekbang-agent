## MODIFIED Requirements

### Requirement: 상태별 사본 목록
상태별 사본 목록(`list_holdings_by_status`)은 분실, 훼손, 대출 중 중 한 상태의 사본을 SHALL 낸다. 사본마다 표시 서명, 표시 저자, 등록번호, 청구기호, 마지막 수정 시각을 담는다. 마지막 갱신 시각(`last_synced_at`)은 없다. 제적은 고를 수 없다.

#### Scenario: 분실 사본
- **WHEN** 분실 사본 둘과 이용 가능 사본 하나가 있을 때 분실로 부르면
- **THEN** 분실 사본 둘만 나온다

#### Scenario: 제적 선택
- **WHEN** 상태를 제적으로 부르면
- **THEN** 입력 오류다
