"""회원 service. 개인정보는 회원번호, 이름, 선택 전화번호만 다룬다(전화번호는 검색에 쓰지 않음)."""

import re
from enum import StrEnum

from sqlalchemy import Numeric, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.errors import ConflictError
from app.core.tenancy import get_owned
from app.library.models.book_request import BookRequest, BookRequestStatus
from app.library.models.circulation import Loan, Member
from app.library.models.library import Library
from app.library.schemas.circulation import (
    MemberActivity,
    MemberActivityLoan,
    MemberActivityRequest,
    MemberCreate,
    MemberUpdate,
)

LABEL = "회원"
FIRST_NUMBER = "M0001"  # 끝이 숫자인 회원번호가 없을 때(첫 회원 포함)
NUMBER_MAX_LENGTH = 50  # members.member_number 길이
_TRAILING_DIGITS = re.compile(r"(\d+)$")


class MemberSort(StrEnum):
    NUMBER = "number"  # 회원번호(글자) 순, 기본
    RECENT = "recent"  # 최근 등록 순
    OVERDUE = "overdue"  # 연체 권수가 많은 순, 같으면 회원번호 순


def _duplicate(member_number: str) -> ConflictError:
    return ConflictError(f"이미 쓰는 회원번호예요: {member_number}")


def _duplicate_phone() -> ConflictError:
    return ConflictError("이미 쓰는 전화번호예요.")  # 받은 번호를 메시지에 넣지 않는다


async def _phone_taken(
    session: AsyncSession, library_id: int, phone: str, *, except_id: int | None = None
) -> bool:
    query = select(Member.id).where(Member.library_id == library_id, Member.phone == phone)
    if except_id is not None:
        query = query.where(Member.id != except_id)
    return await session.scalar(query) is not None


def following_number(number: str | None) -> str:
    """끝 숫자에 1을 더하고 같은 자릿수로 0을 채운다(넘치면 한 자리 는다). 없으면 처음 번호."""
    if number is None:
        return FIRST_NUMBER
    match = _TRAILING_DIGITS.search(number)
    assert match is not None  # 끝이 숫자인 번호만 고른다
    digits = match.group(1)
    return number[: match.start()] + str(int(digits) + 1).zfill(len(digits))


async def next_member_number(session: AsyncSession, library_id: int) -> str:
    """그 기관에서 끝 숫자의 값이 가장 큰 회원번호(같으면 최근 등록)를 따라 다음 번호를 만든다.

    글자 순이 아니라 값으로 고른다(M9 < M10). 끝이 숫자가 아닌 번호는 세지 않는다.
    고른 번호의 값이 최대라 만든 번호가 이미 있을 수 없다. 겹치는 것은 동시 등록뿐이고,
    부르는 쪽이 기관 행을 잠가 막는다.
    """
    trailing = func.substring(Member.member_number, r"(\d+)$")
    query = (
        select(Member.member_number)
        .where(Member.library_id == library_id, trailing.is_not(None))
        .order_by(trailing.cast(Numeric).desc(), Member.created_at.desc(), Member.id.desc())
        .limit(1)
    )
    return following_number(await session.scalar(query))


async def _lock_library(session: AsyncSession, library_id: int) -> None:
    """같은 기관의 자동 번호 등록을 한 줄로 세운다(트랜잭션 끝에 풀림)."""
    await session.execute(select(Library.id).where(Library.id == library_id).with_for_update())


async def create_member(session: AsyncSession, library_id: int, data: MemberCreate) -> Member:
    """회원번호가 없으면 기관 행을 잠그고 다음 번호를 매긴다. 넣은 번호는 잠그지 않는다."""
    number = data.member_number
    if number is None:
        await _lock_library(session, library_id)
        number = await next_member_number(session, library_id)
        if len(number) > NUMBER_MAX_LENGTH:
            await session.rollback()
            raise ConflictError("회원번호를 직접 넣어 주세요.")
    else:
        exists_query = select(Member.id).where(
            Member.library_id == library_id, Member.member_number == number
        )
        if await session.scalar(exists_query) is not None:
            raise _duplicate(number)
    if data.phone is not None and await _phone_taken(session, library_id, data.phone):
        await session.rollback()  # 자동 번호면 기관 행 잠금을 푼다
        raise _duplicate_phone()
    member = Member(library_id=library_id, **data.model_dump(exclude={"member_number"}))
    member.member_number = number
    session.add(member)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        # 동시 요청으로 같은 번호가 먼저 들어간 경우만 여기까지 온다. 아니면 회원번호 중복이다.
        if data.phone is not None and await _phone_taken(session, library_id, data.phone):
            raise _duplicate_phone() from exc
        raise _duplicate(number) from exc
    await session.refresh(member)
    return member


async def get_member(session: AsyncSession, library_id: int, member_id: int) -> Member:
    return await get_owned(session, Member, library_id, member_id, label=LABEL)


