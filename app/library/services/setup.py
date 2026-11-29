"""새 기관 들이기 service. 운영자 스크립트(`scripts/create_library.py`)만 부른다.

기관 API에는 이 경로가 없다. 기관, 관리자·키오스크 계정, 도서관 안내 처음 값을 한 트랜잭션으로
만든다. 비밀번호 원문은 해시만 저장하고 돌려주지 않는다.
"""

from dataclasses import dataclass
from datetime import time

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.core.security import hash_password
from app.library.models.library import Library, LibraryType, LoanMode, StaffRole, StaffUser
from app.library.schemas.guide import GuideUpdate, SpanIn
from app.library.schemas.staff import StaffCreate
from app.library.services.guide import replace_guide

DEFAULT_LOAN_DAYS = 14
# 운영 시간 처음 값: 화–토 10:00–18:00, 일·월요일 정기 휴관, 공휴일 휴관.
# 관리자가 PUT /library/guide로 고친다. 대표 연락처·대출 권수·자유 항목은 비워 둔다
# (담당자 개인 번호가 들어가지 않게).
INITIAL_OPEN_WEEKDAYS = range(1, 6)  # 0=월요일 … 6=일요일
INITIAL_OPENS_AT = time(10)
INITIAL_CLOSES_AT = time(18)


def initial_guide() -> GuideUpdate:
    return GuideUpdate(
        closed_on_public_holidays=True,
        hours=[
            SpanIn(weekday=d, opens_at=INITIAL_OPENS_AT, closes_at=INITIAL_CLOSES_AT)
            for d in INITIAL_OPEN_WEEKDAYS
        ],
    )


def login_ids(prefix: str) -> tuple[str, str]:
    """(관리자, 키오스크) 로그인 아이디."""
    return f"{prefix}-{StaffRole.ADMIN.value}", f"{prefix}-{StaffRole.KIOSK.value}"


@dataclass(frozen=True)
class CreatedLibrary:
    library_id: int
    name: str
    admin_login_id: str
    kiosk_login_id: str


async def ensure_available(session: AsyncSession, *, name: str, prefix: str) -> None:
    """이름이나 로그인 아이디가 이미 있으면 ConflictError. 쓰지 않는다."""
    if await session.scalar(select(Library.id).where(Library.name == name)):
        raise ConflictError(f"같은 이름의 기관이 이미 있어요: {name}")
    taken = (
        await session.scalars(
            select(StaffUser.login_id).where(
                or_(*(StaffUser.login_id == login_id for login_id in login_ids(prefix)))
            )
        )
    ).all()
    if taken:
        raise ConflictError(f"이미 쓰는 로그인 아이디예요: {', '.join(sorted(taken))}")


async def create_library(
    session: AsyncSession,
    *,
    name: str,
    loan_mode: LoanMode,
    prefix: str,
    admin_password: str,
    kiosk_password: str,
    loan_days: int = DEFAULT_LOAN_DAYS,
) -> CreatedLibrary:
    """기관·계정 둘·안내 처음 값을 한 트랜잭션으로 만들고 커밋한다.

    겹치면 ConflictError이고 아무것도 쓰지 않는다. 비밀번호 규칙(8자 이상)은 계정 스키마가 검사한다.
    """
    admin_id, kiosk_id = login_ids(prefix)
    accounts = [
        StaffCreate(login_id=admin_id, password=admin_password, role=StaffRole.ADMIN),
        StaffCreate(login_id=kiosk_id, password=kiosk_password, role=StaffRole.KIOSK),
    ]
    guide = initial_guide()
    await ensure_available(session, name=name, prefix=prefix)

    # 기관·계정은 flush만 한다. 안내 바꾸기 service가 마지막에 한 번 커밋해 셋이 한 트랜잭션이다.
    library = Library(
        name=name, type=LibraryType.SMALL_LIBRARY, loan_mode=loan_mode, default_loan_days=loan_days
    )
    session.add(library)
    try:
        await session.flush()
        session.add_all(
            StaffUser(
                library_id=library.id,
                login_id=account.login_id,
                password_hash=hash_password(account.password),
                role=account.role,
            )
            for account in accounts
        )
        await session.flush()
    except IntegrityError as exc:  # 확인과 쓰기 사이에 겹친 경우
        await session.rollback()
        raise ConflictError("같은 이름의 기관이나 로그인 아이디가 이미 있어요.") from exc
    library_id = library.id
    await replace_guide(session, library_id, guide)
    return CreatedLibrary(library_id, name, admin_id, kiosk_id)
