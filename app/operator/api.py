"""운영자 API. 라우터는 얇게 두고 로직은 `services/`에 둔다."""

from fastapi import APIRouter, status

from app.operator.deps import CurrentOperator, Session
from app.operator.schemas import (
    AgentsOverview,
    CatalogOverview,
    LibrariesOverview,
    OperatorLoginRequest,
    OperatorLoginResponse,
    OperatorMe,
    Period,
)
from app.operator.services import auth, dashboard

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
    """기관마다 장서·회원·대출·연체·에이전트 실행 수. 수와 시각만 있다."""
    return await dashboard.library_overview(session, period)


@router.get("/catalog", response_model=CatalogOverview)
async def catalog(operator: CurrentOperator, session: Session):
    """공식 서지 수, 채움 상태별 수, 벡터가 없는 책 수."""
    return await dashboard.catalog_overview(session)


@router.get("/agents", response_model=AgentsOverview)
async def agents(operator: CurrentOperator, session: Session, period: Period = Period.WEEK):
    """프로필·기관별 에이전트 실행 현황(실패율, 지연, 토큰, 추정 비용)."""
    return await dashboard.agent_overview(session, period)
