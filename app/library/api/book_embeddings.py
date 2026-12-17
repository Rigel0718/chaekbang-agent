"""벡터 준비 API. 관리자만 쓰고 로직은 services/book_vectors.py에 있다.

질의 인코더(`api/librarian.py`)와 따로 둔다. 그쪽은 문서를 인코딩하지 않고 시간 제한이 2초다.
문서 인코더도 `app.state`에 처음 쓸 때 만들고 서버가 끝날 때 닫는다.
"""

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, Request

from app.central.external.tei import TeiEmbedder
from app.core.config import get_settings
from app.library.deps import AdminStaff, Session
from app.library.schemas.book_embeddings import VectorBuildResult, VectorStatus
from app.library.services import book_vectors as svc
from app.library.services.book_vectors import VectorBuilder

router = APIRouter(prefix="/book-embeddings", tags=["book-embeddings"])


def get_vector_builder(request: Request) -> VectorBuilder | None:
    """서버가 꺼져 있어도 만든다(부를 때 실패하면 중단 사유가 된다). 임베딩을 끈 설정이면 None."""
    settings = get_settings()
    if not settings.embedding_query_enabled:
        return None
    state = request.app.state
    if getattr(state, "vector_builder", None) is None:
        state.vector_http = httpx.AsyncClient(
            base_url=settings.embedding_base_url, timeout=settings.embedding_build_timeout_seconds
        )
        state.vector_builder = VectorBuilder(TeiEmbedder(state.vector_http, settings))
    return state.vector_builder


async def close_vector_builder(app: FastAPI) -> None:
    http = getattr(app.state, "vector_http", None)
    if http is not None:
        await http.aclose()
        app.state.vector_http = app.state.vector_builder = None


Builder = Annotated[VectorBuilder | None, Depends(get_vector_builder)]


@router.get("/status", response_model=VectorStatus)
async def get_status(staff: AdminStaff, session: Session):
    """벡터가 없는 책의 수. 임베딩 서버를 부르지 않는다."""
    return VectorStatus(remaining=await svc.count_without_vector(session, staff.library_id))


@router.post("/build", response_model=VectorBuildResult)
async def build(staff: AdminStaff, session: Session, builder: Builder):
    """벡터가 없는 책을 5권까지 만든다. 남은 수가 있으면 다시 부른다."""
    return VectorBuildResult(**vars(await svc.build_vectors(session, staff.library_id, builder)))
