"""연체 안내 API: 연체 안내 양식(기관마다 하나)과 오늘의 연체 안내 목록. 모두 관리자만.

양식은 승인 없이 바로 저장하고, 지우면 기본 양식으로 돌아간다. 목록은 요청할 때마다 계산한다.
"""

from fastapi import APIRouter, Response, status

from app.library.deps import AdminStaff, Sender, Session
from app.library.schemas.overdue_notice import NoticeList, TemplateRead, TemplateWrite
from app.library.services import overdue_notices as svc

template_router = APIRouter(prefix="/overdue-notice-template", tags=["overdue-notices"])
notices_router = APIRouter(prefix="/overdue-notices", tags=["overdue-notices"])


@template_router.get("", response_model=TemplateRead)
async def get_template(staff: AdminStaff, session: Session):
    """지금 쓰는 양식(저장한 양식, 없으면 기본 양식)과 기본 양식 문장."""
    return await svc.get_template(session, staff.library_id)


@template_router.put("", response_model=TemplateRead)
async def save_template(data: TemplateWrite, staff: AdminStaff, session: Session):
    """양식을 통째로 바꾼다. 다음 연체 안내 목록부터 바로 쓰인다."""
    return await svc.save_template(session, staff.library_id, data)


@template_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def reset_template(staff: AdminStaff, session: Session):
    """기본 양식으로 되돌린다."""
    await svc.reset_template(session, staff.library_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@notices_router.get("/today", response_model=NoticeList)
async def notice_list(staff: AdminStaff, session: Session, sender: Sender):
    """지금의 연체 대출마다 쓰는 양식으로 채운 문안. 요청할 때마다 계산하고 저장하지 않는다."""
    return await svc.notice_list(session, staff.library_id, sender.name)
