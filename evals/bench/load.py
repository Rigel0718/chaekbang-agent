"""받은 소장 도서를 벤치용 DB에 싣는다: uv run python -m evals.bench.load [--init]

다 받은 도서관(`data/items/<코드>.state.json`의 `done`)마다 기관 하나를 만들고, 받은 책을 공식
서지(`books`), 기관 도서(`library_books`), 사본(`holdings`)으로 싣는다. 서비스의 가져오기와 채움을
거치지 않고 묶음으로 넣지만, ISBN 확인·도서명 정리·저자 키·분류기호는 서비스의 함수를 그대로 부른다.

- **벤치용 데이터베이스(`chaekbang_bench`)에만 쓴다.** 주소는 `DATABASE_URL`의 데이터베이스 이름만
  바꿔 만들고, 접속한 뒤 DB에 이름을 물어 다르면 한 줄도 쓰지 않고 멈춘다.
- `--init`: 벤치용 데이터베이스가 없으면 만들고 마이그레이션을 끝까지 올린다.
- 기관마다 트랜잭션 하나다. 이미 실은 기관(이름으로 알아본다)은 건너뛰어 다시 돌려도 같다.
- 공식 서지는 ISBN마다 하나이고 먼저 실은 값을 둔다. 출처는 정보나루로 적는다. 발행일(연도만
  온다), 소개, 표지, 정가는 비어 있다. 기여자·어린이 분류·직원 계정은 만들지 않는다.

외부 호출이 없다. 종료 코드: 0 완료, 1 전제 조건(벤치용 DB가 아님, 받은 파일 없음, DB 연결,
마이그레이션).
"""

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from alembic import command
from sqlalchemy import make_url, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.central.external.data4library.parsing import item_call_numbers, parse_book
from app.central.models import Book, ExternalSource
from app.core.config import get_settings
from app.core.contributors import author_keys
from app.core.migrations import alembic_config
from app.library.models.catalog import (
    AcquisitionType,
    EnrichmentStatus,
    Holding,
    HoldingSource,
    LibraryBook,
)
from app.library.models.library import Library, LibraryType
from app.seed.runner import CONNECT_TIMEOUT_SECONDS, SeedPreconditionError, check_migrations
from evals.bench.common import DATA_DIR, EXIT_OK, EXIT_PRECONDITION, ITEMS_NAME, read_json
from evals.librarian.catalog import real_isbn

BENCH_DATABASE = "chaekbang_bench"
MAINTENANCE_DATABASE = "postgres"  # 데이터베이스를 만들 때만 접속한다
BATCH = 1000  # 한 번에 넣는 행 수(asyncpg의 인자 수 상한 안)
LIBRARY_NAME_MAX = 200
ACCESSION_PREFIX = "B"
SOURCE = ExternalSource.DATA4LIBRARY
# 공식 서지에 값이 있으면 출처를 적는 필드(도서명·저자의 출처는 `external_source`)
SOURCED_FIELDS = ("subtitle", "publisher", "kdc", "kdc_name", "addition_symbol", "volume")
DB_HINT = (
    "`docker compose up -d db`로 DB를 실행했는지 확인하고, 벤치용 데이터베이스가 없으면 "
    "`--init`을 붙여 실행하세요."
)


class WrongDatabaseError(Exception):
    """접속한 데이터베이스가 허용한 이름이 아니다."""

    def __init__(self, actual: str, allowed: str) -> None:
        super().__init__(
            f"접속한 데이터베이스는 '{actual}'입니다. '{allowed}'에만 싣습니다. 쓰지 않았습니다."
        )


def bench_url(database_url: str) -> str:
    """개발 DB 주소에서 데이터베이스 이름만 벤치용으로 바꾼 주소."""
    return make_url(database_url).set(database=BENCH_DATABASE).render_as_string(hide_password=False)


async def check_database(session: AsyncSession, allowed: str = BENCH_DATABASE) -> None:
    """접속한 데이터베이스의 이름을 DB에 물어 허용한 이름이 아니면 멈춘다(두 번째 막)."""
    actual = await session.scalar(text("SELECT current_database()"))
    if actual != allowed:
        raise WrongDatabaseError(actual, allowed)


def library_name(code: str, name: str) -> str:
    """기관 이름. 도서관 코드를 붙여 겹치지 않게 하고, 이미 실은 기관을 이 이름으로 알아본다."""
    suffix = f" [벤치 {code}]"
    return name[: LIBRARY_NAME_MAX - len(suffix)] + suffix


def accession_number(code: str, sequence: int) -> str:
    """응답에 등록번호가 없어 만든다. 기관 안에서 겹치지 않는다."""
    return f"{ACCESSION_PREFIX}{code}-{sequence:06d}"


