"""운영자 API. 라우터는 얇게 두고 로직은 `services/`에 둔다."""

from fastapi import APIRouter, status

from app.operator.deps import CurrentOperator, Data4Library, Session
from app.operator.schemas import (
    AgentsOverview,
    CatalogOverview,
    LibrariesOverview,
    OperatorLoginRequest,
    OperatorLoginResponse,
    OperatorMe,
    Period,
    PopularGroup,
)
from app.operator.services import auth, dashboard, popular_books

router = APIRouter(prefix="/operator", tags=["operator"])


@router.post("/auth/login", response_model=OperatorLoginResponse)
async def login(data: OperatorLoginRequest, session: Session):
    token, row = await auth.login(session, data.login_id, data.password)
    return OperatorLoginResponse(token=token, expires_at=row.expires_at)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(operator: CurrentOperator, session: Session) -> None:
    await auth.logout(session, operator.session_id)


@router.get("/auth/me", response_model=OperatorMe)
async def me(operator: CurrentOperator):
    return OperatorMe(login_id=operator.login_id)


@router.get("/libraries", response_model=LibrariesOverview)
async def libraries(operator: CurrentOperator, session: Session, period: Period = Period.WEEK):
    """기관마다 도서·회원·대출·연체·에이전트 실행 수. 수와 시각만 있다."""
    return await dashboard.library_overview(session, period)


@router.get("/catalog", response_model=CatalogOverview)
async def catalog(operator: CurrentOperator, session: Session):
    """공식 서지 수, 채움 상태별 수, 벡터가 없는 책 수, 전국 인기 순위의 권수와 받은 날짜."""
    return await dashboard.catalog_overview(session)


@router.post("/popular-books/refresh", response_model=list[PopularGroup])
async def refresh_popular_books(operator: CurrentOperator, session: Session, client: Data4Library):
    """전국 인기 순위를 정보나루에서 새로 받아 바꾼다(호출 2회, 하루 한 번, 20초 안팎)."""
    return await popular_books.refresh_popular(session, client)


@router.get("/agents", response_model=AgentsOverview)
async def agents(operator: CurrentOperator, session: Session, period: Period = Period.WEEK):
    """프로필·기관별 에이전트 실행 현황(실패율, 지연, 토큰, 추정 비용)."""
    return await dashboard.agent_overview(session, period)
