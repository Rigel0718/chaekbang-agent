"""평가용 도서의 가상 회원과 대출: uv run python -m evals.bench.members

평가 기관 셋마다 가상 회원(소장 권수에 비례해 100~300명)을 다섯 유형으로 만들고, 기준일 전
12개월의 대출 기록을 유형 규칙으로 만든다. 운영 에이전트의 분석·연체 질문과 회원 로그인을
실제 규모 소장 도서에서 평가하려는 자료다.

- 서비스의 `create_loan`은 오늘 날짜로만 빌리므로 쓰지 않고 `Member`·`Loan` 행을 직접 넣는다.
  반납 예정일(대출일 + 기관 기본 대출 기간)과 연체 판단(`loans.is_overdue`)은 서비스와 같다.
- 이름 `벤치회원 NNNN`, 전화 `0100000NNNN`. 실제 사람 값은 없다.
- 같은 씨앗 값·기준일·도서 목록이면 결과가 같다. 날이 지나면 대출 중인 책이 연체로 바뀌므로
  평가 때 기준일을 같이 적는다. 회원번호별 유형은 `data/members.json`에 남긴다.
- 어린이 도서 위주 회원은 어린이 분류(`evals.bench.children`) 뒤에 돌려야 의미가 있다.

**벤치용 데이터베이스(`chaekbang_bench`)에만 쓴다.** 외부 호출이 없다.
종료 코드: 0 완료, 1 전제 조건(벤치용 DB가 아님, 평가 기관 없음, 회원이 이미 있음, DB 연결).
"""

import argparse
import asyncio
import json
import random
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from pathlib import Path

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core import clock
from app.core.config import get_settings
from app.features.children.models import Audience, LibraryBookAudience
from app.library.models.catalog import Holding, HoldingStatus, LibraryBook
from app.library.models.circulation import BasketItem, Loan, Member, MemberSession
from app.library.models.library import Library
from app.seed.runner import CONNECT_TIMEOUT_SECONDS, SeedPreconditionError, check_migrations
from evals.bench.common import DATA_DIR, EXIT_OK, EXIT_PRECONDITION
from evals.bench.embed import bench_libraries
from evals.bench.enrich import EVAL_CODES
from evals.bench.load import BENCH_DATABASE, DB_HINT, WrongDatabaseError, bench_url, check_database

TYPES_NAME = "members.json"
DEFAULT_SEED = 20261211
BOOKS_PER_MEMBER = 60
MIN_MEMBERS, MAX_MEMBERS = 100, 300
WINDOW_DAYS = 365  # 기준일 전 12개월
MONTH_DAYS = 30
DORMANT_FROM, DORMANT_TO = 365, 213  # 휴면 대출은 기준일 7~12개월 전
CHILDREN_SHARE = 0.8
PICK_TRIES = 50


class MemberType(StrEnum):
    NEW = "new"  # 신규
    REGULAR = "regular"  # 꾸준히 빌림
    OVERDUE = "overdue"  # 지금 연체 중
    REPEAT_LATE = "repeat_late"  # 연체 반복
    DORMANT = "dormant"  # 휴면


# 꾸준히 빌림은 남는 수를 받으므로 비율에서 뺀다.
SHARES = {
    MemberType.NEW: 0.15,
    MemberType.OVERDUE: 0.10,
    MemberType.REPEAT_LATE: 0.10,
    MemberType.DORMANT: 0.25,
}
TYPE_ORDER = [
    MemberType.NEW,
    MemberType.REGULAR,
    MemberType.OVERDUE,
    MemberType.REPEAT_LATE,
    MemberType.DORMANT,
]


class MembersPreconditionError(Exception):
    """실행 전에 멈춰야 하는 조건. 아무것도 쓰지 않았다."""


@dataclass
class PlannedLoan:
    holding_id: int
    loaned_on: date
    due_on: date
    returned_on: date | None