@dataclass
class LoadReport:
    libraries: int = 0  # 이번에 실은 기관
    already_loaded: int = 0  # 이미 실려 있어 건너뛴 기관
    unfinished: int = 0  # 다 받지 못해 싣지 않은 도서관
    books: int = 0  # 새로 만든 공식 서지
    library_books: int = 0
    holdings: int = 0
    skipped_books: int = 0  # ISBN이나 도서명 때문에 싣지 않은 책(줄 수)
    seconds: float = 0.0
    lines: list[str] = field(default_factory=list)  # 기관마다의 한 줄


@dataclass
class Title:
    """기관 안의 책 한 종(같은 ISBN의 줄을 모은 것). 값은 처음 나온 줄의 것이다."""

    book: dict[str, Any]
    library_book: dict[str, Any]
    call_numbers: list[str | None]


def read_states(items_dir: Path) -> list[dict[str, Any]]:
    """받기가 남긴 도서관마다의 상태. 도서관 코드 순서다."""
    return [read_json(path) for path in sorted(items_dir.glob("*.state.json"))]


def read_titles(path: Path) -> tuple[dict[str, Title], int]:
    """(ISBN마다의 책, 싣지 않은 줄 수). 서비스의 해석(`parse_book`)으로 읽는다."""
    titles: dict[str, Title] = {}
    skipped = 0
    if not path.exists():
        return titles, skipped
    with path.open(encoding="utf-8") as file:
        for line in file:
            item = json.loads(line)
            record = parse_book(item)
            isbn = real_isbn(record.isbn13)
            if isbn is None or not record.title:
                skipped += 1
                continue
            numbers = item_call_numbers(item) or [None]  # 청구기호가 없어도 한 권이다
            if isbn in titles:
                titles[isbn].call_numbers += numbers
                continue
            author = record.author or ""
            values = {
                "subtitle": record.subtitle,
                "publisher": record.publisher,
                "kdc": record.kdc,
                "kdc_name": record.category,
                "addition_symbol": record.addition_symbol,
                "volume": record.volume,
            }
            book = {
                "isbn": isbn,
                "title": record.title,
                "author": author,
                **values,
                "external_source": SOURCE,
                "field_sources": {
                    name: SOURCE.value for name in SOURCED_FIELDS if values[name] is not None
                },
            }
            library_book = {
                "isbn": isbn,
                "title": record.title,
                "author": author,
                "author_keys": author_keys(author),
                "publisher": record.publisher,
                "kdc": record.kdc,
                "enrichment_status": EnrichmentStatus.ENRICHED,  # 공식 서지에 연결됨
            }
            titles[isbn] = Title(book, library_book, numbers)
    return titles, skipped


def _batches(rows: list[Any]) -> list[list[Any]]:
    return [rows[start : start + BATCH] for start in range(0, len(rows), BATCH)]


async def _load_library(
    session: AsyncSession, code: str, name: str, titles: dict[str, Title]
) -> tuple[int, int, int]:
    """기관 하나를 싣는다. (새 공식 서지, 기관 도서, 사본). 커밋은 부르는 쪽이 한다."""
    library_id = await session.scalar(
        insert(Library).values(name=name, type=LibraryType.SMALL_LIBRARY).returning(Library.id)
    )
    isbns = sorted(titles)
    created = 0
    book_ids: dict[str, int] = {}
    library_book_ids: dict[str, int] = {}
    for batch in _batches(isbns):
        # 이미 있는 ISBN은 그대로 둔다(먼저 실은 값). 돌려받는 행은 새로 만든 것뿐이다
        inserted = await session.execute(
            insert(Book)
            .values([titles[isbn].book for isbn in batch])
            .on_conflict_do_nothing(index_elements=["isbn"])
            .returning(Book.id)
        )
        created += len(inserted.all())
        found = await session.execute(select(Book.isbn, Book.id).where(Book.isbn.in_(batch)))
        book_ids.update({isbn: book_id for isbn, book_id in found})
        rows = [
            {**titles[isbn].library_book, "library_id": library_id, "book_id": book_ids[isbn]}
            for isbn in batch
        ]
        made = await session.execute(
            insert(LibraryBook).values(rows).returning(LibraryBook.isbn, LibraryBook.id)
        )
        library_book_ids.update({isbn: library_book_id for isbn, library_book_id in made})
    holdings = [
        {
            "library_id": library_id,
            "library_book_id": library_book_ids[isbn],
            "call_number": call_number,
            "acquisition_type": AcquisitionType.UNKNOWN,
            "source": HoldingSource.IMPORTED,
        }
        for isbn in isbns
        for call_number in titles[isbn].call_numbers
    ]
    for sequence, holding in enumerate(holdings, start=1):
        holding["accession_number"] = accession_number(code, sequence)
    for batch in _batches(holdings):
        await session.execute(insert(Holding).values(batch))
    return created, len(isbns), len(holdings)


