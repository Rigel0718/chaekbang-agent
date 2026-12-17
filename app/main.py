import asyncio
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.access_log import install_access_log_filter
from app.core.config import Settings, get_settings
from app.core.db import get_engine, get_sessionmaker
from app.core.errors import (
    AuthenticationError,
    ConflictError,
    InvalidRequestError,
    LimitExceededError,
    NotFoundError,
    UnavailableError,
)
from app.features.children.analytics import admin_extension
from app.features.children.api import router as children_router
from app.features.children.hook import ChildrenHook
from app.features.children.scope import CHILDREN_SCOPE
from app.features.children.service import related_scope as children_related_scope
from app.features.children.tools import children_extension
from app.library.admin_agent import build_admin_profile
from app.library.api import (
    admin_actions,
    admin_agent,
    auth,
    basket,
    book_embeddings,
    book_enrichment,
    book_requests,
    catalog,
    curations,
    guide,
    holdings,
    librarian,
    library,
    library_books,
    loans,
    members,
    overdue_messages,
    overdue_notices,
    purchase_requests,
    registration,
    staff,
)
from app.library.api.book_embeddings import close_vector_builder
from app.library.api.librarian import close_query_encoder
from app.library.api.purchase_requests import close_list_prices
from app.library.api.registration import close_book_finder
from app.library.hooks import register_book_scope, register_hook, register_related_scope
from app.library.librarian import build_librarian_profile
from app.library.services.chat import purge_forever
from app.operator.api import router as operator_router

# 접속 기록에는 경로만 남긴다(주소의 회원 이름·검색어를 남기지 않는다).
install_access_log_filter()

# 기관 개별 기능을 조립한다. 기능을 빼려면 이 줄들과 라우터를 지우면 된다.
register_hook(ChildrenHook())
register_related_scope(children_related_scope)
register_book_scope(CHILDREN_SCOPE)
LIBRARIAN_EXTENSIONS = (children_extension(),)
# 운영 에이전트에 끼우는 기관 개별 기능(분석 축, 프롬프트 문구). 빼면 그 축이 tool에서 빠진다.
ADMIN_EXTENSIONS = (admin_extension(),)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 끝난 AI 사서 대화를 1분마다 지운다. 도서관이 문을 닫아도 마지막 대화가 남지 않게 한다.
    purge = asyncio.create_task(purge_forever(get_sessionmaker()))
    yield
    purge.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await purge
    await close_query_encoder(app)
    await close_vector_builder(app)
    await close_list_prices(app)
    await close_book_finder(app)
    await get_engine().dispose()


def api_docs_paths(settings: Settings) -> dict[str, str | None]:
    """API 설명서 경로. 끄면 셋 다 None이라 FastAPI가 경로를 만들지 않는다(404)."""
    if settings.api_docs_enabled:
        return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


app = FastAPI(title="chaekbang-agent", lifespan=lifespan, **api_docs_paths(get_settings()))
# AI 사서와 운영 에이전트는 프로필이 하나씩이다(기관 개별 기능을 끼워 조립한다).
app.state.librarian_profile = build_librarian_profile(LIBRARIAN_EXTENSIONS)
app.state.admin_profile = build_admin_profile(ADMIN_EXTENSIONS)
app.include_router(auth.router)
app.include_router(library.router)
app.include_router(guide.router)
app.include_router(staff.router)
app.include_router(library_books.router)
app.include_router(catalog.router)
app.include_router(children_router)
app.include_router(book_embeddings.router)
app.include_router(book_enrichment.router)
app.include_router(holdings.router)
app.include_router(registration.router)
app.include_router(members.router)
app.include_router(loans.router)
app.include_router(book_requests.router)
app.include_router(basket.router)
app.include_router(librarian.router)
app.include_router(admin_agent.router)
app.include_router(admin_actions.router)
app.include_router(curations.router)
app.include_router(curations.published_router)
app.include_router(overdue_notices.template_router)
app.include_router(overdue_notices.notices_router)
app.include_router(overdue_messages.router)
app.include_router(purchase_requests.router)
app.include_router(operator_router)


class ScreenFiles(StaticFiles):
    """화면 파일. 브라우저가 저장본을 쓰기 전에 늘 서버에 묻게 한다(바뀌지 않았으면 304).

    빌드도 파일 이름의 버전도 없어서, 헤더가 없으면 배포 뒤 예전 CSS와 새 HTML이 섞인다.
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


# 화면은 정적 파일로 내준다. README·CLAUDE.md가 밖에 있도록 public/만 마운트한다.
app.mount(
    "/ui", ScreenFiles(directory=Path(__file__).parent / "web" / "public", html=True), name="ui"
)


@app.exception_handler(NotFoundError)
async def not_found_handler(request: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": exc.message})


@app.exception_handler(ConflictError)
async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": exc.message})


@app.exception_handler(AuthenticationError)
async def authentication_handler(request: Request, exc: AuthenticationError) -> JSONResponse:
    return JSONResponse(
        status_code=401, content={"detail": exc.message}, headers={"WWW-Authenticate": "Bearer"}
    )


@app.exception_handler(InvalidRequestError)
async def invalid_request_handler(request: Request, exc: InvalidRequestError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": exc.message, **exc.extra})


@app.exception_handler(LimitExceededError)
async def limit_exceeded_handler(request: Request, exc: LimitExceededError) -> JSONResponse:
    return JSONResponse(status_code=429, content={"detail": exc.message})


@app.exception_handler(UnavailableError)
async def unavailable_handler(request: Request, exc: UnavailableError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": exc.message})