@dataclass
class PlannedMember:
    number: int  # 1부터
    type: MemberType
    children_focus: bool
    joined_on: date
    loans: list[PlannedLoan] = field(default_factory=list)

    @property
    def member_number(self) -> str:
        return f"M{self.number:04d}"


@dataclass
class LibraryResult:
    code: str
    members: int
    types: dict[str, int]
    children_focus: int
    loans: int
    active: int
    overdue_loans: int
    overdue_members: int
    member_types: dict[str, str]  # 회원번호 → 유형
    focus_numbers: list[str]  # 어린이 도서 위주 회원번호


def member_count(library_books: int) -> int:
    return max(MIN_MEMBERS, min(MAX_MEMBERS, round(library_books / BOOKS_PER_MEMBER)))


def split_types(total: int) -> dict[MemberType, int]:
    """유형별 수. 각 유형은 내림하고 남는 수는 꾸준히 빌림에 더한다."""
    counts = {kind: int(total * share) for kind, share in SHARES.items()}
    counts[MemberType.REGULAR] = total - sum(counts.values())
    return {kind: counts[kind] for kind in TYPE_ORDER}


def children_focus_count(regular: int) -> int:
    return regular // 3


@dataclass
class Shelf:
    """사본 고르기. 사본마다 빌린 기간을 기억해 겹치지 않게 고른다."""

    rng: random.Random
    holdings: list[int]
    children: list[int]
    busy: dict[int, list[tuple[date, date]]] = field(default_factory=dict)

    def pick(self, start: date, end: date, children_first: bool) -> int | None:
        pool = self.holdings
        if children_first and self.children and self.rng.random() < CHILDREN_SHARE:
            pool = self.children
        for _ in range(PICK_TRIES):
            holding_id = self.rng.choice(pool)
            spans = self.busy.setdefault(holding_id, [])
            if all(end < s or e < start for s, e in spans):
                spans.append((start, end))
                return holding_id
        return None