async def load(
    session: AsyncSession, items_dir: Path, *, allowed: str = BENCH_DATABASE
) -> LoadReport:
    """다 받은 도서관을 코드 순서로 싣는다. 대상이 허용한 데이터베이스가 아니면 쓰지 않는다."""
    await check_database(session, allowed)
    report = LoadReport()
    started = time.perf_counter()
    for state in read_states(items_dir):
        code = state["code"]
        if not state.get("done"):
            report.unfinished += 1
            continue
        name = library_name(code, state["name"])
        if await session.scalar(select(Library.id).where(Library.name == name)) is not None:
            report.already_loaded += 1
            continue
        library_started = time.perf_counter()
        titles, skipped = read_titles(items_dir / f"{code}.jsonl")
        try:
            created, library_books, holdings = await _load_library(session, code, name, titles)
            await session.commit()  # 기관마다 트랜잭션 하나
        except BaseException:
            await session.rollback()
            raise
        report.libraries += 1
        report.books += created
        report.library_books += library_books
        report.holdings += holdings
        report.skipped_books += skipped
        report.lines.append(
            f"{name}: 새 공식 서지 {created:,}건, 기관 도서 {library_books:,}건, "
            f"사본 {holdings:,}권, 싣지 않은 책 {skipped:,}권, "
            f"{time.perf_counter() - library_started:.1f}초"
        )
    report.seconds = time.perf_counter() - started
    return report


def print_report(report: LoadReport) -> None:
    for line in report.lines:
        print(line)
    print(
        f"실은 기관 {report.libraries}곳: 공식 서지 {report.books:,}건, "
        f"기관 도서 {report.library_books:,}건, 사본 {report.holdings:,}권."
    )
    print(
        f"싣지 않은 책 {report.skipped_books:,}권(ISBN이나 도서명 없음), "
        f"싣지 않은 도서관 {report.unfinished}곳(덜 받음), "
        f"이미 실려 있던 기관 {report.already_loaded}곳."
    )
    print(f"걸린 시간 {report.seconds:.1f}초.")


async def execute(session: AsyncSession, items_dir: Path, *, allowed: str = BENCH_DATABASE) -> int:
    """전제 조건을 확인하고 실은 뒤 수와 시간을 출력한다."""
    try:
        await check_database(session, allowed)
    except WrongDatabaseError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    if not read_states(items_dir):
        print(
            f"받은 소장 도서가 없습니다: {items_dir}. 먼저 `uv run python -m evals.bench.fetch`로 "
            "받으세요.",
            file=sys.stderr,
        )
        return EXIT_PRECONDITION
    print_report(await load(session, items_dir, allowed=allowed))
    return EXIT_OK


async def create_database(database_url: str) -> bool:
    """벤치용 데이터베이스가 없으면 만든다. 만들었으면 True. 개발 DB에는 접속하지 않는다."""
    url = make_url(database_url).set(database=MAINTENANCE_DATABASE)
    engine = create_async_engine(
        url,
        poolclass=NullPool,
        isolation_level="AUTOCOMMIT",
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
    )
    try:
        async with engine.connect() as conn:
            exists = await conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": BENCH_DATABASE}
            )
            if exists:
                return False
            await conn.execute(text(f'CREATE DATABASE "{BENCH_DATABASE}"'))  # 이름은 코드값이다
            return True
    finally:
        await engine.dispose()


def init(database_url: str) -> None:
    """데이터베이스를 만들고 지금 마이그레이션을 벤치 주소로 끝까지 올린다."""
    created = asyncio.run(create_database(database_url))
    state = "만들었습니다" if created else "이미 있습니다"
    print(f"{BENCH_DATABASE}: {state}. 마이그레이션을 올립니다.")
    command.upgrade(alembic_config(bench_url(database_url)), "head")


async def run(items_dir: Path) -> int:
    engine = create_async_engine(
        bench_url(get_settings().database_url),
        poolclass=NullPool,
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
    )
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await check_database(session)
            await check_migrations(await session.connection())
            return await execute(session, items_dir)
    except (WrongDatabaseError, SeedPreconditionError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    except (OSError, TimeoutError, DBAPIError) as exc:
        print(f"벤치용 DB에 연결할 수 없습니다 ({type(exc).__name__}). {DB_HINT}", file=sys.stderr)
        return EXIT_PRECONDITION
    finally:
        await engine.dispose()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="받은 소장 도서를 벤치용 DB에 싣는다")
    parser.add_argument("--init", action="store_true", help="벤치용 DB를 만들고 마이그레이션")
    args = parser.parse_args(argv)
    if args.init:
        try:
            init(get_settings().database_url)
        except (OSError, TimeoutError, DBAPIError) as exc:
            print(f"DB에 연결할 수 없습니다 ({type(exc).__name__}). {DB_HINT}", file=sys.stderr)
            return EXIT_PRECONDITION
    return asyncio.run(run(DATA_DIR / ITEMS_NAME))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
