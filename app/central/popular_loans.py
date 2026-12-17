"""전국 인기 순위: 정보나루 인기대출도서를 연령 묶음 둘로 저장하고 읽는다.

- 갱신(`refresh`)은 운영자가 현황판의 버튼이나 `scripts/refresh_popular_books.py`로 돌린다.
  두 묶음을 모두 받은 뒤 한 트랜잭션에서 통째로 바꾸고, 어느 단계에서 실패해도 이전 순위가 남는다.
  한 번에 하나만 돌고, 스스로 다시 부르지 않는다.
- 조회(`StoredLoanSignals`)는 추천이 쓰는 대출 신호의 모양(`LoanSignals`)이다. 어느 책을 기관이
  가졌고 추천할 수 있는지는 여기서 모른다. 기관 공통의 `held_ranking`이 거른다.
- 순위표를 통째로 내보내는 API는 두지 않는다(정보나루 이용 조건, `docs/data-sources.md`).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.external.data4library.client import Data4LibraryClient, popular_loans
from app.central.external.data4library.definitions import AGE_ALL, AGE_CHILDREN
from app.central.external.data4library.parsing import PopularLoans
from app.central.models import LoanAgeGroup, NationalPopularLoan
from app.core import clock

POPULAR_PERIOD_DAYS = 365  # 어제까지. 손으로 갱신하므로 조금 늦어도 덜 낡는 쪽이다
POPULAR_DEPTH = 2000  # 묶음마다 받는 순위
MIN_POPULAR_BOOKS = 1600  # 정리한 권수가 이보다 적으면 잘린 응답으로 본다
STORED_AGES = (AGE_ALL, AGE_CHILDREN)
SOURCE_LABEL = "국립중앙도서관 도서관 정보나루"
# 갱신 하나만 돌게 하는 DB 잠금의 번호. 버튼과 스크립트가 같은 잠금을 쓴다
REFRESH_LOCK = 7_220_261_217


class TooFewBooks(Exception):
    """정리한 순위가 너무 적다. 이전 순위를 그대로 둔다."""

    def __init__(self, age_group: LoanAgeGroup, count: int) -> None:
        super().__init__(f"{age_group.value}: {count}권(최소 {MIN_POPULAR_BOOKS}권)")
        self.age_group = age_group
        self.count = count


class RefreshRunning(Exception):
    """다른 갱신이 도는 중이다."""


class ReceivedToday(Exception):
    """오늘 받은 순위가 있다. 기간이 어제까지라 다시 받아도 같은 순위다."""


@dataclass(frozen=True)
class GroupStatus:
    age_group: LoanAgeGroup
    count: int
    received_on: date


async def refresh(
    session: AsyncSession, client: Data4LibraryClient, *, once_a_day: bool = False
) -> list[GroupStatus]:
    """두 묶음을 받아 통째로 바꾸고 확정한다. 정보나루를 묶음마다 한 번 부른다.

    once_a_day면 오늘 받은 순위가 있을 때 부르지 않는다(ReceivedToday). 다른 갱신이 돌고 있으면
    RefreshRunning이다. SourceStopped(외부 오류)와 TooFewBooks는 순위를 건드리기 전에 난다.
    잠금은 트랜잭션에 묶여 있어 확정하거나 되돌리면 풀린다.
    """
    try:
        if not await session.scalar(select(func.pg_try_advisory_xact_lock(REFRESH_LOCK))):
            raise RefreshRunning
        if once_a_day and any(g.received_on == clock.today() for g in await status(session)):
            raise ReceivedToday
        await _receive_and_replace(session, client)
        await session.commit()
    except BaseException:
        await session.rollback()
        raise
    return await status(session)


async def _receive_and_replace(session: AsyncSession, client: Data4LibraryClient) -> None:
    today = clock.today()
    start, end = today - timedelta(days=POPULAR_PERIOD_DAYS), today - timedelta(days=1)
    received: dict[LoanAgeGroup, PopularLoans] = {}
    for age in STORED_AGES:
        group = LoanAgeGroup(age.key)
        found = await popular_loans(client, age, start, end, POPULAR_DEPTH)
        if len(found.isbns) < MIN_POPULAR_BOOKS:
            raise TooFewBooks(group, len(found.isbns))
        received[group] = found
    await replace_rankings(session, received, today)


async def replace_rankings(
    session: AsyncSession, rankings: dict[LoanAgeGroup, PopularLoans], received_on: date
) -> None:
    """저장된 순위를 모두 지우고 새로 넣는다. 확정은 부르는 쪽이 한다."""
    await session.execute(delete(NationalPopularLoan))
    rows = [
        {
            "age_group": group,
            "rank": rank,
            "isbn": isbn,
            "loan_count": loan_count,
            "received_on": received_on,
        }
        for group, found in rankings.items()
        for rank, (isbn, loan_count) in enumerate(
            zip(found.isbns, found.loan_counts, strict=True), start=1
        )
    ]
    if rows:
        await session.execute(insert(NationalPopularLoan), rows)


async def status(session: AsyncSession) -> list[GroupStatus]:
    """묶음마다 저장된 권수와 받은 날짜. 저장된 순위가 없으면 빈 목록이다."""
    rows = await session.execute(
        select(
            NationalPopularLoan.age_group,
            func.count(),
            func.max(NationalPopularLoan.received_on),
        )
        .group_by(NationalPopularLoan.age_group)
        .order_by(NationalPopularLoan.age_group)
    )
    return [GroupStatus(group, count, received_on) for group, count, received_on in rows]


async def source_text(session: AsyncSession) -> str | None:
    """화면에 보일 출처와 기준 월. 두 묶음은 늘 함께 바뀌어 받은 날짜가 같다."""
    received_on = await session.scalar(select(func.max(NationalPopularLoan.received_on)))
    if received_on is None:
        return None
    return f"{SOURCE_LABEL} ({received_on.year}년 {received_on.month}월 기준)"


class StoredLoanSignals:
    """저장된 대출 신호. 함께 대출은 저장하지 않아 늘 비어 있다(`add-loan-signal-store` 보류)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def co_loans(self, isbn: str, kind: str = "") -> Sequence[str]:
        return ()

    async def popular(self, age_group: str) -> Sequence[str]:
        """묶음의 ISBN을 순위 순서로. 받은 지 오래됐어도 준다."""
        rows = await self._session.scalars(
            select(NationalPopularLoan.isbn)
            .where(NationalPopularLoan.age_group == LoanAgeGroup(age_group))
            .order_by(NationalPopularLoan.rank)
        )
        return rows.all()