@dataclass
class Planner:
    rng: random.Random
    shelf: Shelf
    today: date
    loan_days: int

    def day_between(self, first: date, last: date) -> date | None:
        if last < first:
            return None
        return first + timedelta(days=self.rng.randint(0, (last - first).days))

    def add(
        self, member: PlannedMember, loaned_on: date, returned_on: date | None
    ) -> PlannedLoan | None:
        due_on = loaned_on + timedelta(days=self.loan_days)
        holding_id = self.shelf.pick(loaned_on, returned_on or self.today, member.children_focus)
        if holding_id is None:
            return None
        loan = PlannedLoan(holding_id, loaned_on, due_on, returned_on)
        member.loans.append(loan)
        return loan

    def on_time(self, member: PlannedMember, first: date, last: date) -> None:
        """제때 반납한 대출 하나. 반납일이 기준일 전이 되도록 대출일을 고른다."""
        last = min(last, self.today - timedelta(days=self.loan_days + 1))
        loaned_on = self.day_between(max(first, member.joined_on), last)
        if loaned_on is None:
            return
        returned_on = loaned_on + timedelta(days=self.rng.randint(1, self.loan_days))
        self.add(member, loaned_on, returned_on)

    def late(self, member: PlannedMember, first: date, last: date) -> bool:
        """반납 예정일보다 1~30일 늦게 반납한 대출 하나."""
        late_days = self.rng.randint(1, 30)
        last = min(last, self.today - timedelta(days=self.loan_days + late_days))
        loaned_on = self.day_between(max(first, member.joined_on), last)
        if loaned_on is None:
            return False
        returned_on = loaned_on + timedelta(days=self.loan_days + late_days)
        return self.add(member, loaned_on, returned_on) is not None

    def months(self) -> list[tuple[date, date]]:
        start = self.today - timedelta(days=WINDOW_DAYS)
        spans = []
        while start <= self.today:
            spans.append((start, min(start + timedelta(days=MONTH_DAYS - 1), self.today)))
            start += timedelta(days=MONTH_DAYS)
        return spans

    def monthly(self, member: PlannedMember, low: int, high: int) -> None:
        for first, last in self.months():
            for _ in range(self.rng.randint(low, high)):
                self.on_time(member, first, last)

    def plan(self, member: PlannedMember) -> None:
        today, rng = self.today, self.rng
        match member.type:
            case MemberType.NEW:
                if rng.random() < 0.5:
                    loaned_on = self.day_between(member.joined_on, today)
                    assert loaned_on is not None
                    due_on = loaned_on + timedelta(days=self.loan_days)
                    returned_on = None
                    if due_on < today:  # 대출 기간이 짧은 기관: 제때 반납한 것으로
                        returned_on = loaned_on + timedelta(days=rng.randint(1, self.loan_days))
                    self.add(member, loaned_on, returned_on)
            case MemberType.REGULAR:
                self.monthly(member, 2, 4)
                for _ in range(rng.randint(1, 2)):
                    loaned_on = self.day_between(today - timedelta(days=self.loan_days), today)
                    assert loaned_on is not None
                    self.add(member, loaned_on, None)
            case MemberType.OVERDUE:
                self.monthly(member, 0, 2)
                for _ in range(rng.randint(1, 3)):
                    due_on = today - timedelta(days=rng.randint(1, 60))
                    self.add(member, due_on - timedelta(days=self.loan_days), None)
            case MemberType.REPEAT_LATE:
                self.monthly(member, 1, 3)
                late = 0
                window = today - timedelta(days=WINDOW_DAYS)
                target = rng.randint(3, 5)
                for _ in range(target * 10):
                    if late >= target:
                        break
                    late += self.late(member, window, today)
            case MemberType.DORMANT:
                first = today - timedelta(days=DORMANT_FROM)
                last = today - timedelta(days=DORMANT_TO)
                for _ in range(rng.randint(1, 6)):
                    self.on_time(member, first, last)
        member.loans.sort(key=lambda loan: (loan.loaned_on, loan.holding_id))


def plan_members(
    *,
    rng: random.Random,
    library_books: int,
    holdings: list[int],
    children: list[int],
    today: date,
    loan_days: int,
) -> list[PlannedMember]:
    """한 기관의 회원과 대출 계획. 같은 난수·입력이면 같다."""
    counts = split_types(member_count(library_books))
    focus = children_focus_count(counts[MemberType.REGULAR])
    members: list[PlannedMember] = []
    for kind in TYPE_ORDER:
        for k in range(counts[kind]):
            if kind is MemberType.NEW:
                joined_on = today - timedelta(days=rng.randint(0, 13))
            else:
                joined_on = today - timedelta(days=rng.randint(WINDOW_DAYS + 1, 3 * WINDOW_DAYS))
            members.append(
                PlannedMember(
                    number=0,
                    type=kind,
                    children_focus=kind is MemberType.REGULAR and k < focus,
                    joined_on=joined_on,
                )
            )
    rng.shuffle(members)  # 회원번호 순서가 유형 순서가 되지 않게
    for number, member in enumerate(members, start=1):
        member.number = number
    planner = Planner(rng, Shelf(rng, holdings, children), today, loan_days)
    for member in members:
        planner.plan(member)
    return members


def phone(number: int) -> str:
    return f"0100000{number:04d}"


def joined_at(joined_on: date) -> datetime:
    return datetime.combine(joined_on, time(1, 0), tzinfo=UTC)  # 한국 시각 10시


async def existing_members(session: AsyncSession, library_id: int) -> int:
    return await session.scalar(
        select(func.count()).select_from(Member).where(Member.library_id == library_id)
    )


