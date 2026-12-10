"""연체 문자 API. 모두 관리자만, 로직은 `services/overdue_messages.py`에 있다.

만들기는 아무것도 보내지 않는다. 승인하면 같은 요청에서 한 건씩 보내고, 보내다 멈춰도 200으로 답해
건수로 알린다. 요청 본문은 없고 응답에 회원 값이 없다. 반려·취소 경로는 없다(그날만 승인된다).
"""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.library.deps import AdminStaff, Sender, Session
from app.library.schemas.overdue_message import OverdueMessageBatchRead
from app.library.services import overdue_messages as svc

router = APIRouter(prefix="/overdue-messages", tags=["overdue-messages"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=OverdueMessageBatchRead)
async def create_batch(staff: AdminStaff, session: Session, sender: Sender):
    """지금의 연체로 승인 대기 묶음을 만든다. 승인 대기 중이던 묶음은 새 묶음이 대신한다."""
    return await svc.create_batch(session, staff.library_id, sender)


@router.get("", response_model=list[OverdueMessageBatchRead])
async def list_batches(
    staff: AdminStaff, session: Session, limit: Annotated[int, Query(ge=1, le=20)] = 1
):
    """최근에 만든 묶음부터."""
    return await svc.list_batches(session, staff.library_id, limit)


@router.get("/{batch_id}", response_model=OverdueMessageBatchRead)
async def get_batch(batch_id: int, staff: AdminStaff, session: Session):
    return await svc.read_batch(session, staff.library_id, batch_id)


@router.post("/{batch_id}/approve", response_model=OverdueMessageBatchRead)
async def approve_batch(batch_id: int, staff: AdminStaff, session: Session, sender: Sender):
    """승인하고 바로 보낸다. 승인 대기가 아니거나 만든 날이 지났으면 409."""
    return await svc.approve_batch(session, staff.library_id, batch_id, staff.staff_id, sender)


@router.post("/{batch_id}/resume", response_model=OverdueMessageBatchRead)
async def resume_batch(batch_id: int, staff: AdminStaff, session: Session, sender: Sender):
    """오늘 보내다 멈춘 묶음의 남은 건만 이어서 보낸다."""
    return await svc.resume_batch(session, staff.library_id, batch_id, sender)
