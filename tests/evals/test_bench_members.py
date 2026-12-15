"""[platform/bench-collection] 평가용 도서 가상 회원과 대출. 허용 이름을 테스트 DB로 넘겨 돈다."""

import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from evals.bench import members
from evals.bench.load import BENCH_DATABASE, library_name
from evals.bench.members import MemberType
from tests.helpers import add_book, add_holding, add_library, add_library_book, make_isbn

EXIT_OK, EXIT_PRECONDITION = 0, 1
TODAY = date(2026, 12, 11)
BOOKS = 120  # 기관 도서 수. 회원은 최소 100명
CHILDREN_BOOKS = 40  # 앞의 40권이 어린이 도서
COPIES = 4  # 기관 도서마다 사본 수(제적 하나 포함한 마지막 책 제외)


@pytest.fixture
async def test_db(session: AsyncSession) -> str:
    return await session.scalar(text("SELECT current_database()"))


async def library(session: AsyncSession, code: str, books: int = BOOKS) -> int:
    """기관 하나와 기관 도서·사본. 마지막 책의 사본 하나는 제적이다."""
    library_id = (await add_library(session, name=library_name(code, f"{code} 도서관")))["id"]
    for n in range(books):
        isbn = make_isbn(7000 + n)
        existing = await session.scalar(text("SELECT id FROM books WHERE isbn = :i"), {"i": isbn})
        book_id = existing or (await add_book(session, isbn))["id"]
        item = await add_library_book(session, library_id, isbn, book_id=book_id)
        for k in range(COPIES):
            await add_holding(session, library_id, item["id"], f"{code}-{n}-{k}")
        if n < CHILDREN_BOOKS:
            await session.execute(
                text(
                    "INSERT INTO library_book_audiences "
                    "(library_id, library_book_id, audience, audience_source) "
                    "VALUES (:l, :b, 'children', 'external_category')"
                ),
                {"l": library_id, "b": item["id"]},
            )
    await add_holding(session, library_id, item["id"], f"{code}-withdrawn", status="withdrawn")
    return library_id


async def run(session: AsyncSession, test_db: str, tmp_path: Path, **options: Any) -> int:
    return await members.execute(
        session,
        codes=options.pop("codes", ("L1",)),
        allowed=options.pop("allowed", test_db),
        today=TODAY,
        data_dir=tmp_path,
        **options,
    )


async def loans_by_member(session: AsyncSession, library_id: int) -> dict[str, list[Any]]:
    rows = await session.execute(
        text(
            "SELECT m.member_number, l.holding_id, l.loaned_on, l.due_on, l.returned_on "
            "FROM members m LEFT JOIN loans l ON l.member_id = m.id "
            "WHERE m.library_id = :l ORDER BY m.member_number, l.loaned_on, l.holding_id"
        ),
        {"l": library_id},
    )
    found: dict[str, list[Any]] = {}
    for number, *loan in rows.all():
        found.setdefault(number, [])
        if loan[0] is not None:
            found[number].append(tuple(loan))
    return found


def types_of(tmp_path: Path, code: str = "L1") -> dict[str, str]:
    return json.loads((tmp_path / members.TYPES_NAME).read_text())["libraries"][code]


async def made(session, test_db, tmp_path) -> tuple[dict[str, list[Any]], dict[str, str]]:
    library_id = await library(session, "L1")
    assert await run(session, test_db, tmp_path) == EXIT_OK
    return await loans_by_member(session, library_id), types_of(tmp_path)


def overdue(loan: tuple) -> bool:
    _, _, due_on, returned_on = loan
    return returned_on is None and due_on < TODAY


def late(loan: tuple) -> bool:
    _, _, due_on, returned_on = loan
    return returned_on is not None and returned_on > due_on


# 평가용 도서 가상 회원


def test_member_count() -> None:
    """[platform/bench-collection] 평가용 도서 가상 회원 / 회원 수"""
    assert [members.member_count(n) for n in (3024, 8724, 17973)] == [100, 145, 300]


def test_type_split() -> None:
    """[platform/bench-collection] 평가용 도서 가상 회원 / 유형 비율"""
    counts = members.split_types(145)
    assert counts == {
        MemberType.NEW: 21,
        MemberType.REGULAR: 60,
        MemberType.OVERDUE: 14,
        MemberType.REPEAT_LATE: 14,
        MemberType.DORMANT: 36,
    }
    assert members.children_focus_count(counts[MemberType.REGULAR]) == 20


