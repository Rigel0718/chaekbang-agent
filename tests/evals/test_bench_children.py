"""[platform/bench-collection] 평가용 도서 어린이 분류. 허용 이름을 테스트 DB로 넘겨 돈다."""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from evals.bench import children
from evals.bench.load import BENCH_DATABASE, library_name
from tests.helpers import add_book, add_holding, add_library, add_library_book, make_isbn

EXIT_OK, EXIT_PRECONDITION = 0, 1


@pytest.fixture
async def test_db(session: AsyncSession) -> str:
    return await session.scalar(text("SELECT current_database()"))


async def library(session: AsyncSession, code: str) -> int:
    return (await add_library(session, name=library_name(code, f"{code} 도서관")))["id"]


async def held(
    session: AsyncSession,
    library_id: int,
    n: int,
    call_numbers: list[str | None],
    **book: Any,
) -> int:
    """공식 서지 하나와 그 기관 도서, 청구기호마다 사본 한 권. 기관 도서 id를 돌려준다."""
    isbn = make_isbn(9300 + n)
    existing = await session.scalar(text("SELECT id FROM books WHERE isbn = :i"), {"i": isbn})
    book_id = existing or (await add_book(session, isbn, **book))["id"]
    item = await add_library_book(session, library_id, isbn, book_id=book_id)
    for k, call_number in enumerate(call_numbers):
        await add_holding(
            session, library_id, item["id"], f"{library_id}-{n}-{k}", call_number=call_number
        )
    return item["id"]


async def audience(session: AsyncSession, library_book_id: int) -> tuple[str, str] | None:
    row = (
        await session.execute(
            text(
                "SELECT audience, audience_source FROM library_book_audiences "
                "WHERE library_book_id = :id"
            ),
            {"id": library_book_id},
        )
    ).first()
    return (str(row[0]), str(row[1])) if row else None


async def run(session: AsyncSession, test_db: str, codes=("L1",), **options: Any) -> int:
    return await children.execute(session, codes=codes, allowed=options.get("allowed", test_db))


CHILD = ("children", "external_category")
LABEL = ("children", "import_label")


async def test_addition_symbol(session, test_db) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 부가기호 근거"""
    lb = await held(session, await library(session, "L1"), 1, [None], addition_symbol="73810")
    assert await run(session, test_db) == EXIT_OK
    assert await audience(session, lb) == CHILD


async def test_external_category(session, test_db) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 분류 원문 근거"""
    lb = await held(
        session,
        await library(session, "L1"),
        1,
        ["813.8 ㄱ123"],
        external_category="국내도서-어린이",
    )
    assert await run(session, test_db) == EXIT_OK
    assert await audience(session, lb) == CHILD


async def test_shelf_mark_wins(session, test_db) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 별치기호 근거가 앞선다"""
    lb = await held(
        session, await library(session, "L1"), 1, ["아 813.8 ㄱ123"], addition_symbol="73810"
    )
    assert await run(session, test_db) == EXIT_OK
    assert await audience(session, lb) == LABEL


async def test_one_copy_marked(session, test_db) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 사본 하나만 별치기호"""
    lb = await held(session, await library(session, "L1"), 1, ["813.8 ㄱ123", "유 813.8 ㄱ123"])
    assert await run(session, test_db) == EXIT_OK
    assert await audience(session, lb) == LABEL


async def test_library_specific_mark_ignored(session, test_db) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 서비스 규칙에 없는 별치기호"""
    lb = await held(session, await library(session, "L1"), 1, ["CJ 813.8 ㄱ123"])
    assert await run(session, test_db) == EXIT_OK
    assert await audience(session, lb) is None


async def test_no_evidence(session, test_db) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 근거 없음"""
    lb = await held(
        session, await library(session, "L1"), 1, ["813.8 ㄱ123"], addition_symbol="03810"
    )
    assert await run(session, test_db) == EXIT_OK
    assert await audience(session, lb) is None


async def test_rerun(session, test_db, capsys) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 다시 실행"""
    lid = await library(session, "L1")
    a = await held(session, lid, 1, [None], addition_symbol="73810")
    b = await held(session, lid, 2, ["아 813.8"], addition_symbol="73810")
    assert await run(session, test_db) == EXIT_OK
    first = capsys.readouterr().out
    assert await run(session, test_db) == EXIT_OK
    assert capsys.readouterr().out == first
    assert (await audience(session, a), await audience(session, b)) == (CHILD, LABEL)


async def test_only_eval_libraries(session, test_db) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 평가 기관만"""
    chosen = await held(
        session, await library(session, "L1"), 1, ["아 813.8"], addition_symbol="73810"
    )
    other = await held(session, await library(session, "L2"), 1, ["아 813.8"])
    assert await run(session, test_db, codes=("L1",)) == EXIT_OK
    assert await audience(session, chosen) == LABEL
    assert await audience(session, other) is None


async def test_refuses_other_database(session, test_db) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 대상이 벤치용이 아님"""
    await held(session, await library(session, "L1"), 1, ["아 813.8"], addition_symbol="73810")
    assert test_db != BENCH_DATABASE
    assert await run(session, test_db, allowed=BENCH_DATABASE) == EXIT_PRECONDITION
    rows = await session.scalar(text("SELECT count(*) FROM library_book_audiences"))
    assert rows == 0


async def test_prints_counts_by_source(session, test_db, capsys) -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 근거별 수 출력"""
    lid = await library(session, "L1")
    await held(session, lid, 1, [None], addition_symbol="73810")
    await held(session, lid, 2, ["아 813.8"])
    await held(session, lid, 3, ["813.8"])
    assert await run(session, test_db) == EXIT_OK
    out = capsys.readouterr().out
    assert "L1: 기관 도서 3, 어린이 2 (external_category 1, import_label 1)" in out


def test_separate_mark() -> None:
    """[platform/bench-collection] 평가용 도서 어린이 분류 / 별치기호 읽기(첫 토큰)"""
    assert children.separate_mark("아 813.8 ㄱ123") == "아"
    assert children.separate_mark("813.8 ㄱ123") is None
    assert children.separate_mark(None) is None
    assert children.separate_mark(" 813.8") is None