async def clear(session: AsyncSession, library_id: int) -> None:
    """그 기관의 대출·담은 책·회원 세션·회원을 지우고 대출 중이던 사본을 돌려놓는다."""
    await session.execute(delete(Loan).where(Loan.library_id == library_id))
    await session.execute(delete(BasketItem).where(BasketItem.library_id == library_id))
    await session.execute(delete(MemberSession).where(MemberSession.library_id == library_id))
    await session.execute(delete(Member).where(Member.library_id == library_id))
    await session.execute(
        update(Holding)
        .where(Holding.library_id == library_id, Holding.status == HoldingStatus.ON_LOAN)
        .values(status=HoldingStatus.AVAILABLE)
    )


async def shelf_inputs(session: AsyncSession, library_id: int) -> tuple[list[int], list[int]]:
    """제적이 아닌 사본 id와 그중 어린이 도서의 사본 id(id 순서)."""
    rows = await session.execute(
        select(Holding.id, LibraryBookAudience.audience)
        .outerjoin(
            LibraryBookAudience,
            (LibraryBookAudience.library_id == Holding.library_id)
            & (LibraryBookAudience.library_book_id == Holding.library_book_id),
        )
        .where(Holding.library_id == library_id, Holding.status != HoldingStatus.WITHDRAWN)
        .order_by(Holding.id)
    )
    holdings: list[int] = []
    children: list[int] = []
    for holding_id, audience in rows.all():
        holdings.append(holding_id)
        if audience == Audience.CHILDREN:
            children.append(holding_id)
    return holdings, children


async def write_library(
    session: AsyncSession, code: str, library_id: int, *, seed: int, today: date
) -> LibraryResult:
    library = await session.get(Library, library_id)
    assert library is not None
    library_books = await session.scalar(
        select(func.count()).select_from(LibraryBook).where(LibraryBook.library_id == library_id)
    )
    holdings, children = await shelf_inputs(session, library_id)
    if not holdings:
        raise MembersPreconditionError(f"{code}: 빌릴 수 있는 사본이 없습니다")
    members = plan_members(
        rng=random.Random(f"{seed}-{code}"),
        library_books=library_books,
        holdings=holdings,
        children=children,
        today=today,
        loan_days=library.default_loan_days,
    )
    ids = (
        await session.scalars(
            insert(Member).returning(Member.id, sort_by_parameter_order=True),
            [
                {
                    "library_id": library_id,
                    "member_number": member.member_number,
                    "name": f"벤치회원 {member.number:04d}",
                    "phone": phone(member.number),
                    "created_at": joined_at(member.joined_on),
                    "updated_at": joined_at(member.joined_on),
                }
                for member in members
            ],
        )
    ).all()
    loans = [
        {
            "library_id": library_id,
            "holding_id": loan.holding_id,
            "member_id": member_id,
            "loaned_on": loan.loaned_on,
            "due_on": loan.due_on,
            "returned_on": loan.returned_on,
        }
        for member, member_id in zip(members, ids, strict=True)
        for loan in member.loans
    ]
    if loans:
        await session.execute(insert(Loan), loans)
    active = [row["holding_id"] for row in loans if row["returned_on"] is None]
    if active:
        await session.execute(
            update(Holding).where(Holding.id.in_(active)).values(status=HoldingStatus.ON_LOAN)
        )
    overdue = [
        member
        for member in members
        if any(loan.returned_on is None and loan.due_on < today for loan in member.loans)
    ]
    types = {kind.value: 0 for kind in TYPE_ORDER}
    for member in members:
        types[member.type.value] += 1
    return LibraryResult(
        code=code,
        members=len(members),
        types=types,
        children_focus=sum(member.children_focus for member in members),
        loans=len(loans),
        active=len(active),
        overdue_loans=sum(
            1
            for member in overdue
            for loan in member.loans
            if loan.returned_on is None and loan.due_on < today
        ),
        overdue_members=len(overdue),
        member_types={member.member_number: member.type.value for member in members},
        focus_numbers=sorted(member.member_number for member in members if member.children_focus),
    )


