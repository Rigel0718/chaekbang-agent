"""운영 분석 평가의 정답. 분석 service를 부르지 않고 사본·대출·어린이 구분을 직접 센다.

정의는 분석 service와 같다(`app/library/services/analytics.py` 머리말): 소장 권수는 제적이 아닌
사본, 대출은 빌린 날이 기간 안이면 센다(제적 사본의 대출도), 대출 중·연체는 기준일 기준이다. 기간은
`resolve_period`의 날짜 규칙을 쓴다. 분야만은 서비스의 분석 빌더(`book_facts`의 분야 열)를 쓴다
(청구기호에서 KDC 주류를 읽는 규칙이 길다).

회원 집계(휴면·새 회원 수)는 지금 tool이 없는 "필요한 기능"의 참고값이다. 회원 값은 세지 않고 수만
낸다.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import Book
from app.core.config import get_settings
from app.features.children.models import Audience, LibraryBookAudience
from app.library.analytics.periods import CalendarPeriod, PeriodInput, RecentPeriod, resolve_period
from app.library.analytics.scope import FIELD, book_facts
from app.library.models.catalog import Holding, HoldingStatus, LibraryBook
from app.library.models.circulation import Loan, Member

PERIODS: dict[str, PeriodInput] = {
    "this_month": CalendarPeriod(kind="calendar", name="this_month"),
    "last_month": CalendarPeriod(kind="calendar", name="last_month"),
    "last_year": CalendarPeriod(kind="calendar", name="last_year"),
    "recent_3_months": RecentPeriod(kind="recent", count=3, unit="month"),
}
DORMANT_DAYS = 180  # "6개월 넘게 안 빌린 회원"


@dataclass(frozen=True)
class Answers:
    copies: int
    children_copies: int
    general_copies: int
    on_loan: int
    overdue: int
    this_month: int
    last_month: int
    last_year: int
    children_this_month: int
    busy_fields: tuple[str, ...]  # 최근 3개월 대출 1위 분야(동점 모두)
    top_titles: tuple[str, ...]  # 최근 3개월 가장 많이 빌린 책(동점 모두, 표시 도서명)
    top_loans: int
    dormant_members: int  # 필요한 기능 참고값
    new_members: int  # 필요한 기능 참고값


def _children(library_id: int):
    return exists().where(
        LibraryBookAudience.library_id == library_id,
        LibraryBookAudience.library_book_id == Holding.library_book_id,
        LibraryBookAudience.audience == Audience.CHILDREN,
    )


async def _copies(session: AsyncSession, library_id: int, *extra) -> int:
    return await session.scalar(
        select(func.count()).where(
            Holding.library_id == library_id, Holding.status != HoldingStatus.WITHDRAWN, *extra
        )
    )


async def _loans(session: AsyncSession, library_id: int, start: date, end: date, *extra) -> int:
    return await session.scalar(
        select(func.count())
        .select_from(Loan)
        .join(Holding, and_(Holding.id == Loan.holding_id, Holding.library_id == library_id))
        .where(Loan.library_id == library_id, Loan.loaned_on.between(start, end), *extra)
    )


def period_days(name: str, today: date) -> tuple[date, date]:
    """질문의 기간 이름 → 날짜. 기대 호출(`admin.py`)과 정답이 같은 날짜를 쓴다."""
    period = resolve_period(PERIODS[name], today)
    return period.start, period.end


def _top(rows: list[tuple[str, int]]) -> tuple[tuple[str, ...], int]:
    if not rows:
        return (), 0
    best = max(n for _, n in rows)
    return tuple(sorted({key for key, n in rows if n == best})), best


async def _busy_fields(session: AsyncSession, library_id: int, start: date, end: date):
    facts = book_facts(library_id, ())
    rows = await session.execute(
        select(facts.c[FIELD], func.count())
        .select_from(Loan)
        .join(Holding, and_(Holding.id == Loan.holding_id, Holding.library_id == library_id))
        .join(facts, facts.c.library_book_id == Holding.library_book_id)
        .where(Loan.library_id == library_id, Loan.loaned_on.between(start, end))
        .group_by(facts.c[FIELD])
    )
    return _top([(str(k), n) for k, n in rows])[0]


async def _top_titles(session: AsyncSession, library_id: int, start: date, end: date):
    title = func.coalesce(Book.title, LibraryBook.title)
    rows = await session.execute(
        select(LibraryBook.id, title, func.count())
        .select_from(Loan)
        .join(Holding, and_(Holding.id == Loan.holding_id, Holding.library_id == library_id))
        .join(LibraryBook, LibraryBook.id == Holding.library_book_id)
        .outerjoin(Book, Book.id == LibraryBook.book_id)
        .where(Loan.library_id == library_id, Loan.loaned_on.between(start, end))
        .group_by(LibraryBook.id, title)
    )
    found = [(f"{t}", n) for _, t, n in rows]
    return _top(found)


def _local_midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=ZoneInfo(get_settings().library_timezone))


async def dormant_members(session: AsyncSession, library_id: int, today: date) -> int:
    """가입한 지 180일이 넘었고 기준일 전 180일 안에 빌린 적이 없는 회원 수."""
    since = today - timedelta(days=DORMANT_DAYS)
    recent = exists().where(
        Loan.library_id == library_id, Loan.member_id == Member.id, Loan.loaned_on > since
    )
    return await session.scalar(
        select(func.count()).where(
            Member.library_id == library_id,
            Member.created_at < _local_midnight(since),
            ~recent,
        )
    )


async def new_members(session: AsyncSession, library_id: int, today: date) -> int:
    """이번 달(1일~기준일) 가입한 회원 수."""
    start = _local_midnight(today.replace(day=1))
    end = _local_midnight(today + timedelta(days=1))
    return await session.scalar(
        select(func.count()).where(
            Member.library_id == library_id, Member.created_at >= start, Member.created_at < end
        )
    )


async def compute(session: AsyncSession, library_id: int, today: date) -> Answers:
    copies = await _copies(session, library_id)
    children = await _copies(session, library_id, _children(library_id))
    active = await session.execute(
        select(
            func.count().filter(Loan.returned_on.is_(None)),
            func.count().filter(Loan.returned_on.is_(None), Loan.due_on < today),
        ).where(Loan.library_id == library_id)
    )
    on_loan, overdue = active.one()
    this_month = period_days("this_month", today)
    recent = period_days("recent_3_months", today)
    top_titles, top_loans = await _top_titles(session, library_id, *recent)
    return Answers(
        copies=copies,
        children_copies=children,
        general_copies=copies - children,
        on_loan=on_loan,
        overdue=overdue,
        this_month=await _loans(session, library_id, *this_month),
        last_month=await _loans(session, library_id, *period_days("last_month", today)),
        last_year=await _loans(session, library_id, *period_days("last_year", today)),
        children_this_month=await _loans(session, library_id, *this_month, _children(library_id)),
        busy_fields=await _busy_fields(session, library_id, *recent),
        top_titles=top_titles,
        top_loans=top_loans,
        dormant_members=await dormant_members(session, library_id, today),
        new_members=await new_members(session, library_id, today),
    )
