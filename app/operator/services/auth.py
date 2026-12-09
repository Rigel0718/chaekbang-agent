"""운영자 로그인·로그아웃과 계정 만들기. 직원 인증 코드를 거치지 않는다."""

from datetime import timedelta
from typing import NoReturn

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AuthenticationError, ConflictError, LimitExceededError
from app.core.login_limit import LOCKED_MESSAGE, OPERATOR_LOGIN_LIMITER
from app.core.security import hash_password, hash_token, new_token, verify_dummy, verify_password
from app.operator.models import OperatorSession, OperatorUser

INVALID_LOGIN = "아이디나 비밀번호를 확인해 주세요."


async def login(session: AsyncSession, login_id: str, password: str) -> tuple[str, OperatorSession]:
    """(토큰 원문, 세션). 실패 사유와 상관없이 같은 메시지의 AuthenticationError.

    연속 실패 제한은 직원 로그인과 같은 규칙이고 기록만 따로 센다(`app/core/login_limit.py`).
    """
    OPERATOR_LOGIN_LIMITER.check(login_id)
    OPERATOR_LOGIN_LIMITER.record_attempt(login_id)
    user = await session.scalar(select(OperatorUser).where(OperatorUser.login_id == login_id))
    if user is None:
        verify_dummy(password)
        _fail(login_id)
    if not verify_password(password, user.password_hash) or not user.is_active:
        _fail(login_id)
    OPERATOR_LOGIN_LIMITER.clear(login_id)

    token = new_token()
    row = OperatorSession(
        operator_user_id=user.id,
        token_hash=hash_token(token),
        expires_at=clock.now() + timedelta(hours=get_settings().operator_token_hours),
    )
    session.add(row)
    await session.commit()
    return token, row


def _fail(login_id: str) -> NoReturn:
    if OPERATOR_LOGIN_LIMITER.is_locked(login_id):
        raise LimitExceededError(LOCKED_MESSAGE)
    raise AuthenticationError(INVALID_LOGIN)


async def logout(session: AsyncSession, session_id: int) -> None:
    await session.execute(
        update(OperatorSession)
        .where(OperatorSession.id == session_id, OperatorSession.revoked_at.is_(None))
        .values(revoked_at=clock.now())
    )
    await session.commit()


async def ensure_available(session: AsyncSession, login_id: str) -> None:
    """같은 로그인 아이디의 운영자 계정이 이미 있으면 ConflictError. 쓰지 않는다."""
    if await session.scalar(select(OperatorUser.id).where(OperatorUser.login_id == login_id)):
        raise ConflictError(f"이미 쓰는 운영자 아이디예요: {login_id}")


async def create_operator(session: AsyncSession, login_id: str, password: str) -> OperatorUser:
    """사용 중인 운영자 계정 하나를 만들고 커밋한다. 운영자 스크립트만 부른다."""
    await ensure_available(session, login_id)
    user = OperatorUser(login_id=login_id, password_hash=hash_password(password))
    session.add(user)
    await session.commit()
    return user
