"""운영자 테스트 도우미: 운영자 계정·세션을 직접 만든다."""

from datetime import timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.security import hash_password, hash_token, new_token
from tests.helpers import TEST_PASSWORD, insert


async def add_operator(
    session: AsyncSession,
    login_id: str = "ops",
    password: str = TEST_PASSWORD,
    **overrides: Any,
) -> Any:
    values = {"login_id": login_id, "password_hash": hash_password(password)}
    values.update(overrides)
    return await insert(session, "operator_users", **values)


async def add_operator_session(
    session: AsyncSession, operator: Any, *, expires_in: timedelta = timedelta(hours=1)
) -> str:
    """운영자 세션을 직접 만들고 토큰 원문을 돌려준다."""
    token = new_token()
    await insert(
        session,
        "operator_sessions",
        operator_user_id=operator["id"],
        token_hash=hash_token(token),
        expires_at=clock.now() + expires_in,
    )
    return token