# 가상 회원의 값과 다시 만들기


async def test_fake_values(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 가상 회원의 값과 다시 만들기 / 실제 번호가 아닌 값"""
    library_id = await library(session, "L1")
    assert await run(session, test_db, tmp_path) == EXIT_OK
    rows = (
        await session.execute(
            text("SELECT name, phone FROM members WHERE library_id = :l"), {"l": library_id}
        )
    ).all()
    assert len(rows) == 100
    assert all(name.startswith("벤치회원 ") for name, _ in rows)
    assert all(p.startswith("0100000") and len(p) == 11 for _, p in rows)
    assert len({p for _, p in rows}) == len(rows)


async def test_same_seed(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 가상 회원의 값과 다시 만들기 / 같은 씨앗 값"""
    library_id = await library(session, "L1")
    query = text("SELECT member_number, created_at FROM members WHERE library_id = :l ORDER BY 1")
    assert await run(session, test_db, tmp_path) == EXIT_OK
    first = (await loans_by_member(session, library_id), types_of(tmp_path))
    joined = (await session.execute(query, {"l": library_id})).all()
    assert await run(session, test_db, tmp_path, replace=True) == EXIT_OK
    assert (await loans_by_member(session, library_id), types_of(tmp_path)) == first
    assert (await session.execute(query, {"l": library_id})).all() == joined


async def test_types_file(session, test_db, tmp_path, capsys) -> None:
    """[platform/bench-collection] 가상 회원의 값과 다시 만들기 / 유형 파일"""
    await library(session, "L1")
    assert await run(session, test_db, tmp_path, seed=7) == EXIT_OK
    body = json.loads((tmp_path / members.TYPES_NAME).read_text())
    assert body["seed"] == 7
    assert body["today"] == TODAY.isoformat()
    counts = Counter(body["libraries"]["L1"].values())
    out = capsys.readouterr().out
    for kind, label in members.TYPE_LABELS.items():
        assert f"{label} {counts[kind]}" in out


async def test_existing_members(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 가상 회원의 값과 다시 만들기 / 이미 회원이 있음"""
    library_id = await library(session, "L1")
    assert await run(session, test_db, tmp_path) == EXIT_OK
    count = text("SELECT (SELECT count(*) FROM members), (SELECT count(*) FROM loans)")
    before = (await session.execute(count)).one()
    assert await run(session, test_db, tmp_path) == EXIT_PRECONDITION
    assert (await session.execute(count)).one() == before
    assert library_id


async def test_only_eval_libraries(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 가상 회원의 값과 다시 만들기 / 평가 기관만"""
    await library(session, "L1")
    other = await library(session, "L2", books=5)
    assert await run(session, test_db, tmp_path) == EXIT_OK
    count = await session.scalar(
        text("SELECT count(*) FROM members WHERE library_id = :l"), {"l": other}
    )
    assert count == 0
    assert (
        await session.scalar(text("SELECT count(*) FROM loans WHERE library_id = :l"), {"l": other})
        == 0
    )


async def test_refuses_other_database(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 가상 회원의 값과 다시 만들기 / 대상이 벤치용이 아님"""
    await library(session, "L1", books=5)
    assert await run(session, test_db, tmp_path, allowed=BENCH_DATABASE) == EXIT_PRECONDITION
    assert await session.scalar(text("SELECT count(*) FROM members")) == 0
    assert await session.scalar(text("SELECT count(*) FROM loans")) == 0


# 평가용 도서 가상 대출


async def test_due_date(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 평가용 도서 가상 대출 / 반납 예정일"""
    loans, _ = await made(session, test_db, tmp_path)
    every = [loan for items in loans.values() for loan in items]
    assert every
    assert all(due == loaned + timedelta(days=14) for _, loaned, due, _ in every)


async def test_no_overlap(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 평가용 도서 가상 대출 / 사본 겹침 없음"""
    library_id = await library(session, "L1")
    assert await run(session, test_db, tmp_path) == EXIT_OK
    loans = await loans_by_member(session, library_id)
    spans: dict[int, list[tuple[date, date]]] = {}
    for items in loans.values():
        for holding_id, loaned, _, returned in items:
            spans.setdefault(holding_id, []).append((loaned, returned or TODAY))
    for items in spans.values():
        items.sort()
        assert all(a[1] < b[0] for a, b in zip(items, items[1:], strict=False))
    withdrawn = await session.scalar(
        text(
            "SELECT count(*) FROM loans l JOIN holdings h ON h.id = l.holding_id "
            "WHERE h.status = 'withdrawn'"
        )
    )
    assert withdrawn == 0
    active = (
        await session.execute(
            text(
                "SELECT h.status FROM loans l JOIN holdings h ON h.id = l.holding_id "
                "WHERE l.returned_on IS NULL AND l.library_id = :l"
            ),
            {"l": library_id},
        )
    ).scalars()
    assert set(active) == {"on_loan"}


async def test_window(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 평가용 도서 가상 대출 / 기간"""
    loans, _ = await made(session, test_db, tmp_path)
    start = TODAY - timedelta(days=365)
    for items in loans.values():
        for _, loaned, _, returned in items:
            assert start <= loaned <= TODAY
            assert returned is None or returned <= TODAY


async def test_prints_result(session, test_db, tmp_path, capsys) -> None:
    """[platform/bench-collection] 평가용 도서 가상 대출 / 결과 출력"""
    await library(session, "L1")
    assert await run(session, test_db, tmp_path) == EXIT_OK
    out = capsys.readouterr().out
    assert "- L1: 회원 100 (신규 15, 꾸준히 빌림 40, 지금 연체 중 10, 연체 반복 10, 휴면 25" in out
    for word in ("대출 ", "대출 중 ", "연체 대출 ", "연체 회원 10"):
        assert word in out


# 회원 유형별 대출


async def test_only_overdue_type_is_overdue(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 회원 유형별 대출 / 지금 연체 중인 회원만 연체"""
    loans, types = await made(session, test_db, tmp_path)
    for number, items in loans.items():
        count = sum(overdue(loan) for loan in items)
        if types[number] == MemberType.OVERDUE:
            assert 1 <= count <= 3
        else:
            assert count == 0


async def test_repeat_late(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 회원 유형별 대출 / 연체 반복"""
    loans, types = await made(session, test_db, tmp_path)
    for number, items in loans.items():
        count = sum(late(loan) for loan in items)
        if types[number] == MemberType.REPEAT_LATE:
            assert count >= 3
        elif types[number] in (MemberType.REGULAR, MemberType.NEW, MemberType.DORMANT):
            assert count == 0


async def test_dormant(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 회원 유형별 대출 / 휴면"""
    loans, types = await made(session, test_db, tmp_path)
    dormant = [items for number, items in loans.items() if types[number] == MemberType.DORMANT]
    assert dormant
    for items in dormant:
        assert all(returned is not None for *_, returned in items)
        assert all(loaned < TODAY - timedelta(days=182) for _, loaned, _, _ in items)


async def test_new(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 회원 유형별 대출 / 신규"""
    library_id = await library(session, "L1")
    assert await run(session, test_db, tmp_path) == EXIT_OK
    loans = await loans_by_member(session, library_id)
    types = types_of(tmp_path)
    joined = dict(
        (
            await session.execute(
                text("SELECT member_number, created_at FROM members WHERE library_id = :l"),
                {"l": library_id},
            )
        ).all()
    )
    new = [number for number in loans if types[number] == MemberType.NEW]
    assert len(new) == 15
    for number in new:
        joined_on = joined[number].date()
        assert joined_on >= TODAY - timedelta(days=13)
        assert len(loans[number]) <= 1
        assert all(loaned >= joined_on for _, loaned, _, _ in loans[number])


async def test_children_focus(session, test_db, tmp_path) -> None:
    """[platform/bench-collection] 회원 유형별 대출 / 어린이 도서 위주"""
    library_id = await library(session, "L1")
    assert await run(session, test_db, tmp_path) == EXIT_OK
    focus = json.loads((tmp_path / members.TYPES_NAME).read_text())["children_focus"]["L1"]
    assert len(focus) == members.children_focus_count(40)
    total, children = (
        await session.execute(
            text(
                "SELECT count(*), count(a.library_book_id) "
                "FROM members m JOIN loans l ON l.member_id = m.id "
                "JOIN holdings h ON h.id = l.holding_id "
                "LEFT JOIN library_book_audiences a ON a.library_book_id = h.library_book_id "
                "AND a.audience = 'children' "
                "WHERE m.library_id = :l AND m.member_number = ANY(:n)"
            ),
            {"l": library_id, "n": focus},
        )
    ).one()
    assert total > 0
    assert children / total >= 0.6
