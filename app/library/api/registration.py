"""등록 후보 API. 모두 관리자만 쓰고 로직은 service에 있다.

외부 도서 API를 부르는 경로는 `/lookup` 하나다. 조회기는 `app.state`에 처음 쓸 때 만들고 서버가
끝날 때 닫는다. 키가 없어도 서버는 시작하고, 그때 `/lookup`은 503이다.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, File, Query, Request, UploadFile, status

from app.central.book_finder import BookFinder, open_book_finder
from app.core.config import get_settings
from app.core.schemas import Pagination
from app.library.deps import AdminStaff, Session
from app.library.importing.reader import MAX_BYTES
from app.library.schemas.registration import (
    CandidateCounts,
    CandidateCreate,
    CandidateFileResult,
    CandidatePage,
    CandidateRead,
    CandidateUpdate,
    ChoiceRequest,
    LookupResult,
    RegisterResult,
)
from app.library.services import registration as svc
from app.library.services.registration import CandidateGroup

router = APIRouter(prefix="/registration-candidates", tags=["registration-candidates"])


def get_book_finder(request: Request) -> BookFinder | None:
    """세 출처의 키가 모두 있을 때의 조회기. 하나라도 없으면 None이다."""
    state = request.app.state
    if getattr(state, "book_finder", None) is None:
        opened = open_book_finder(get_settings())
        if opened is None:
            return None
        state.book_finder, state.close_book_finder = opened
    return state.book_finder


async def close_book_finder(app: FastAPI) -> None:
    close = getattr(app.state, "close_book_finder", None)
    if close is not None:
        await close()


Finder = Annotated[BookFinder | None, Depends(get_book_finder)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=CandidateRead)
async def add_candidate(data: CandidateCreate, staff: AdminStaff, session: Session):
    view = await svc.add_candidate(session, staff.library_id, data.model_dump())
    return CandidateRead.of(view)


@router.post("/file", status_code=status.HTTP_201_CREATED, response_model=CandidateFileResult)
async def add_file(
    staff: AdminStaff,
    session: Session,
    file: Annotated[UploadFile, File(description="도서명이나 ISBN 열이 있는 xlsx·CSV")],
):
    """파일의 책을 등록 후보로 더한다. 소장 도서는 바뀌지 않는다."""
    content = await file.read(MAX_BYTES + 1)
    result = await svc.add_file(session, staff.library_id, file.filename or "upload", content)
    return CandidateFileResult(**vars(result))


@router.get("", response_model=CandidatePage)
async def list_candidates(
    staff: AdminStaff,
    session: Session,
    page: Annotated[Pagination, Query()],
    group: CandidateGroup | None = None,
):
    views, total, counts = await svc.list_candidates(
        session, staff.library_id, limit=page.limit, offset=page.offset, group=group
    )
    ready_copies, ready_held_copies = await svc.count_ready_copies(session, staff.library_id)
    return CandidatePage(
        items=[CandidateRead.of(view) for view in views],
        total=total,
        limit=page.limit,
        offset=page.offset,
        counts=CandidateCounts(**counts),
        ready_copies=ready_copies,
        ready_held_copies=ready_held_copies,
    )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_all(staff: AdminStaff, session: Session):
    """그 기관의 등록 후보를 모두 지운다. 소장 도서는 그대로다."""
    await svc.delete_all(session, staff.library_id)


@router.post("/lookup", response_model=LookupResult)
async def look_up(staff: AdminStaff, session: Session, finder: Finder):
    """확인 전 후보를 10권까지 외부 도서 API로 확인한다. 남은 수가 있으면 다시 부른다."""
    result = await svc.look_up(session, staff.library_id, finder)
    return LookupResult(**vars(result))


@router.post("/register", response_model=RegisterResult)
async def register(staff: AdminStaff, session: Session):
    """등록할 수 있는 후보를 모두 소장 도서로 만든다."""
    return RegisterResult(registered=await svc.register(session, staff.library_id))


@router.patch("/{candidate_id}", response_model=CandidateRead)
async def update_candidate(
    candidate_id: int, data: CandidateUpdate, staff: AdminStaff, session: Session
):
    view = await svc.update_candidate(session, staff.library_id, candidate_id, data.changes())
    return CandidateRead.of(view)


@router.delete("/{candidate_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_candidate(candidate_id: int, staff: AdminStaff, session: Session):
    await svc.delete_candidate(session, staff.library_id, candidate_id)


@router.post("/{candidate_id}/retry", response_model=CandidateRead)
async def retry_candidate(candidate_id: int, staff: AdminStaff, session: Session):
    """지금 확인할 수 없던 책을 확인 전으로 되돌린다. 다음 `/lookup`이 다시 조회한다."""
    return CandidateRead.of(await svc.retry_candidate(session, staff.library_id, candidate_id))


@router.post("/{candidate_id}/choice", response_model=CandidateRead)
async def choose(candidate_id: int, data: ChoiceRequest, staff: AdminStaff, session: Session):
    changes = data.input.changes() if data.input else {}
    view = await svc.choose(session, staff.library_id, candidate_id, data.isbn, changes)
    return CandidateRead.of(view)