async def make_members(
    session: AsyncSession,
    *,
    codes: Sequence[str] = EVAL_CODES,
    allowed: str = BENCH_DATABASE,
    seed: int = DEFAULT_SEED,
    today: date | None = None,
    replace: bool = False,
) -> list[LibraryResult]:
    """평가 기관마다 회원과 대출을 만든다. 한 트랜잭션이고 끝에 커밋한다."""
    await check_database(session, allowed)
    today = today or clock.today()
    known = await bench_libraries(session)
    missing = [code for code in codes if code not in known]
    if missing:
        raise MembersPreconditionError(f"벤치용 DB에 없는 평가 기관입니다: {', '.join(missing)}")
    if not replace:
        taken = [code for code in codes if await existing_members(session, known[code])]
        if taken:
            raise MembersPreconditionError(
                f"회원이 이미 있는 평가 기관입니다: {', '.join(taken)}. "
                "다시 만들려면 --replace를 주세요"
            )
    results = []
    for code in codes:
        if replace:
            await clear(session, known[code])
        results.append(await write_library(session, code, known[code], seed=seed, today=today))
    await session.commit()
    return results


def write_types(data_dir: Path, seed: int, today: date, results: list[LibraryResult]) -> Path:
    path = data_dir / TYPES_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "seed": seed,
        "today": today.isoformat(),
        "libraries": {row.code: row.member_types for row in results},
        "children_focus": {row.code: row.focus_numbers for row in results},
    }
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


TYPE_LABELS = {
    "new": "신규",
    "regular": "꾸준히 빌림",
    "overdue": "지금 연체 중",
    "repeat_late": "연체 반복",
    "dormant": "휴면",
}


def print_results(results: list[LibraryResult], today: date, path: Path) -> None:
    print(f"평가용 도서 가상 회원과 대출 (기준일 {today.isoformat()})")
    for row in results:
        types = ", ".join(f"{TYPE_LABELS[name]} {number}" for name, number in row.types.items())
        print(f"- {row.code}: 회원 {row.members} ({types}; 어린이 도서 위주 {row.children_focus})")
        print(
            f"  대출 {row.loans:,}, 대출 중 {row.active:,}, "
            f"연체 대출 {row.overdue_loans:,}, 연체 회원 {row.overdue_members}"
        )
    print(f"유형 파일: {path}")


async def execute(
    session: AsyncSession,
    *,
    codes: Sequence[str] = EVAL_CODES,
    allowed: str = BENCH_DATABASE,
    seed: int = DEFAULT_SEED,
    today: date | None = None,
    replace: bool = False,
    data_dir: Path = DATA_DIR,
) -> int:
    today = today or clock.today()
    try:
        results = await make_members(
            session, codes=codes, allowed=allowed, seed=seed, today=today, replace=replace
        )
    except (WrongDatabaseError, MembersPreconditionError) as exc:
        await session.rollback()
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    path = write_types(data_dir, seed, today, results)
    print_results(results, today, path)
    return EXIT_OK


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    engine = create_async_engine(
        bench_url(settings.database_url),
        poolclass=NullPool,
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
    )
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await check_database(session)
            await check_migrations(await session.connection())
            await session.commit()
            return await execute(session, seed=args.seed, today=args.today, replace=args.replace)
    except (WrongDatabaseError, SeedPreconditionError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    except (OSError, TimeoutError, DBAPIError) as exc:
        print(f"벤치용 DB에 연결할 수 없습니다 ({type(exc).__name__}). {DB_HINT}", file=sys.stderr)
        return EXIT_PRECONDITION
    finally:
        await engine.dispose()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="평가용 도서의 가상 회원과 대출(외부 호출 없음)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="씨앗 값")
    parser.add_argument(
        "--today", type=date.fromisoformat, default=None, help="기준일 YYYY-MM-DD (기본 오늘)"
    )
    parser.add_argument(
        "--replace", action="store_true", help="평가 기관의 회원·대출을 지우고 다시 만든다"
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
