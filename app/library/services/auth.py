"""로그인·로그아웃과 내 정보."""

from datetime import datetime, timedelta
from typing import NoReturn

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AuthenticationError, LimitExceededError
from app.core.login_limit import LOCKED_MESSAGE, STAFF_LOGIN_LIMITER
from app.core.security import hash_token, new_token, verify_dummy, verify_password
from app.library.models.library import Library, StaffRole, StaffSession, StaffUser

INVALID_LOGIN = "아이디나 비밀번호를 확인해 주세요."


def token_lifetime(role: StaffRole) -> timedelta:
    settings = get_settings()
    hours = settings.admin_token_hours if role == StaffRole.ADMIN else settings.kiosk_token_hours
    return timedelta(hours=hours)


async def login(
    session: AsyncSession, login_id: str, password: str
) -> tuple[str, StaffUser, datetime]:
    """(토큰 원문, 계정, 만료 시각). 실패 사유와 상관없이 같은 메시지의 AuthenticationError.

    같은 아이디의 연속 실패가 상한에 닿으면 LimitExceededError(막힌 동안은 비밀번호를 보지 않는다).
    시도는 계정을 읽기 전에 세고 성공하면 지운다(`app/core/login_limit.py`).
    """
    STAFF_LOGIN_LIMITER.check(login_id)
    STAFF_LOGIN_LIMITER.record_attempt(login_id)
    user = await session.scalar(select(StaffUser).where(StaffUser.login_id == login_id))
    if user is None:
        verify_dummy(password)
        _fail(login_id)
    if not verify_password(password, user.password_hash) or not user.is_active:
        _fail(login_id)
    STAFF_LOGIN_LIMITER.clear(login_id)

    token = new_token()
    expires_at = clock.now() + token_lifetime(user.role)
    session.add(
        StaffSession(
            library_id=user.library_id,
            staff_user_id=user.id,
            token_hash=hash_token(token),
            expires_at=expires_at,
        )
    )
    await session.commit()
    return token, user, expires_at


def _fail(login_id: str) -> NoReturn:
    if STAFF_LOGIN_LIMITER.is_locked(login_id):
        raise LimitExceededError(LOCKED_MESSAGE)
    raise AuthenticationError(INVALID_LOGIN)


async def logout(session: AsyncSession, session_id: int) -> None:
    await session.execute(
        update(StaffSession)
        .where(StaffSession.id == session_id, StaffSession.revoked_at.is_(None))
        .values(revoked_at=clock.now())
    )
    await session.commit()


async def revoke_all_sessions(session: AsyncSession, library_id: int, staff_id: int) -> None:
    """계정의 열린 세션을 모두 끊는다 (비밀번호 변경 시). 커밋은 호출한 쪽이 한다."""
    await session.execute(
        update(StaffSession)
        .where(
            StaffSession.library_id == library_id,
            StaffSession.staff_user_id == staff_id,
            StaffSession.revoked_at.is_(None),
        )
        .values(revoked_at=clock.now())
    )


async def me(session: AsyncSession, library_id: int, staff_id: int) -> tuple[StaffUser, Library]:
    row = (
        await session.execute(
            select(StaffUser, Library)
            .join(Library, Library.id == StaffUser.library_id)
            .where(StaffUser.id == staff_id, StaffUser.library_id == library_id)
        )
    ).one()
    return row[0], row[1]
