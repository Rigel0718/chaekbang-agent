"""[platform/bench-collection] 평가용 도서 소개 채우기.

허용 이름을 테스트 DB로 넘겨 돈다. YES24·카카오는 가짜 서버(네트워크 없음)다. 벤치 공식 서지는
정보나루 도서 목록으로 실은 것처럼 만든다(출처 `data4library`, 소개 없음).
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.external.kakao.client import get_documents_by_isbn
from app.central.external.yes24.contributors import parse_yes24_author
from app.central.external.yes24.goods import get_items_by_isbn
from app.central.models import Book, BookContributor, ExternalSource
from app.central.official_books import create_official
from app.central.sources import merge
from app.core.config import get_settings
from app.core.text import match_key
from evals.bench import enrich
from evals.bench.load import BENCH_DATABASE, library_name
from tests.helpers import add_holding, add_library, add_library_book, make_isbn
from tests.source_helpers import TEST_KAKAO_KEY, FakeKakao, kakao_document, kakao_ok
from tests.yes24_helpers import TEST_API_KEY, FakeYes24, error, item, ok

EXIT_OK, EXIT_PRECONDITION, EXIT_STOPPED = 0, 1, 2
D4L = ExternalSource.DATA4LIBRARY.value
A, B, C = make_isbn(9101), make_isbn(9102), make_isbn(9103)


@pytest.fixture
async def test_db(session: AsyncSession) -> str:
    return await session.scalar(text("SELECT current_database()"))


@pytest.fixture
def sources() -> tuple[FakeYes24, FakeKakao]:
    return FakeYes24(), FakeKakao()


async def bench_book(session: AsyncSession, isbn: str, **overrides: Any) -> Book:
    """정보나루 도서 목록으로 실은 벤치 공식 서지."""
    values = {
        "isbn": isbn,
        "title": "벤치 도서명",
        "author": "지은이: 벤치 저자",
        "publisher": "벤치 출판사",
        "kdc": "813.8",
        "kdc_name": "문학 > 한국문학 > 소설",
        "addition_symbol": "03810",
        "external_source": ExternalSource.DATA4LIBRARY,
        "field_sources": {"publisher": D4L, "kdc": D4L, "kdc_name": D4L, "addition_symbol": D4L},
    }
    book = Book(**{**values, **overrides})
    session.add(book)
    await session.flush()
    return book


async def make_eval(
    session: AsyncSession, holds: dict[str, list[str]], **book_values: Any
) -> dict[str, int]:
    """도서관 코드마다 기관 하나와 그 ISBN의 기관 도서를 만든다. 공식 서지는 ISBN마다 하나다."""
    books: dict[str, Book] = {}
    libraries: dict[str, int] = {}
    for code, isbns in holds.items():
        library = await add_library(session, name=library_name(code, f"{code} 도서관"))
        libraries[code] = library["id"]
        for n, isbn in enumerate(isbns):
            if isbn not in books:
                books[isbn] = await bench_book(session, isbn, **book_values)
            lb = await add_library_book(
                session,
                library["id"],
                isbn,
                title="기관 도서명",
                author="기관 저자",
                book_id=books[isbn].id,
            )
            await add_holding(session, library["id"], lb["id"], f"{code}-{n}")
    await session.commit()
    return libraries


def settings(**overrides: Any):  # noqa: ANN201 - Settings
    keys = {
        "yes24_api_key": SecretStr(TEST_API_KEY),
        "kakao_rest_api_key": SecretStr(TEST_KAKAO_KEY),
    }
    return get_settings().model_copy(update={**keys, **overrides})


async def run(
    session: AsyncSession,
    test_db: str,
    data_dir: Path,
    sources: tuple[FakeYes24, FakeKakao],
    *,
    max_calls: int = 1000,
    codes: tuple[str, ...] = ("L1",),
    dry_run: bool = False,
    **options: Any,
) -> int:
    yes24, kakao = sources

    @asynccontextmanager
    async def clients(*_keys: str) -> AsyncIterator:
        yield yes24.client(), kakao.client()

    return await enrich.execute(
        session,
        data_dir=data_dir,
        dry_run=dry_run,
        max_calls=max_calls,
        settings=options.pop("settings", settings()),
        clients=clients,
        codes=codes,
        allowed=options.pop("allowed", test_db),
    )


async def official(session: AsyncSession, isbn: str) -> Book:
    return await session.scalar(
        select(Book).where(Book.isbn == isbn).execution_options(populate_existing=True)
    )


def calls(sources: tuple[FakeYes24, FakeKakao]) -> int:
    return len(sources[0].requests) + len(sources[1].requests)


def state_lines(data_dir: Path) -> list[dict]:
    path = data_dir / enrich.STATE_NAME
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# --- 평가용 도서 소개 채우기 ---


async def test_description_prefers_yes24(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 평가용 도서 소개 채우기 / 소개는 YES24가 먼저"""
    await make_eval(session, {"L1": [A]})
    sources[1].responses[A] = kakao_ok(kakao_document(A, contents="카카오 소개"))
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    book = await official(session, A)
    assert book.description == "강아지똥이 민들레 꽃을 피워 내는 이야기"  # YES24 값
    assert book.field_sources["description"] == "yes24"


