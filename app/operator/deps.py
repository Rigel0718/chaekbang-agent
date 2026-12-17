"""운영자 의존성: 인증과 정보나루 연결.

인증은 운영자 세션 테이블만 본다(직원 토큰은 여기에 없어 401이다).
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.external.data4library.client import Data4LibraryClient
from app.central.external.data4library.definitions import REQUEST_TIMEOUT_SECONDS
from app.core import clock
from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import hash_token
from app.operator.models import OperatorSession, OperatorUser

Session = Annotated[AsyncSession, Depends(get_session)]

_bearer = HTTPBearer(auto_error=False, description="POST /operator/auth/login으로 받은 토큰")


@dataclass(frozen=True)
class OperatorContext:
    operator_id: int
    login_id: str
    session_id: int


def _unauthorized() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "로그인해 주세요.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def current_operator(
    session: Session,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> OperatorContext:
    """유효한 세션(로그아웃 안 함, 만료 안 됨)과 사용 중인 계정일 때만 통과한다."""
    if credentials is None:
        raise _unauthorized()
    row = (
        await session.execute(
            select(OperatorSession.id, OperatorUser.id, OperatorUser.login_id)
            .join(OperatorUser, OperatorUser.id == OperatorSession.operator_user_id)
            .where(
                OperatorSession.token_hash == hash_token(credentials.credentials),
                OperatorSession.revoked_at.is_(None),
                OperatorSession.expires_at > clock.now(),
                OperatorUser.is_active.is_(True),
            )
        )
    ).one_or_none()
    if row is None:
        raise _unauthorized()
    session_id, operator_id, login_id = row
    return OperatorContext(operator_id=operator_id, login_id=login_id, session_id=session_id)


CurrentOperator = Annotated[OperatorContext, Depends(current_operator)]


async def get_data4library() -> AsyncIterator[Data4LibraryClient | None]:
    """갱신 한 번 동안만 쓰는 정보나루 연결. 키가 없으면 None이다."""
    settings = get_settings()
    key = settings.library_bigdata_key.get_secret_value() if settings.library_bigdata_key else ""
    if not key:
        yield None
        return
    async with httpx.AsyncClient(
        base_url=settings.data4library_base_url, timeout=REQUEST_TIMEOUT_SECONDS
    ) as http:
        yield Data4LibraryClient(http, key)


Data4Library = Annotated[Data4LibraryClient | None, Depends(get_data4library)]
