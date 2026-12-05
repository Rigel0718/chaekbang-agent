"""회원(기관마다 10명)과 대출(기관마다) 시드.

대출 날짜는 시드를 실행한 날 기준으로 만든다. 연체 대출이 항상 연체로 보이게 하기 위해서다.
"""

import random
from datetime import date, timedelta

from faker import Faker
from sqlalchemy import exists, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.library.models.catalog import Holding, HoldingStatus
from app.library.models.circulation import Loan, Member
from app.seed.library import LIBRARIES, SeedLibrary

MEMBERS_PER_LIBRARY = 10
# 앞의 회원에게만 가상의 휴대폰 번호를 준다(회원 로그인 확인용). 나머지는 번호가 없다.
MEMBERS_WITH_PHONE = 7
RETURNED, ACTIVE, OVERDUE = 5, 5, 3


def seed_phone(library_no: int, n: int) -> str:
    """기관 안에서 겹치지 않는 가상의 번호: 010-0000-<기관 번호><회원 순번 3자리>."""
    return f"0100000{library_no}{n:03d}"


async def seed_members(
    session: AsyncSession, seed: int, library_ids: dict[str, int]
) -> dict[str, tuple[int, int]]:
    fake = Faker("ko_KR")
    fake.seed_instance(seed + 100)
    rows = [
        {
            "library_id": library_ids[lib.key],
            "member_number": f"M{n:04d}",
            "name": fake.name(),
            "phone": seed_phone(library_no, n) if n <= MEMBERS_WITH_PHONE else None,
        }
        for library_no, lib in enumerate(LIBRARIES, start=1)
        for n in range(1, MEMBERS_PER_LIBRARY + 1)
    ]
    result = await session.execute(
        insert(Member)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["library_id", "member_number"])
        .returning(Member.id)
    )
    created = len(result.all())
    return {"members": (created, len(rows) - created)}


async def seed_loans(
    session: AsyncSession, seed: int, library_ids: dict[str, int], today: date
) -> dict[str, tuple[int, int]]:
    """기관마다 대출이 하나도 없을 때만 만든다: 반납 5, 대출 중 5, 연체 3."""
    created = skipped = 0
    for index, lib in enumerate(LIBRARIES):
        made = await _seed_library_loans(session, seed + index, lib, library_ids[lib.key], today)
        created += made
        skipped += RETURNED + ACTIVE + OVERDUE - made
    return {"loans": (created, skipped)}


async def _seed_library_loans(
    session: AsyncSession, seed: int, lib: SeedLibrary, library_id: int, today: date
) -> int:
    """만든 대출 수. 그 기관에 대출이 이미 있으면 0."""
    if await session.scalar(select(exists().where(Loan.library_id == library_id))):
        return 0

    rng = random.Random(seed + 200)
    holdings = list(
        await session.scalars(
            select(Holding.id)
            .where(Holding.library_id == library_id, Holding.status == HoldingStatus.AVAILABLE)
            .order_by(Holding.accession_number)
        )
    )
    members = list(
        await session.scalars(
            select(Member.id).where(Member.library_id == library_id).order_by(Member.member_number)
        )
    )
    picked = rng.sample(holdings, RETURNED + ACTIVE + OVERDUE)
    returned, active, overdue = (
        picked[:RETURNED],
        picked[RETURNED : RETURNED + ACTIVE],
        picked[RETURNED + ACTIVE :],
    )
    days = lib.default_loan_days

    rows = []
    for holding_id in returned:
        loaned = today - timedelta(days=rng.randrange(20, 60))
        rows.append(
            (
                holding_id,
                loaned,
                loaned + timedelta(days=days),
                loaned + timedelta(days=rng.randrange(3, days)),
            )
        )
    for holding_id in active:
        loaned = today - timedelta(days=rng.randrange(0, days - 1))
        rows.append((holding_id, loaned, loaned + timedelta(days=days), None))
    for holding_id in overdue:
        loaned = today - timedelta(days=rng.randrange(days + 2, days + 20))
        rows.append((holding_id, loaned, loaned + timedelta(days=days), None))

    await session.execute(
        insert(Loan).values(
            [
                {
                    "library_id": library_id,
                    "holding_id": holding_id,
                    "member_id": rng.choice(members),
                    "loaned_on": loaned,
                    "due_on": due,
                    "returned_on": returned_on,
                }
                for holding_id, loaned, due, returned_on in rows
            ]
        )
    )
    await session.execute(
        update(Holding).where(Holding.id.in_(active + overdue)).values(status=HoldingStatus.ON_LOAN)
    )
    return len(rows)
