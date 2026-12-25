"""[platform/bench-collection] 벤치용 도서 싣기와 요약. 허용 이름을 테스트 DB로 넘겨 돈다."""

import json
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.external.data4library.parsing import parse_items
from app.core.contributors import author_keys
from evals.bench import load as load_module
from evals.bench import report as report_module
from evals.bench.load import (
    BENCH_DATABASE,
    WrongDatabaseError,
    bench_url,
    check_database,
    library_name,
    load,
)
from evals.bench.report import summarize
from tests.helpers import make_isbn
from tests.source_helpers import d4l_call_number, d4l_item, d4l_item_page

EXIT_OK, EXIT_PRECONDITION = 0, 1
TABLES = ("libraries", "books", "library_books", "holdings")
A, B, C = make_isbn(7001), make_isbn(7002), make_isbn(7003)


def put(items_dir: Path, code: str, items: list[dict], *, done: bool = True) -> None:
    """받기가 남기는 것과 같은 모양의 파일 둘(소장 도서, 상태)을 쓴다."""
    kept = parse_items(d4l_item_page(items).json()["response"]).items
    items_dir.mkdir(parents=True, exist_ok=True)
    lines = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in kept)
    (items_dir / f"{code}.jsonl").write_text(lines, encoding="utf-8")
    state = {
        "code": code,
        "name": f"{code} 도서관",
        "page_size": 500,
        "total": len(kept) if done else len(kept) + 500,
        "pages": 1,
        "items": len(kept),
        "done": done,
    }
    (items_dir / f"{code}.state.json").write_text(json.dumps(state), encoding="utf-8")


async def counts(session: AsyncSession) -> dict[str, int]:
    return {t: await session.scalar(text(f"SELECT count(*) FROM {t}")) for t in TABLES}


async def rows(session: AsyncSession, sql: str, **params) -> list:
    return list((await session.execute(text(sql), params)).all())


@pytest.fixture
async def test_db(session: AsyncSession) -> str:
    return await session.scalar(text("SELECT current_database()"))


async def library_id(session: AsyncSession, code: str) -> int:
    name = library_name(code, f"{code} 도서관")
    return await session.scalar(text("SELECT id FROM libraries WHERE name = :n"), {"n": name})


# --- 벤치용 DB에만 싣기 ---


