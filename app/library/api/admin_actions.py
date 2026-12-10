"""작업 요청 API. 읽기·확인·취소만 있고 관리자만 쓴다. 만들기는 운영 에이전트 tool만 한다.

로직은 `services/admin_actions.py`에 있다. 기관은 토큰이 정하고 다른 기관의 요청은 404다.
"""

from fastapi import APIRouter

from app.library.deps import AdminStaff, Session
from app.library.schemas.admin_action import AdminActionRead
from app.library.services import admin_actions as svc

router = APIRouter(prefix="/admin-actions", tags=["admin-actions"])


@router.get("/{action_id}", response_model=AdminActionRead)
async def get_action(action_id: int, staff: AdminStaff, session: Session):
    """작업 요청 하나. 10분이 지난 제안은 `expired`로 보인다."""
    return await svc.get_action(session, staff.library_id, action_id)


@router.post("/{action_id}/confirm", response_model=AdminActionRead)
async def confirm_action(action_id: int, staff: AdminStaff, session: Session):
    """확인하고 바로 실행한다. 제안 상태가 아니거나 만료됐거나 책 상태가 바뀌었으면 409."""
    return await svc.confirm_action(session, staff.library_id, action_id, staff.staff_id)


@router.post("/{action_id}/cancel", response_model=AdminActionRead)
async def cancel_action(action_id: int, staff: AdminStaff, session: Session):
    """취소한다. 제안 상태가 아니거나 만료됐으면 409."""
    return await svc.cancel_action(session, staff.library_id, action_id)
