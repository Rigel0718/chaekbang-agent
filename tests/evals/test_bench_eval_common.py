"""[platform/bench-agent-evals] 벤치 평가 기관과 되돌림, 기준일 고정. 허용 이름은 테스트 DB."""

import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.library.analytics.periods import PeriodPreset, resolve_period
from app.library.models.library import Library
from evals.admin_agent.__main__ import rollback_session
from evals.bench.load import BENCH_DATABASE, WrongDatabaseError, library_name
from evals.bench_eval import __main__ as cli
from evals.bench_eval.answers import compute
from evals.bench_eval.common import (
    Basis,
    BenchEvalError,
    check_loan_dates,
    count_fresh,
    eval_libraries,
    fixed_clock,
    leftover_counts,
    leftover_line,
    read_basis,
)
from tests.helpers import add_holding, add_library, add_library_book, add_loan, add_member

TODAY = date(2026, 12, 11)
BASIS = Basis(seed=20261211, today=TODAY, member_types={})


@pytest.fixture
async def test_db(session: AsyncSession) -> str:
    return await session.scalar(text("SELECT current_database()"))


async def bench_library(session: AsyncSession, code: str, members: int = 1) -> int:
    library_id = (await add_library(session, name=library_name(code, f"{code} 도서관")))["id"]
    for n in range(members):
        await add_member(session, library_id, f"M{n:04d}", phone=f"0100000{n:04d}")
    return library_id


async def test_wrong_database_stops(session: AsyncSession) -> None:
    """벤치용 DB가 아님: 벤치용 이름이 아닌 DB면 멈추고 행 수가 바뀌지 않는다."""
    await bench_library(session, "11134717")
    await bench_library(session, "148075")
    before = await session.scalar(select(func.count()).select_from(Library))
    with pytest.raises(WrongDatabaseError):
        await eval_libraries(session, allowed=BENCH_DATABASE)
    assert await session.scalar(select(func.count()).select_from(Library)) == before


async def test_rollback_leaves_nothing(test_database_url: str) -> None:
    """되돌림: 평가 세션 안에서 쓴 행은 끝나면 남지 않고 요약 줄이 "남은 행 0"이다."""
    async with rollback_session(test_database_url) as session:
        test_db = await session.scalar(text("SELECT current_database()"))
        library_id = await bench_library(session, "11134717")
        before_inside = await leftover_counts(session, [library_id])
        await session.execute(
            text(
                "INSERT INTO book_requests (library_id, title, title_key, status) "
                "VALUES (:l, '책', '책', 'requested')"
            ),
            {"l": library_id},
        )
        await session.commit()  # savepoint
        assert (await leftover_counts(session, [library_id]))["book_requests"] == 1
    after = await count_fresh(test_database_url, [library_id], test_db)
    assert after == before_inside
    assert leftover_line(before_inside, after) == (True, "남은 행 0")
    changed = dict(after, book_requests=after["book_requests"] + 1)
    assert leftover_line(after, changed) == (False, "남은 행 book_requests +1")


async def test_outside_code_stops(capsys) -> None:
    """평가 기관 밖 코드: --library-code 711318이면 평가 기관이 아니라고 알리고 1로 멈춘다."""
    assert await cli.execute(cli.parse_args(["search", "--library-code", "711318"])) == 1
    assert "평가 기관이 아닙니다: 711318" in capsys.readouterr().err


async def test_missing_library_or_members(session: AsyncSession, test_db: str) -> None:
    """평가 기관이 없음: 기관 이름이나 회원이 없으면 무엇이 없는지 알리고 멈춘다."""
    await bench_library(session, "11134717")
    with pytest.raises(BenchEvalError, match="없는 평가 기관입니다: 148075"):
        await eval_libraries(session, allowed=test_db)
    await bench_library(session, "148075", members=0)
    with pytest.raises(BenchEvalError, match="148075: 회원이 없습니다"):
        await eval_libraries(session, allowed=test_db)


async def test_clock_is_basis_day(session: AsyncSession) -> None:
    """기준일로 계산: 이번 달은 12-01~12-11이고 연체는 반납 예정일이 기준일보다 앞선 대출이다."""
    library_id = await bench_library(session, "11134717", members=0)
    member = await add_member(session, library_id, "M0001", phone="01000000001")
    book = await add_library_book(session, library_id, None)
    late = await add_holding(session, library_id, book["id"], "H1")
    due_today = await add_holding(session, library_id, book["id"], "H2")
    await add_loan(session, late, member, loaned_on=date(2026, 11, 26), due_on=date(2026, 12, 10))
    await add_loan(session, due_today, member, loaned_on=date(2026, 12, 1), due_on=TODAY)
    with fixed_clock(BASIS):
        assert clock.today() == TODAY
        assert clock.now().date() == TODAY
        period = resolve_period(PeriodPreset.THIS_MONTH, None, clock.today())
        answers = await compute(session, library_id, clock.today())
    assert (period.start, period.end) == (date(2026, 12, 1), TODAY)
    assert (answers.on_loan, answers.overdue, answers.this_month) == (2, 1, 1)


async def test_loan_after_basis_stops(session: AsyncSession) -> None:
    """기준일 뒤 대출: 대출일이 기준일보다 뒤면 다시 만드는 명령을 알리고 멈춘다."""
    library_id = await bench_library(session, "11134717", members=0)
    member = await add_member(session, library_id, "M0001", phone="01000000001")
    book = await add_library_book(session, library_id, None)
    holding = await add_holding(session, library_id, book["id"], "H1")
    await add_loan(session, holding, member, loaned_on=date(2026, 12, 12))
    with pytest.raises(BenchEvalError, match="members --replace --today"):
        await check_loan_dates(session, [library_id], TODAY)
    await check_loan_dates(session, [library_id], date(2026, 12, 12))


def test_missing_members_file(tmp_path: Path) -> None:
    """회원 파일 없음: 가상 회원 파일이 없으면 멈춘다."""
    with pytest.raises(BenchEvalError, match="가상 회원 파일이 없습니다"):
        read_basis(tmp_path / "members.json")
    path = tmp_path / "members.json"
    path.write_text(json.dumps({"seed": 1, "today": "2026-12-11", "libraries": {}}))
    assert read_basis(path).today == TODAY