async def test_refuses_other_database(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 벤치용 DB에만 싣기 / 대상이 벤치용이 아님"""
    put(tmp_path, "L1", [d4l_item(A)])
    before = await counts(session)
    assert test_db != BENCH_DATABASE
    with pytest.raises(WrongDatabaseError):
        await check_database(session, BENCH_DATABASE)
    assert await load_module.execute(session, tmp_path) == EXIT_PRECONDITION  # 기본은 벤치 이름
    assert await load_module.execute(session, tmp_path, allowed="chaekbang") == EXIT_PRECONDITION
    assert await counts(session) == before


async def test_loads_into_allowed_database(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 벤치용 DB에만 싣기 / 대상이 벤치용임"""
    put(tmp_path, "L1", [d4l_item(A)])
    await check_database(session, test_db)
    assert await load_module.execute(session, tmp_path, allowed=test_db) == EXIT_OK
    assert (await counts(session))["libraries"] == 1


def test_bench_url_changes_only_the_database_name() -> None:
    """[platform/bench-collection] 벤치용 DB에만 싣기 (주소는 데이터베이스 이름만 바꿔 만든다)"""
    url = bench_url("postgresql+asyncpg://user:p%40ss@db.example:5433/chaekbang")
    assert url == "postgresql+asyncpg://user:p%40ss@db.example:5433/chaekbang_bench"
    assert BENCH_DATABASE == "chaekbang_bench"


# --- 서비스와 같은 스키마로 싣기 ---


async def test_same_book_in_two_libraries(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 두 도서관의 같은 책"""
    put(tmp_path, "L1", [d4l_item(A)])
    put(tmp_path, "L2", [d4l_item(A)])
    report = await load(session, tmp_path, allowed=test_db)
    assert await counts(session) == {"libraries": 2, "books": 1, "library_books": 2, "holdings": 2}
    linked = await rows(session, "SELECT DISTINCT book_id, enrichment_status FROM library_books")
    book_id = await session.scalar(text("SELECT id FROM books WHERE isbn = :i"), {"i": A})
    assert linked == [(book_id, "enriched")]
    assert (report.libraries, report.books, report.library_books) == (2, 1, 2)


async def test_first_loaded_values_stay(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 먼저 실은 값을 둠"""
    put(tmp_path, "L1", [d4l_item(A, bookname="첫째 도서명")])
    put(tmp_path, "L2", [d4l_item(A, bookname="둘째 도서명")])
    await load(session, tmp_path, allowed=test_db)
    assert await rows(session, "SELECT title, external_source FROM books") == [
        ("첫째 도서명", "data4library")
    ]
    titles = await rows(
        session,
        "SELECT l.name, lb.title FROM library_books lb JOIN libraries l ON l.id = lb.library_id"
        " ORDER BY l.name",
    )
    assert [title for _, title in titles] == ["첫째 도서명", "둘째 도서명"]


async def test_holding_per_call_number(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 청구기호마다 사본"""
    numbers = [d4l_call_number("권74ㄱ", copy_code=f"c.{n}") for n in (1, 2, 3)]
    put(tmp_path, "L1", [d4l_item(A, numbers)])
    await load(session, tmp_path, allowed=test_db)
    assert (await counts(session))["library_books"] == 1
    holdings = await rows(
        session,
        "SELECT accession_number, call_number, acquisition_type, source, status,"
        " purchase_price, donor FROM holdings ORDER BY accession_number",
    )
    assert len(holdings) == 3 and len({h.accession_number for h in holdings}) == 3
    assert all(h.accession_number.startswith("BL1-") for h in holdings)
    assert [h.call_number for h in holdings] == [f"813 권74ㄱ c.{n}" for n in (1, 2, 3)]
    assert {
        (h.acquisition_type, h.source, h.status, h.purchase_price, h.donor) for h in holdings
    } == {("unknown", "imported", "available", None, None)}


async def test_book_without_call_numbers(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 청구기호가 없는 책"""
    put(tmp_path, "L1", [d4l_item(A, [])])
    await load(session, tmp_path, allowed=test_db)
    assert await rows(session, "SELECT call_number FROM holdings") == [(None,)]


async def test_same_isbn_twice_in_one_library(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 한 도서관 안의 같은 ISBN"""
    put(
        tmp_path,
        "L1",
        [d4l_item(A, [d4l_call_number("가1")]), d4l_item(A, [d4l_call_number("가2")])],
    )
    await load(session, tmp_path, allowed=test_db)
    assert await counts(session) == {"libraries": 1, "books": 1, "library_books": 1, "holdings": 2}
    numbers = await rows(session, "SELECT call_number FROM holdings ORDER BY accession_number")
    assert [n for (n,) in numbers] == ["813 가1", "813 가2"]


async def test_unloadable_books(
    session: AsyncSession, test_db: str, tmp_path: Path, capsys
) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 실을 수 없는 책"""
    bad = [d4l_item(""), d4l_item("8801234567890"), d4l_item(B, bookname="  ")]
    wrong_check = C[:12] + str((int(C[12]) + 1) % 10)
    put(tmp_path, "L1", [d4l_item(A), *bad, d4l_item(wrong_check), d4l_item("97911")])
    assert await load_module.execute(session, tmp_path, allowed=test_db) == EXIT_OK
    assert await counts(session) == {"libraries": 1, "books": 1, "library_books": 1, "holdings": 1}
    assert "싣지 않은 책 5권" in capsys.readouterr().out  # 셋 + 체크 디지트 틀림 + 자릿수 틀림


async def test_exactly_three_unloadable_books(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 실을 수 없는 책 (수는 3)"""
    put(tmp_path, "L1", [d4l_item(""), d4l_item("8801234567890"), d4l_item(B, bookname="")])
    report = await load(session, tmp_path, allowed=test_db)
    assert report.skipped_books == 3
    assert await counts(session) == {"libraries": 1, "books": 0, "library_books": 0, "holdings": 0}


async def test_unfinished_library_is_not_loaded(
    session: AsyncSession, test_db: str, tmp_path: Path, capsys
) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 덜 받은 도서관"""
    put(tmp_path, "L1", [d4l_item(A)])
    put(tmp_path, "L2", [d4l_item(B)], done=False)
    assert await load_module.execute(session, tmp_path, allowed=test_db) == EXIT_OK
    assert await counts(session) == {"libraries": 1, "books": 1, "library_books": 1, "holdings": 1}
    assert "싣지 않은 도서관 1곳" in capsys.readouterr().out


async def test_rerun_changes_nothing(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 다시 실행"""
    put(tmp_path, "L1", [d4l_item(A, [d4l_call_number("가1"), d4l_call_number("가2")])])
    put(tmp_path, "L2", [d4l_item(A), d4l_item(B)])
    await load(session, tmp_path, allowed=test_db)
    first = await counts(session)
    again = await load(session, tmp_path, allowed=test_db)
    assert await counts(session) == first
    assert (again.libraries, again.already_loaded, again.holdings) == (0, 2, 0)


async def test_libraries_are_separated(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 기관 분리"""
    put(tmp_path, "L1", [d4l_item(A, [d4l_call_number("가1")])])
    put(
        tmp_path,
        "L2",
        [d4l_item(A, [d4l_call_number("나1")]), d4l_item(B, [d4l_call_number("나2")])],
    )
    await load(session, tmp_path, allowed=test_db)
    first, second = await library_id(session, "L1"), await library_id(session, "L2")
    assert first != second
    books = await rows(session, "SELECT isbn FROM library_books WHERE library_id = :i", i=first)
    assert books == [(A,)]
    holdings = await rows(
        session,
        "SELECT h.accession_number, h.call_number, lb.library_id FROM holdings h"
        " JOIN library_books lb ON lb.id = h.library_book_id WHERE h.library_id = :i",
        i=first,
    )
    assert holdings == [("BL1-000001", "813 가1", first)]
    crossed = await session.scalar(
        text(
            "SELECT count(*) FROM holdings h JOIN library_books lb ON lb.id = h.library_book_id"
            " WHERE h.library_id <> lb.library_id"
        )
    )
    assert crossed == 0


async def test_addition_symbol_and_kdc(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 부가기호와 주제분류"""
    item = d4l_item(A, addition_symbol="73810", class_no="813", class_nm="문학 > 한국문학 > 소설")
    put(tmp_path, "L1", [item])
    await load(session, tmp_path, allowed=test_db)
    book = (
        await rows(
            session,
            "SELECT addition_symbol, kdc, kdc_name, published_date, cover_url, description,"
            " list_price, field_sources FROM books",
        )
    )[0]
    assert (book.addition_symbol, book.kdc, book.kdc_name) == (
        "73810",
        "813",
        "문학 > 한국문학 > 소설",
    )
    # 연도만 와서 발행일은 비우고, 표지·소개·정가는 이 자료에 없다
    assert (book.published_date, book.cover_url, book.description, book.list_price) == (None,) * 4
    assert set(book.field_sources.values()) == {"data4library"}
    assert {"kdc", "kdc_name", "addition_symbol", "publisher"} <= set(book.field_sources)


@pytest.mark.parametrize("symbol", ["0", "", "7381", "738100", "abcde"])
async def test_malformed_addition_symbol(
    session: AsyncSession, test_db: str, tmp_path: Path, symbol: str
) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 / 형식이 맞지 않는 부가기호"""
    put(tmp_path, "L1", [d4l_item(A, addition_symbol=symbol)])
    await load(session, tmp_path, allowed=test_db)
    assert await rows(session, "SELECT isbn, addition_symbol FROM books") == [(A, None)]


async def test_service_rules_for_keys(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 (정규화와 저자 키는 서비스 규칙)"""
    author = "권정생 지음;정승각 그림"
    item = d4l_item(
        f"{A[:3]}-{A[3:5]}-{A[5:]}",
        bookname="(어린이) 강아지똥 :권정생 그림책",
        authors=author,
        vol="2",
    )
    put(tmp_path, "L1", [item])
    await load(session, tmp_path, allowed=test_db)
    book = (await rows(session, "SELECT isbn, title, subtitle, volume FROM books"))[0]
    assert tuple(book) == (A, "어린이 강아지똥 2", "권정생 그림책", "2")
    mine = (await rows(session, "SELECT isbn, title, author, author_keys FROM library_books"))[0]
    assert (mine.isbn, mine.title, mine.author) == (A, "어린이 강아지똥 2", author)
    assert list(mine.author_keys) == author_keys(author) != []


async def test_load_output(session: AsyncSession, test_db: str, tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 겹침과 적재 요약 / 싣기의 시간 출력"""
    put(
        tmp_path, "L1", [d4l_item(A, [d4l_call_number("가1"), d4l_call_number("가2")]), d4l_item(B)]
    )
    assert await load_module.execute(session, tmp_path, allowed=test_db) == EXIT_OK
    out = capsys.readouterr().out
    assert "공식 서지 2건, 기관 도서 2건, 사본 3권" in out
    assert "싣지 않은 책 0권" in out and "싣지 않은 도서관 0곳" in out
    assert "초" in out and "걸린 시간" in out


async def test_load_without_files(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 (받은 파일이 없으면 전제 조건 1)"""
    assert (
        await load_module.execute(session, tmp_path / "items", allowed=test_db) == EXIT_PRECONDITION
    )


# --- 겹침과 적재 요약 ---


async def test_overlap_numbers(session: AsyncSession, test_db: str, tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 겹침과 적재 요약 / 겹침 숫자"""
    put(tmp_path, "L1", [d4l_item(A), d4l_item(B)])
    put(tmp_path, "L2", [d4l_item(A)])
    put(tmp_path, "L3", [d4l_item(A)])
    await load(session, tmp_path, allowed=test_db)
    before = await counts(session)
    summary = await summarize(session)
    assert (summary.libraries, summary.library_books, summary.holdings) == (3, 4, 4)
    assert summary.unique_books == 2
    assert summary.ratio == 2.0
    assert summary.distribution == {"1곳": 1, "2곳": 0, "3~5곳": 1, "6곳 이상": 0}
    assert [n for _, n, _ in summary.per_library] == [2, 1, 1]
    assert await report_module.execute(session, allowed=test_db) == EXIT_OK
    out = capsys.readouterr().out
    assert "기관 3곳" in out and "기관 도서 4건" in out and "고유 공식 서지 2건" in out
    assert "1곳 1종" in out and "3~5곳 1종" in out
    assert await counts(session) == before  # 읽기만 한다


async def test_distribution_buckets(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 겹침과 적재 요약 (분포의 묶음 경계: 2곳, 5곳, 6곳)"""
    for n in range(6):
        items = [d4l_item(A)] + ([d4l_item(B)] if n < 5 else []) + ([d4l_item(C)] if n < 2 else [])
        put(tmp_path, f"L{n}", items)
    await load(session, tmp_path, allowed=test_db)
    summary = await summarize(session)
    assert summary.distribution == {"1곳": 0, "2곳": 1, "3~5곳": 1, "6곳 이상": 1}


async def test_empty_database(session: AsyncSession, test_db: str, capsys) -> None:
    """[platform/bench-collection] 겹침과 적재 요약 / 빈 데이터베이스"""
    summary = await summarize(session)
    assert (summary.libraries, summary.library_books, summary.holdings, summary.unique_books) == (
        0,
        0,
        0,
        0,
    )
    assert summary.ratio == 0 and set(summary.distribution.values()) == {0}
    assert await report_module.execute(session, allowed=test_db) == EXIT_OK
    assert "기관 0곳" in capsys.readouterr().out


async def test_report_refuses_other_database(session: AsyncSession) -> None:
    """[platform/bench-collection] 벤치용 DB에만 싣기 (요약도 벤치용 이름이 아니면 멈춤)"""
    assert await report_module.execute(session) == EXIT_PRECONDITION
