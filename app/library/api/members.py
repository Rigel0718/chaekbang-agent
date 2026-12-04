from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.schemas import Page, Pagination
from app.library.deps import AdminStaff, Session
from app.library.schemas.circulation import (
    MemberActivity,
    MemberCreate,
    MemberListRead,
    MemberRead,
    MemberUpdate,
)
from app.library.services import members
from app.library.services.members import MemberSort

router = APIRouter(prefix="/members", tags=["members"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=MemberRead)
async def create_member(data: MemberCreate, staff: AdminStaff, session: Session):
    return await members.create_member(session, staff.library_id, data)


@router.get("", response_model=Page[MemberListRead])
async def list_members(
    staff: AdminStaff,
    session: Session,
    page: Annotated[Pagination, Query()],
    q: Annotated[str | None, Query(description="이름이나 회원번호 일부")] = None,
    sort: MemberSort = MemberSort.NUMBER,
):
    rows, total = await members.list_members(
        session, staff.library_id, limit=page.limit, offset=page.offset, q=q, sort=sort
    )
    items = [
        MemberListRead(
            **MemberRead.model_validate(member).model_dump(),
            active_loans=active,
            overdue_loans=overdue,
        )
        for member, active, overdue in rows
    ]
    return Page[MemberListRead](items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/{member_id}", response_model=MemberRead)
async def get_member(member_id: int, staff: AdminStaff, session: Session):
    return await members.get_member(session, staff.library_id, member_id)


@router.get("/{member_id}/activity", response_model=MemberActivity)
async def get_member_activity(member_id: int, staff: AdminStaff, session: Session):
    """회원 한 명의 지금 이용(대출 중인 책, 처리 전 희망도서). 반납한 기록은 돌려주지 않는다."""
    return await members.get_member_activity(session, staff.library_id, member_id)


@router.patch("/{member_id}", response_model=MemberRead)
async def update_member(member_id: int, data: MemberUpdate, staff: AdminStaff, session: Session):
    return await members.update_member(session, staff.library_id, member_id, data)


@router.delete("/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_member(member_id: int, staff: AdminStaff, session: Session) -> None:
    await members.delete_member(session, staff.library_id, member_id)