async def test_description_from_kakao_without_yes24(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 평가용 도서 소개 채우기 / YES24에 없으면 카카오 소개"""
    await make_eval(session, {"L1": [A]})
    sources[0].responses[A] = ok()
    sources[1].responses[A] = kakao_ok(kakao_document(A, contents="카카오 소개"))
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    book = await official(session, A)
    assert book.description == "카카오 소개"
    assert book.field_sources["description"] == "kakao"
    assert (book.title, book.author) == ("벤치 도서명", "지은이: 벤치 저자")
    assert book.external_source == ExternalSource.DATA4LIBRARY


async def test_data4library_values_kept(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 평가용 도서 소개 채우기 / 정보나루에서 온 값은 남는다"""
    await make_eval(session, {"L1": [A]})
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    book = await official(session, A)
    assert (book.kdc, book.addition_symbol, book.publisher) == ("813.8", "03810", "벤치 출판사")
    for name in ("kdc", "addition_symbol", "publisher"):
        assert book.field_sources[name] == D4L


async def test_title_author_prefer_yes24(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 평가용 도서 소개 채우기 / 도서명·저자는 YES24가 먼저"""
    await make_eval(session, {"L1": [A]})
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    book = await official(session, A)
    assert (book.title, book.author) == ("강아지똥", "권정생 글/정승각 그림")
    assert book.external_source == ExternalSource.YES24


async def test_same_values_as_service_enrichment(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 평가용 도서 소개 채우기 / 서비스 채움과 같은 값"""
    await make_eval(session, {"L1": [A]})
    record = enrich.bench_record(await official(session, A))
    yes24, kakao = sources
    items = await get_items_by_isbn(yes24.client(), A)
    documents = await get_documents_by_isbn(kakao.client(), A)
    values = merge(A, [record], documents, items)
    service = await create_official(session, B, values)  # 서비스 채움이 새로 만드는 행
    await session.commit()

    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    bench = await official(session, A)
    skip = {"id", "isbn"}
    columns = [c.key for c in Book.__table__.columns if c.key not in skip]
    service = await official(session, B)
    assert {c: getattr(bench, c) for c in columns} == {c: getattr(service, c) for c in columns}

    async def people(book_id: int) -> list[tuple]:
        rows = await session.execute(
            select(BookContributor.position, BookContributor.name, BookContributor.role)
            .where(BookContributor.book_id == book_id)
            .order_by(BookContributor.position)
        )
        return [tuple(row) for row in rows]

    assert await people(bench.id) == await people(service.id)
    assert await people(bench.id)


async def test_book_id_kept(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 평가용 도서 소개 채우기 / id가 그대로다"""
    libraries = await make_eval(session, {"L1": [A]})
    before = (await official(session, A)).id
    await session.execute(
        text(
            "INSERT INTO official_book_embeddings (book_id, model_name, text_version, kind, "
            "content_hash, embedding) VALUES (:id, 'm', 2, 'full', 'h', :v)"
        ),
        {"id": before, "v": "[" + ",".join(["0"] * 1023 + ["1"]) + "]"},
    )
    await session.commit()
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    assert (await official(session, A)).id == before
    linked = await session.scalar(
        text("SELECT book_id FROM library_books WHERE library_id = :l"), {"l": libraries["L1"]}
    )
    vector = await session.scalar(text("SELECT book_id FROM official_book_embeddings"))
    assert linked == vector == before


async def test_volatile_values_not_stored(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 평가용 도서 소개 채우기 / 저장하지 않는 값"""
    await make_eval(session, {"L1": [A]})
    sources[0].responses[A] = ok(item(A, salePrice=11111, itemStatus="판매중지"))
    sources[1].responses[A] = kakao_ok(kakao_document(A, sale_price=22222, status="절판"))
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    row = await session.execute(text("SELECT b::text FROM books b WHERE isbn = :i"), {"i": A})
    stored = row.scalar_one() + (tmp_path / enrich.STATE_NAME).read_text(encoding="utf-8")
    for value in ("11111", "판매중지", "22222", "절판"):
        assert value not in stored


# --- 출처 결과가 없는 책 ---


async def test_no_results_leaves_book(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 출처 결과가 없는 책 / 두 출처 모두 결과 없음"""
    await make_eval(session, {"L1": [A]})
    sources[0].responses[A] = ok()
    sources[1].responses[A] = kakao_ok()
    before = (await session.execute(text("SELECT b::text FROM books b"))).scalar_one()
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    assert (await session.execute(text("SELECT b::text FROM books b"))).scalar_one() == before
    assert [line["outcome"] for line in state_lines(tmp_path)] == ["no_source"]


async def test_other_isbn_only_leaves_book(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 출처 결과가 없는 책 / 다른 ISBN의 결과만 옴"""
    await make_eval(session, {"L1": [A]})
    sources[0].responses[A] = ok(item(C))
    sources[1].responses[A] = kakao_ok(kakao_document(C))
    before = (await session.execute(text("SELECT b::text FROM books b"))).scalar_one()
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    assert (await session.execute(text("SELECT b::text FROM books b"))).scalar_one() == before
    assert [line["outcome"] for line in state_lines(tmp_path)] == ["no_source"]


# --- 채운 공식 서지의 기여자와 시리즈 키 ---


async def test_contributors_rebuilt_with_yes24_parser(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 채운 공식 서지의 기여자와 시리즈 키

    시나리오: 저자 출처가 바뀐 책의 기여자
    """
    await make_eval(session, {"L1": [A]})
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    book = await official(session, A)
    rows = await session.execute(
        select(BookContributor.name, BookContributor.role)
        .where(BookContributor.book_id == book.id)
        .order_by(BookContributor.position)
    )
    expected = [(p.name, p.role) for p in parse_yes24_author("권정생 글/정승각 그림")]
    assert [tuple(r) for r in rows] == expected
    assert len(expected) == 2


async def test_series_keys(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 채운 공식 서지의 기여자와 시리즈 키 / 시리즈 키"""
    await make_eval(session, {"L1": [A]})
    series = [
        {"seriesId": 1, "seriesName": "민들레 그림책"},
        {"seriesId": 2, "seriesName": "길벗 걸작"},
    ]
    sources[0].responses[A] = ok(item(A, series=series))
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    book = await official(session, A)
    assert book.series_keys == [match_key("민들레 그림책"), match_key("길벗 걸작")]


async def test_library_books_unchanged(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 채운 공식 서지의 기여자와 시리즈 키 / 기관 도서는 그대로"""
    await make_eval(session, {"L1": [A]})
    sql = "SELECT title, author, author_keys FROM library_books"
    before = [tuple(r) for r in await session.execute(text(sql))]
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    assert (await official(session, A)).title == "강아지똥"  # 공식 서지는 바뀌었다
    assert [tuple(r) for r in await session.execute(text(sql))] == before


# --- 채우기의 미리 보기와 호출 상한 ---


async def test_preview(session, test_db, tmp_path, sources, capsys) -> None:
    """[platform/bench-collection] 채우기의 미리 보기와 호출 상한 / 미리 보기"""
    await make_eval(session, {"L1": [A], "L2": [A, B], "L3": [C]})
    code = await run(session, test_db, tmp_path, sources, codes=("L1", "L2", "L3"), dry_run=True)
    assert code == EXIT_OK
    out = capsys.readouterr().out
    assert "L1: 남은 ISBN 1" in out and "L2: 남은 ISBN 1" in out and "L3: 남은 ISBN 1" in out
    assert "예상 호출 YES24 3, 카카오 3" in out
    assert calls(sources) == 0


async def test_stops_at_max_calls(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 채우기의 미리 보기와 호출 상한 / 호출 상한에서 멈춤"""
    await make_eval(session, {"L1": [A, B, C]})
    assert await run(session, test_db, tmp_path, sources, max_calls=5) == EXIT_STOPPED
    assert calls(sources) == 4
    assert len(state_lines(tmp_path)) == 2


async def test_smallest_library_first(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 채우기의 미리 보기와 호출 상한 / 작은 기관부터"""
    await make_eval(session, {"BIG": [A, B, C], "SMALL": [C]})
    code = await run(session, test_db, tmp_path, sources, max_calls=2, codes=("BIG", "SMALL"))
    assert code == EXIT_STOPPED
    assert sources[0].isbns == [C]


# --- 채우기의 이어 받기와 멈춤 ---


async def test_resume(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 채우기의 이어 받기와 멈춤 / 이어 받기"""
    await make_eval(session, {"L1": [A, B, C]})
    assert await run(session, test_db, tmp_path, sources, max_calls=4) == EXIT_STOPPED
    fresh = (FakeYes24(), FakeKakao())
    assert await run(session, test_db, tmp_path, fresh) == EXIT_OK
    assert fresh[0].isbns == [C] and fresh[1].isbns == [C]


async def test_shared_isbn_once(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 채우기의 이어 받기와 멈춤 / 여러 기관이 가진 ISBN"""
    await make_eval(session, {"L1": [A], "L2": [A, B]})
    assert await run(session, test_db, tmp_path, sources, codes=("L1", "L2")) == EXIT_OK
    assert sorted(sources[0].isbns) == [A, B]
    assert sorted(sources[1].isbns) == [A, B]


async def test_stops_on_external_error(session, test_db, tmp_path, sources, capsys) -> None:
    """[platform/bench-collection] 채우기의 이어 받기와 멈춤 / 외부 장애에서 멈춤"""
    await make_eval(session, {"L1": [A, B]})
    sources[0].responses[B] = error(429)
    assert await run(session, test_db, tmp_path, sources) == EXIT_STOPPED
    assert [line["isbn"] for line in state_lines(tmp_path)] == [A]
    assert (await official(session, A)).title == "강아지똥"
    assert (await official(session, B)).title == "벤치 도서명"
    assert "yes24: rate_limited" in capsys.readouterr().err


async def test_nothing_left(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 채우기의 이어 받기와 멈춤 / 다 처리한 뒤"""
    await make_eval(session, {"L1": [A]})
    assert await run(session, test_db, tmp_path, sources) == EXIT_OK
    fresh = (FakeYes24(), FakeKakao())
    assert await run(session, test_db, tmp_path, fresh) == EXIT_OK
    assert calls(fresh) == 0


async def test_refuses_other_database(session, test_db, tmp_path, sources) -> None:
    """[platform/bench-collection] 채우기의 이어 받기와 멈춤 / 대상이 벤치용이 아님"""
    await make_eval(session, {"L1": [A]})
    before = (await session.execute(text("SELECT b::text FROM books b"))).scalar_one()
    assert test_db != BENCH_DATABASE
    assert await run(session, test_db, tmp_path, sources, allowed=BENCH_DATABASE) == 1
    assert calls(sources) == 0
    assert (await session.execute(text("SELECT b::text FROM books b"))).scalar_one() == before


@pytest.mark.parametrize("missing", ["yes24_api_key", "kakao_rest_api_key"])
async def test_missing_key(session, test_db, tmp_path, sources, missing) -> None:
    """[platform/bench-collection] 채우기의 이어 받기와 멈춤 / 키가 없음"""
    await make_eval(session, {"L1": [A]})
    code = await run(session, test_db, tmp_path, sources, settings=settings(**{missing: None}))
    assert code == EXIT_PRECONDITION
    assert calls(sources) == 0


async def test_key_not_exposed(session, test_db, tmp_path, sources, capsys) -> None:
    """[platform/bench-collection] 채우기의 이어 받기와 멈춤 / 인증키 미노출"""
    await make_eval(session, {"L1": [A, B]})
    sources[1].responses[B] = httpx.ConnectError(f"연결 실패 {TEST_KAKAO_KEY}")
    assert await run(session, test_db, tmp_path, sources) == EXIT_STOPPED
    captured = capsys.readouterr()
    written = (tmp_path / enrich.STATE_NAME).read_text(encoding="utf-8")
    for key in (TEST_API_KEY, TEST_KAKAO_KEY):
        assert key not in captured.out + captured.err + written
