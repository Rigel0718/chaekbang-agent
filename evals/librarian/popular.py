"""전국 인기 시나리오의 준비: 표본의 ISBN으로 저장된 순위를 넣거나 비운다.

실제 순위가 아니다(`add-national-popular-books`). 표본의 책을 ISBN 순서로 두 묶음에 똑같이 넣어,
어느 책이 나올지는 책 범위(어린이 도서인지)가 정하게 한다. 평가 트랜잭션과 함께 되돌린다.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.external.data4library.parsing import PopularLoans
from app.central.models import LoanAgeGroup
from app.central.popular_loans import replace_rankings
from app.core import clock
from app.library.models.catalog import LibraryBook


async def setup_popular(session: AsyncSession, library_id: int, stored: bool) -> None:
    isbns: tuple[str, ...] = ()
    if stored:
        rows = await session.scalars(
            select(LibraryBook.isbn)
            .where(LibraryBook.library_id == library_id, LibraryBook.isbn.is_not(None))
            .distinct()
            .order_by(LibraryBook.isbn)
        )
        isbns = tuple(rows)
    ranking = PopularLoans(isbns, (None,) * len(isbns))
    await replace_rankings(session, dict.fromkeys(LoanAgeGroup, ranking), clock.today())
    await session.commit()