async def list_members(
    session: AsyncSession,
    library_id: int,
    *,
    limit: int,
    offset: int,
    q: str | None = None,
    sort: MemberSort = MemberSort.NUMBER,
) -> tuple[list[tuple[Member, int, int]], int]:
    """q가 있으면 이름이나 회원번호에 q가 들어간 회원만. 줄마다 (회원, 대출 중, 연체) 수.

    반납 안 된 대출을 회원별로 센 부분 쿼리를 기관까지 맞춰 한 번에 붙인다.
    """
    where = [Member.library_id == library_id]
    if q:
        pattern = f"%{q}%"
        where.append(or_(Member.name.ilike(pattern), Member.member_number.ilike(pattern)))
    total = await session.scalar(select(func.count()).select_from(Member).where(*where))
    counts = (
        select(
            Loan.member_id,
            func.count().label("active"),
            func.count().filter(Loan.due_on < clock.today()).label("overdue"),
        )
        .where(Loan.library_id == library_id, Loan.returned_on.is_(None))
        .group_by(Loan.member_id)
        .subquery()
    )
    active = func.coalesce(counts.c.active, 0)
    overdue = func.coalesce(counts.c.overdue, 0)
    order = {
        MemberSort.NUMBER: (Member.member_number, Member.id),
        MemberSort.RECENT: (Member.created_at.desc(), Member.id.desc()),
        MemberSort.OVERDUE: (overdue.desc(), Member.member_number, Member.id),
    }[sort]
    rows = await session.execute(
        select(Member, active, overdue)
        .outerjoin(counts, counts.c.member_id == Member.id)
        .where(*where)
        .order_by(*order)
        .limit(limit)
        .offset(offset)
    )
    return [(member, a, o) for member, a, o in rows], total or 0


async def get_member_activity(
    session: AsyncSession, library_id: int, member_id: int
) -> MemberActivity:
    """회원 한 명의 지금 이용: 반납 안 된 대출(반납 예정일 순)과 처리 전 희망도서(최근 순)뿐.

    반납한 대출과 닫힌 신청은 읽지 않는다. 다른 기관 회원은 404.
    """
    await get_member(session, library_id, member_id)
    today = clock.today()
    loans = await session.scalars(
        select(Loan)
        .where(
            Loan.library_id == library_id,
            Loan.member_id == member_id,
            Loan.returned_on.is_(None),
        )
        .order_by(Loan.due_on, Loan.id)
    )
    requests = await session.scalars(
        select(BookRequest)
        .where(
            BookRequest.library_id == library_id,
            BookRequest.member_id == member_id,
            BookRequest.status == BookRequestStatus.REQUESTED,
        )
        .order_by(BookRequest.created_at.desc(), BookRequest.id.desc())
    )
    return MemberActivity(
        loans=[
            MemberActivityLoan(
                title=loan.holding.library_book.shown("title"),
                accession_number=loan.holding.accession_number,
                due_on=loan.due_on,
                overdue_days=max(0, (today - loan.due_on).days),
            )
            for loan in loans.unique()
        ],
        book_requests=[
            MemberActivityRequest(title=r.title, author=r.author, created_at=r.created_at)
            for r in requests
        ],
    )


async def update_member(
    session: AsyncSession, library_id: int, member_id: int, data: MemberUpdate
) -> Member:
    member = await get_member(session, library_id, member_id)
    changes = data.changes()
    phone = changes.get("phone")
    if phone is not None and await _phone_taken(session, library_id, phone, except_id=member.id):
        raise _duplicate_phone()
    for field, value in changes.items():
        setattr(member, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _duplicate_phone() from exc
    await session.refresh(member)
    return member


async def delete_member(session: AsyncSession, library_id: int, member_id: int) -> None:
    """반납 안 된 대출이 있으면 거부한다. 반납된 기록만 있으면 그 기록의 회원 연결을 끊고 지운다.

    사본과 날짜는 대출 통계를 위해 남기고, 탈퇴한 이용자는 대출 기록에서 알아볼 수 없게 한다.
    희망도서 신청은 상태와 상관없이 남기고 회원 연결만 끊는다(구매 근거).
    """
    member = await get_member(session, library_id, member_id)
    has_active = await session.scalar(
        select(
            exists().where(
                Loan.library_id == library_id,
                Loan.member_id == member_id,
                Loan.returned_on.is_(None),
            )
        )
    )
    if has_active:
        raise ConflictError("반납하지 않은 책이 있는 회원은 삭제할 수 없어요.")
    await session.execute(
        update(Loan)
        .where(Loan.library_id == library_id, Loan.member_id == member_id)
        .values(member_id=None)
    )
    await session.execute(
        update(BookRequest)
        .where(BookRequest.library_id == library_id, BookRequest.member_id == member_id)
        .values(member_id=None)
    )
    await session.delete(member)
    await session.commit()
