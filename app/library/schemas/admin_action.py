"""작업 요청 응답. 회원 값은 없다(필드는 `tests/library/test_admin_actions_api.py`가 고정한다)."""

from datetime import datetime

from pydantic import BaseModel

from app.library.models.action import ActionKind, ActionState
from app.library.models.catalog import HoldingStatus


class AdminActionRead(BaseModel):
    id: int
    kind: ActionKind
    status: ActionState  # 저장 상태 + 만료(`expired`)
    title: str
    accession_number: str
    expected_status: HoldingStatus  # 제안 때의 사본 상태
    target_status: HoldingStatus
    closes_loan: bool
    created_at: datetime
    expires_at: datetime
    executed_at: datetime | None
    cancelled_at: datetime | None
